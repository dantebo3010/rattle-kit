"""Deterministic Rattle classifiers: fast routing for agents.

Three heuristic classifiers share one idea: score named features,
show the evidence, and let agents spend tokens only where the
classification says they matter.

- ``classify contract``: domain, risk tier, proof difficulty, and
  the tools to run, in order.
- ``classify path`` / ``classify diff``: file sensitivity, risk
  tier, and required evidence kinds. Built on the gate patterns
  plus extra categories, so it is at least as strict as ``gate``.
- ``classify route``: cheapest sufficient tier for a task
  (local tool, small model, large model, human review), for
  token savings.

Honest limits: these are keyword/feature heuristics, not ML and
not proof. A label says where to look first, never that a contract
is true or a change is safe. Results are cached by content hash in
``.rattle-cache/`` so repeat runs are near-instant; the cache hit
is reported in every result.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

from .gate.gate import Config as _GateConfig
from .gate.gate import classify as _gate_classify

CLASSIFIER_VERSION = 1
LIMITS = ("heuristic classification, not ML and not proof; "
          "labels say where to look first, never that anything is safe")
DEFAULT_CACHE_DIR = ".rattle-cache"

# ---------------------------------------------------------------- cache

def _cache_key(kind: str, content: bytes) -> str:
    digest = hashlib.sha256()
    digest.update(f"classify-v{CLASSIFIER_VERSION}:{kind}:".encode())
    digest.update(content)
    return digest.hexdigest()


def _cached(kind: str, content: bytes, compute, cache_dir, use_cache: bool):
    """Return (result, cache_info). Result dicts get a ``cache`` key."""
    key = _cache_key(kind, content)
    info = {"hit": False, "key": key, "dir": str(cache_dir) if use_cache else None}
    cache_file = Path(cache_dir) / f"classify-v{CLASSIFIER_VERSION}-{key}.json"
    if use_cache and cache_file.is_file():
        try:
            result = json.loads(cache_file.read_text(encoding="utf-8"))
            info["hit"] = True
            result["cache"] = info
            return result
        except (OSError, ValueError):
            pass  # corrupt cache entry: recompute and overwrite
    result = compute()
    if use_cache:
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            stored = {k: v for k, v in result.items() if k != "cache"}
            cache_file.write_text(json.dumps(stored, sort_keys=True),
                                  encoding="utf-8")
        except OSError:
            info["dir"] = None  # cache is an optimisation, never a failure
    result["cache"] = info
    return result


# ------------------------------------------------------- contract domain

# domain -> keyword -> weight. Title/filename hits count triple.
_DOMAIN_KEYWORDS = {
    "parser": {"parser": 4, "parse": 3, "decode": 3, "deserialize": 4,
               "untrusted input": 3, "bytes": 2, "grammar": 3, "codec": 3,
               "decompress": 3, "archive": 2, "csv": 2, "json": 2,
               "varint": 4, "wire format": 3, "malformed": 2},
    "auth": {"auth": 4, "token": 3, "session": 3, "login": 3,
             "password": 3, "credential": 3, "permission": 3, "rbac": 3,
             "oauth": 3, "api key": 3, "sandbox": 2, "access control": 3},
    "money": {"money": 4, "payment": 4, "billing": 3, "invoice": 3,
              "rounding": 3, "conservation": 3, "balance": 3, "fee": 2,
              "currency": 3, "ledger": 3, "refund": 3, "charge": 2},
    "crypto": {"crypto": 4, "signature": 4, "signing": 3, "hash": 3,
               "encrypt": 3, "decrypt": 3, "cipher": 4, "hmac": 4,
               "key": 2, "constant-time": 4, "nonce": 3, "webhook": 2},
    "storage": {"storage": 4, "database": 3, "sql": 3, "query": 2,
                "migration": 3, "schema": 2, "file": 2, "upload": 3,
                "persistence": 3, "transaction": 3, "index": 2},
    "network": {"network": 4, "http": 3, "request": 2, "response": 2,
                "rate limit": 3, "pagination": 3, "api": 2, "socket": 3,
                "timeout": 2, "retry": 2, "webhook": 3},
    "ui": {"ui": 4, "render": 3, "scene": 3, "pixel": 3, "layout": 3,
           "animation": 3, "display": 2, "button": 2, "screen": 2},
}

_RISK_DOMAIN_BASE = {"crypto": 3, "auth": 3, "money": 3, "parser": 2,
                     "storage": 2, "network": 2, "ui": 0, "other": 1}
_RISK_SIGNALS = {
    "untrusted": 2, "attacker": 2, "adversarial": 2, "secret": 2,
    "private key": 3, "password": 2, "payment": 2, "money": 2,
    "delete": 1, "irreversible": 2, "production": 1, "admin": 1,
    "privilege": 2, "overflow": 1, "injection": 2, "bypass": 2,
}
_DIFFICULTY_SIGNALS = {
    "concurrent": 3, "concurrency": 3, "thread": 2, "async": 2,
    "floating": 3, "float": 2, "recursive": 2, "recursion": 2,
    "for all": 2, "forall": 2, "invariant": 2, "constant-time": 3,
    "distributed": 3, "state machine": 2, "eventually": 2,
    "cryptographic": 2, "side channel": 3, "simd": 2, "overflow": 1,
}

_SECTIONS = ("requires", "ensures", "failure modes", "assumptions",
             "what a proof must cover")


def _sections(text: str) -> dict:
    found, current = {}, None
    for line in text.splitlines():
        heading = re.match(r"^#{1,6}\s+(.*)$", line)
        if heading:
            name = heading.group(1).strip().lower()
            current = name if name in _SECTIONS else None
            if current:
                found.setdefault(current, [])
            continue
        if current:
            found[current].append(line)
    return {k: "\n".join(v).strip() for k, v in found.items()}


def _score_keywords(text: str, keywords: dict, boost_text: str = ""):
    scores, evidence = {}, []
    for label, words in keywords.items():
        total = 0
        for word, weight in words.items():
            pattern = r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])"
            hits = len(re.findall(pattern, text))
            boost = len(re.findall(pattern, boost_text))
            if hits or boost:
                gained = weight * min(hits, 3) + weight * 3 * min(boost, 1)
                total += gained
                evidence.append({"label": label, "feature": word,
                                 "hits": hits, "title_hit": bool(boost),
                                 "score": gained})
        if total:
            scores[label] = total
    evidence.sort(key=lambda e: (-e["score"], e["label"], e["feature"]))
    return scores, evidence


def classify_contract_text(text: str, display: str = "contract.md") -> dict:
    lower = text.lower()
    title = ""
    for line in text.splitlines():
        if line.startswith("# "):
            title = line[2:].strip().lower()
            break
    boost = f"{title} {Path(display).stem.lower().replace('-', ' ')}"
    domain_scores, evidence = _score_keywords(lower, _DOMAIN_KEYWORDS, boost)
    ranked = sorted(domain_scores.items(), key=lambda kv: (-kv[1], kv[0]))
    domain = ranked[0][0] if ranked else "other"
    runner_up = ranked[1][0] if len(ranked) > 1 else None

    sections = _sections(text)
    missing = [s for s in _SECTIONS if not sections.get(s)]
    risk_score = _RISK_DOMAIN_BASE[domain]
    risk_evidence = [{"feature": f"domain:{domain}", "score": risk_score}]
    for word, weight in _RISK_SIGNALS.items():
        if re.search(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])", lower):
            risk_score += weight
            risk_evidence.append({"feature": word, "score": weight})
    if "failure modes" in missing:
        risk_score += 2
        risk_evidence.append({"feature": "missing:failure modes", "score": 2})
    if "requires" in missing:
        risk_score += 2
        risk_evidence.append({"feature": "missing:requires", "score": 2})
    risk = ("critical" if risk_score >= 8 else "high" if risk_score >= 5
            else "medium" if risk_score >= 3 else "low")

    clauses = sum(len([ln for ln in body.splitlines()
                       if ln.strip().startswith("-")])
                  for body in sections.values())
    diff_score = clauses // 4
    diff_evidence = [{"feature": f"clauses:{clauses}", "score": diff_score}]
    for word, weight in _DIFFICULTY_SIGNALS.items():
        if word in lower:
            diff_score += weight
            diff_evidence.append({"feature": word, "score": weight})
    if domain == "crypto":
        diff_score += 2
        diff_evidence.append({"feature": "domain:crypto", "score": 2})
    difficulty = ("research" if diff_score >= 10 else "hard" if diff_score >= 6
                  else "moderate" if diff_score >= 3 else "easy")

    tools = ["fmt", "lint", "scan"]
    if domain in ("parser", "auth", "crypto", "network"):
        tools.append("fuzz")
    if risk in ("critical", "high"):
        tools += ["gate", "review"]
    if domain in ("parser", "crypto", "money"):
        tools.append("bench")
    if domain in ("parser", "crypto", "auth", "money", "storage"):
        tools.append("abi")
    tools.append("certify")

    return {
        "kind": "contract",
        "path": display,
        "domain": domain,
        "runner_up_domain": runner_up,
        "domain_scores": dict(ranked),
        "evidence": evidence,
        "risk_tier": risk,
        "risk_score": risk_score,
        "risk_evidence": risk_evidence,
        "proof_difficulty": difficulty,
        "difficulty_score": diff_score,
        "difficulty_evidence": diff_evidence,
        "sections_present": sorted(sections),
        "sections_missing": missing,
        "recommended_tools": tools,
        "limits": LIMITS,
    }


def classify_contract(path: Path, cache_dir=DEFAULT_CACHE_DIR,
                      use_cache: bool = True) -> dict:
    data = Path(path).read_bytes()
    return _cached(
        "contract", data,
        lambda: classify_contract_text(data.decode("utf-8", "replace"),
                                       str(path)),
        cache_dir, use_cache)


# ------------------------------------------------------------ path/diff

# Extra categories beyond gate, so classify is at least as strict.
_EXTRA_PATH_RULES = [
    ("workflow", lambda p: p.startswith(".github/workflows/")
     or "/.github/workflows/" in p or p.endswith("action.yml")
     or p.endswith("action.yaml")),
    ("dependency", lambda p: Path(p).name in {
        "package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml",
        "Cargo.toml", "Cargo.lock", "pyproject.toml", "requirements.txt",
        "go.mod", "go.sum", "Gemfile", "Gemfile.lock", "composer.json"}),
    ("secret-file", lambda p: Path(p).name.startswith(".env")
     or p.endswith((".pem", ".key", ".p12", ".pfx"))),
    ("infra", lambda p: p.endswith((".tf", ".tfvars"))
     or "dockerfile" in Path(p).name.lower()
     or p.endswith(("docker-compose.yml", "docker-compose.yaml"))),
    ("database", lambda p: "/migrations/" in p or p.endswith(".sql")),
]

_CATEGORY_RISK = {
    "crypto": "critical", "auth": "critical", "payment": "critical",
    "secret-file": "critical", "token": "high", "session": "high",
    "permission": "high", "workflow": "high", "upload": "high",
    "billing": "high", "parser": "high", "webhook": "high",
    "sql": "high", "database": "high", "dependency": "medium",
    "infra": "medium",
}
_RISK_ORDER = {"low": 0, "medium": 1, "high": 2, "critical": 3}

_CATEGORY_EVIDENCE = {
    "auth": ["tests", "contract", "security-review"],
    "crypto": ["tests", "contract", "proof-or-evidence-note", "security-review"],
    "payment": ["tests", "contract", "evidence-note"],
    "billing": ["tests", "evidence-note"],
    "token": ["tests", "contract"],
    "session": ["tests", "contract"],
    "permission": ["tests", "contract", "security-review"],
    "parser": ["tests", "fuzz", "contract"],
    "upload": ["tests", "fuzz", "contract"],
    "webhook": ["tests", "contract"],
    "sql": ["tests", "evidence-note"],
    "database": ["tests", "evidence-note"],
    "workflow": ["evidence-note", "security-review"],
    "dependency": ["evidence-note"],
    "secret-file": ["security-review"],
    "infra": ["evidence-note"],
}


def classify_path(path: str) -> dict:
    categories = list(_gate_classify(path, _GateConfig()))
    for name, rule in _EXTRA_PATH_RULES:
        if rule(path) and name not in categories:
            categories.append(name)
    categories.sort(key=lambda c: (-_RISK_ORDER[_CATEGORY_RISK.get(c, "medium")], c))
    risk = "low"
    for category in categories:
        tier = _CATEGORY_RISK.get(category, "medium")
        if _RISK_ORDER[tier] > _RISK_ORDER[risk]:
            risk = tier
    evidence = []
    for category in categories:
        for kind in _CATEGORY_EVIDENCE.get(category, ["tests"]):
            if kind not in evidence:
                evidence.append(kind)
    return {"path": path, "categories": categories, "risk_tier": risk,
            "sensitive": bool(categories), "required_evidence": evidence}


def classify_paths(paths, cache_dir=DEFAULT_CACHE_DIR,
                   use_cache: bool = True) -> dict:
    paths = [p.strip() for p in paths if p and p.strip()]
    content = "\n".join(paths).encode()

    def compute():
        files = [classify_path(p) for p in paths]
        overall = "low"
        evidence = []
        for f in files:
            if _RISK_ORDER[f["risk_tier"]] > _RISK_ORDER[overall]:
                overall = f["risk_tier"]
            for kind in f["required_evidence"]:
                if kind not in evidence:
                    evidence.append(kind)
        return {
            "kind": "paths",
            "files": files,
            "sensitive_count": sum(1 for f in files if f["sensitive"]),
            "risk_tier": overall,
            "required_evidence": evidence,
            "limits": LIMITS,
        }

    return _cached("paths", content, compute, cache_dir, use_cache)


def git_changed(base: str) -> list:
    for spec in (f"{base}...HEAD", base):
        proc = subprocess.run(["git", "diff", "--name-only", spec],
                              capture_output=True, text=True)
        if proc.returncode == 0:
            return [ln for ln in proc.stdout.splitlines() if ln.strip()]
    raise RuntimeError(
        f"git diff against {base!r} failed. Is this a git repo, and is "
        "the base ref fetched? In CI, check out with fetch-depth: 0.")


# ----------------------------------------------------------------- route

_HUMAN_SIGNALS = {
    "deploy to production": 5, "production deploy": 5, "delete": 3,
    "drop table": 5, "credentials": 4, "password": 3, "secret key": 4,
    "live payment": 5, "charge customers": 5, "legal": 4, "medical": 4,
    "irreversible": 4, "force push": 4, "publish release": 3,
    "send email": 3, "security incident": 5, "breach": 5,
}
_LARGE_SIGNALS = {
    "architect": 4, "architecture": 4, "design a": 3, "prove": 4,
    "proof": 3, "formal": 3, "security audit": 4, "threat model": 4,
    "debug": 2, "root cause": 3, "research": 3, "strategy": 3,
    "migrate": 2, "refactor": 2, "concurrency": 3, "race condition": 3,
    "cryptograph": 3, "algorithm": 2, "optimise": 2, "optimize": 2,
    "plan": 1, "review": 1,
}
_LOCAL_SIGNALS = {
    "format": 4, "lint": 4, "classify": 4, "count": 3, "search": 3,
    "find files": 3, "convert": 3, "validate": 3, "run tests": 4,
    "check": 2, "list": 2, "rename": 2, "sort": 3, "hash": 3,
    "scan": 3, "gate": 3, "benchmark": 3, "bench": 3, "fuzz": 3,
}
_SMALL_SIGNALS = {
    "summarize": 3, "summarise": 3, "draft": 3, "explain": 2,
    "write a test": 2, "docstring": 3, "comment": 2, "reword": 3,
    "translate": 3, "example": 1, "readme": 2,
}


def _signal_hits(text: str, signals: dict):
    hits = []
    for word, weight in signals.items():
        if word in text:
            hits.append({"feature": word, "score": weight})
    return hits, sum(h["score"] for h in hits)


def classify_route(task: str) -> dict:
    lower = task.lower()
    human_hits, human = _signal_hits(lower, _HUMAN_SIGNALS)
    large_hits, large = _signal_hits(lower, _LARGE_SIGNALS)
    local_hits, local = _signal_hits(lower, _LOCAL_SIGNALS)
    small_hits, small = _signal_hits(lower, _SMALL_SIGNALS)
    words = len(lower.split())
    reasons = []
    if human >= 3:
        tier = "human-review"
        reasons.append("irreversible, credential, production, legal/medical, "
                       "or incident signal present; a human decides first")
    elif large >= 4 and large > local:
        tier = "large-model"
        reasons.append("architecture/proof/security/deep-debug signal; "
                       "cheap tiers would likely need rework")
    elif local >= 3 and local >= small:
        tier = "local-tool"
        reasons.append("deterministic tool task; run rattle-kit/local tools, "
                       "spend zero model tokens")
    elif small >= 2 or words <= 25:
        tier = "small-model"
        reasons.append("bounded drafting/summary task; small model is "
                       "sufficient, escalate only on failure")
    else:
        tier = "large-model"
        reasons.append("long or underspecified task with no cheap-tier signal; "
                       "large model to avoid rework")
    return {
        "kind": "route",
        "task": task,
        "tier": tier,
        "scores": {"human-review": human, "large-model": large,
                   "local-tool": local, "small-model": small},
        "evidence": {"human-review": human_hits, "large-model": large_hits,
                     "local-tool": local_hits, "small-model": small_hits},
        "reasons": reasons,
        "limits": LIMITS,
    }


def classify_route_cached(task: str, cache_dir=DEFAULT_CACHE_DIR,
                          use_cache: bool = True) -> dict:
    return _cached("route", task.encode(), lambda: classify_route(task),
                   cache_dir, use_cache)


# ------------------------------------------------------------- formatting

def format_result(result: dict) -> str:
    kind = result.get("kind")
    lines = []
    if kind == "contract":
        lines.append(f"rattle-kit classify: {result['path']} "
                     f"domain={result['domain']} risk={result['risk_tier']} "
                     f"proof-difficulty={result['proof_difficulty']}")
        for e in result["evidence"][:6]:
            lines.append(f"  evidence {e['label']}: {e['feature']} "
                         f"(hits {e['hits']}, score {e['score']})")
        if result["sections_missing"]:
            lines.append(f"  missing sections: "
                         f"{', '.join(result['sections_missing'])}")
        lines.append(f"  run in order: {', '.join(result['recommended_tools'])}")
    elif kind == "paths":
        for f in result["files"]:
            cats = ", ".join(f["categories"]) or "none"
            lines.append(f"  {f['path']} risk={f['risk_tier']} [{cats}]")
        lines.append(f"rattle-kit classify: {result['sensitive_count']} sensitive, "
                     f"overall risk={result['risk_tier']}, required evidence: "
                     f"{', '.join(result['required_evidence']) or 'none'}")
    elif kind == "route":
        lines.append(f"rattle-kit classify route: tier={result['tier']}")
        for reason in result["reasons"]:
            lines.append(f"  {reason}")
        lines.append(f"  scores: {result['scores']}")
    cache = result.get("cache") or {}
    if cache.get("dir"):
        lines.append(f"  cache: {'hit' if cache.get('hit') else 'miss'} "
                     f"({cache['dir']})")
    lines.append(f"  limits: {LIMITS}")
    return "\n".join(lines)
