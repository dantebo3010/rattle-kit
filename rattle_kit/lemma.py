"""Lemma graph, suggestions, and heuristic gap checks for contracts.

Contracts compose: an auth contract leans on constant-time
comparison, a webhook contract leans on an effects boundary. This
module makes that composition explicit and machine-readable.

Dependency convention (the whole spec):

- A contract's name is its file stem, a lowercase slug
  (``auth-token-check.md`` is lemma ``auth-token-check``).
- A ``## Depends on`` section lists dependencies, one bullet each.
  The first slug in the bullet names the dependency; the rest is a
  free-text reason::

      ## Depends on

      - lemma:constant-time-compare - signatures compared in secret
      - effects-boundary - declares every write this contract makes

- An inline ``lemma:<name>`` reference anywhere in the file also
  counts as a dependency, so a clause can cite the lemma it relies
  on where it relies on it.

``graph`` reports nodes, edges, a topological order (dependencies
first), missing dependencies, and cycles. ``suggest`` ranks seed
library lemmas worth depending on, reusing the ``classify`` domain
and risk scoring. ``check`` flags two heuristic gaps: secret or
timing talk with no constant-time clause or dependency, and side
effects with no declared-effects section or dependency.

Honest limits: parsing is exact, but suggestion and gap checking
are keyword heuristics, not proof. A clean graph says the
dependencies resolve and do not cycle; it never says any contract
is true, and a declared dependency does not discharge it.
"""

from __future__ import annotations

import re
from pathlib import Path

from .classify import classify_contract_text
from .pkg import _DATA, seed_entries

LIMITS = ("dependency parsing is exact; suggest/check are keyword "
          "heuristics, not proof; a clean graph never says a contract "
          "is true or a dependency discharged")
SEED_DIR = _DATA / "templates"

_NAME = r"[a-z0-9][a-z0-9._-]*"
_INLINE = re.compile(r"lemma:(" + _NAME + r")")
_HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*$")
_BULLET = re.compile(r"^\s*[-*]\s+(.*\S)\s*$")


class LemmaError(Exception):
    pass


def parse_dependencies(text: str) -> list[dict]:
    """Dependencies declared by one contract, in first-seen order.

    Each entry: ``{"name", "via", "line"}`` where via is
    ``depends-on`` (section bullet) or ``inline`` (lemma:<name>).
    """
    deps: dict[str, dict] = {}
    in_depends = False
    for number, line in enumerate(text.splitlines(), 1):
        heading = _HEADING.match(line)
        if heading:
            in_depends = heading.group(1).strip().lower() in (
                "depends on", "dependencies", "lemmas")
            continue
        found = []
        if in_depends:
            bullet = _BULLET.match(line)
            if bullet:
                body = bullet.group(1).strip().strip("`")
                match = re.match(r"(?:lemma:)?(" + _NAME + r")(?:\.md)?\b",
                                 body)
                if match:
                    found.append((match.group(1), "depends-on"))
        found += [(m.group(1), "inline") for m in _INLINE.finditer(line)]
        for name, via in found:
            name = name.removesuffix(".md")
            if name not in deps:
                deps[name] = {"name": name, "via": via, "line": number}
    return list(deps.values())


def _collect(paths) -> list[Path]:
    if not paths:
        files = sorted(SEED_DIR.glob("*.md"))
        if not files:
            raise LemmaError(f"seed template library is empty at {SEED_DIR}")
        return files
    files: list[Path] = []
    for raw in paths:
        path = Path(raw)
        if path.is_file():
            files.append(path)
        elif path.is_dir():
            found = sorted(path.rglob("*.md"))
            if not found:
                raise LemmaError(f"no contract markdown under {path}")
            files += found
        else:
            raise LemmaError(f"{path} does not exist")
    return files


def _nodes(paths) -> dict[str, dict]:
    nodes: dict[str, dict] = {}
    for file in _collect(paths):
        name = file.stem
        if name in nodes:
            raise LemmaError(
                f"duplicate contract name {name!r}: {nodes[name]['path']} "
                f"and {file}; lemma names must be unique")
        try:
            text = file.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise LemmaError(f"cannot read {file}: {exc}") from exc
        nodes[name] = {"name": name, "path": str(file), "text": text,
                       "dependencies": parse_dependencies(text)}
    return nodes


def _cycles(nodes: dict[str, dict]) -> list[list[str]]:
    """Cycle groups: strongly connected sets of size > 1, plus self-loops.

    Kosaraju, iterative, deterministic (names visited in sorted order).
    """
    edges = {name: sorted(d["name"] for d in node["dependencies"]
                          if d["name"] in nodes)
             for name, node in nodes.items()}
    visited, finish = set(), []
    for start in sorted(edges):
        if start in visited:
            continue
        stack = [(start, iter(edges[start]))]
        visited.add(start)
        while stack:
            name, it = stack[-1]
            advanced = False
            for nxt in it:
                if nxt not in visited:
                    visited.add(nxt)
                    stack.append((nxt, iter(edges[nxt])))
                    advanced = True
                    break
            if not advanced:
                finish.append(name)
                stack.pop()
    reverse = {name: [] for name in edges}
    for name, targets in edges.items():
        for target in targets:
            reverse[target].append(name)
    assigned, groups = set(), []
    for start in reversed(finish):
        if start in assigned:
            continue
        group, stack = [], [start]
        assigned.add(start)
        while stack:
            name = stack.pop()
            group.append(name)
            for nxt in reverse[name]:
                if nxt not in assigned:
                    assigned.add(nxt)
                    stack.append(nxt)
        if len(group) > 1 or group[0] in edges[group[0]]:
            groups.append(sorted(group))
    return sorted(groups)


def _topo_order(nodes: dict[str, dict]) -> list[str]:
    """Kahn's algorithm, alphabetical tie-break, dependencies first."""
    pending = {name: {d["name"] for d in node["dependencies"]
                      if d["name"] in nodes}
               for name, node in nodes.items()}
    order = []
    while pending:
        ready = sorted(name for name, deps in pending.items() if not deps)
        if not ready:
            return []  # a cycle remains; reported separately
        for name in ready:
            order.append(name)
            del pending[name]
        for deps in pending.values():
            deps.difference_update(ready)
    return order


def lemma_graph(paths=()) -> dict:
    nodes = _nodes(list(paths))
    edges, missing = [], []
    for name in sorted(nodes):
        for dep in nodes[name]["dependencies"]:
            edge = {"from": name, "to": dep["name"], "via": dep["via"],
                    "line": dep["line"]}
            edges.append(edge)
            if dep["name"] not in nodes:
                missing.append(edge)
    cycles = _cycles(nodes)
    ok = not cycles and not missing
    result = {
        "kind": "lemma-graph",
        "source": "seed-library" if not paths else "paths",
        "ok": ok,
        "nodes": [{"name": name, "path": nodes[name]["path"],
                   "depends_on": [d["name"]
                                  for d in nodes[name]["dependencies"]]}
                  for name in sorted(nodes)],
        "edges": edges,
        "topological_order": _topo_order(nodes),
        "missing": missing,
        "cycles": cycles,
        "limits": LIMITS,
    }
    if not ok:
        fixes = []
        if missing:
            fixes.append("add the missing contract(s) or fix the "
                         "lemma:<name> spelling")
        if cycles:
            fixes.append("break each cycle: a lemma may not depend, "
                         "directly or transitively, on itself")
        result["fix"] = "; ".join(fixes)
    return result


# --------------------------------------------------------------- suggest

# Signal -> seed lemma worth depending on, with the reason an agent
# can act on. Deterministic and deliberately small: two packs whose
# absence is a known hole, not a general recommender.
_SIGNAL_PACKS = (
    ("constant-time-compare",
     ("secret", "signature", "hmac", "password", "token", "timing",
      "constant-time", "compare", "comparison"),
     "secret/timing signal present; secret comparison needs a "
     "constant-time clause to depend on"),
    ("effects-boundary",
     ("side effect", "writes", "write to", "network", "random",
      "clock", "current time", "deletes", "persists", "sends"),
     "side-effect signal present; declared effects bound what this "
     "contract may touch"),
)


def _signal_hits(lower: str, signals) -> list[str]:
    return [s for s in signals
            if re.search(r"(?<![a-z0-9-])" + re.escape(s) + r"(?![a-z0-9])",
                         lower)]


def lemma_suggest(path: Path, limit: int = 5) -> dict:
    path = Path(path)
    if not path.is_file():
        raise LemmaError(f"{path} is not a file")
    if limit < 1:
        raise LemmaError("--limit must be at least 1")
    text = path.read_text(encoding="utf-8", errors="replace")
    lower = text.lower()
    contract = classify_contract_text(text, str(path))
    already = {d["name"] for d in parse_dependencies(text)}
    contract_features = {e["feature"] for e in contract["evidence"]}

    suggestions = []
    for entry in seed_entries():
        name = entry["name"]
        if name == path.stem or name in already:
            continue
        seed_text = (SEED_DIR / f"{name}.md").read_text(
            encoding="utf-8", errors="replace")
        seed = classify_contract_text(seed_text, f"{name}.md")
        score, reasons = 0, []
        if seed["domain"] == contract["domain"] != "other":
            score += 6
            reasons.append(f"same domain as contract: {seed['domain']}")
        elif seed["domain"] in contract["domain_scores"]:
            gained = min(4, contract["domain_scores"][seed["domain"]] // 3)
            if gained:
                score += gained
                reasons.append(
                    f"contract also scores in {seed['domain']} "
                    f"({contract['domain_scores'][seed['domain']]})")
        shared = sorted(contract_features
                        & {e["feature"] for e in seed["evidence"]})
        if shared:
            score += min(5, len(shared))
            reasons.append(f"shared features: {', '.join(shared[:5])}")
        if (contract["risk_tier"] in ("high", "critical")
                and seed["risk_tier"] in ("high", "critical")):
            score += 2
            reasons.append(f"both high risk (contract "
                           f"{contract['risk_tier']}, lemma "
                           f"{seed['risk_tier']})")
        for pack, signals, reason in _SIGNAL_PACKS:
            if name == pack:
                hits = _signal_hits(lower, signals)
                if hits:
                    score += 8
                    reasons.append(f"{reason} (signals: "
                                   f"{', '.join(hits[:4])})")
        if score > 0:
            suggestions.append({
                "name": name, "score": score, "domain": seed["domain"],
                "risk_tier": seed["risk_tier"], "reasons": reasons,
                "add": f"- lemma:{name} - <why this contract relies on it>",
            })
    suggestions.sort(key=lambda s: (-s["score"], s["name"]))
    return {
        "kind": "lemma-suggest",
        "path": str(path),
        "domain": contract["domain"],
        "risk_tier": contract["risk_tier"],
        "already_depends_on": sorted(already),
        "suggestions": suggestions[:limit],
        "limits": LIMITS,
    }


# ----------------------------------------------------------------- check

_CT_SIGNALS = ("secret", "signature", "hmac", "password", "timing",
               "side channel", "compare", "comparison", "token")
_EFFECT_SIGNALS = ("side effect", "writes", "write to", "network",
                   "random", "randomness", "clock", "current time",
                   "deletes", "persists", "sends", "http request")
_EFFECT_HEADINGS = ("effects", "declared effects", "side effects",
                    "effect boundary")


def _evidence(text: str, signals) -> list[dict]:
    lower_lines = text.lower().splitlines()
    found = []
    for signal in signals:
        pattern = r"(?<![a-z0-9-])" + re.escape(signal) + r"(?![a-z0-9])"
        for number, line in enumerate(lower_lines, 1):
            if re.search(pattern, line):
                found.append({"signal": signal, "line": number})
                break
    return found


def lemma_check(path: Path) -> dict:
    path = Path(path)
    if not path.is_file():
        raise LemmaError(f"{path} is not a file")
    text = path.read_text(encoding="utf-8", errors="replace")
    lower = text.lower()
    deps = {d["name"] for d in parse_dependencies(text)}
    findings = []

    ct_evidence = _evidence(text, _CT_SIGNALS)
    has_ct = ("constant-time" in lower or "constant time" in lower
              or "constant-time-compare" in deps)
    if ct_evidence and not has_ct:
        findings.append({
            "code": "LK001", "rule": "missing-constant-time",
            "message": "contract mentions secrets, timing, or comparison "
                       "but states no constant-time clause and does not "
                       "depend on lemma:constant-time-compare",
            "evidence": ct_evidence,
            "fix": "add a constant-time comparison clause, or a "
                   "## Depends on bullet: - lemma:constant-time-compare",
        })

    effect_evidence = _evidence(text, _EFFECT_SIGNALS)
    headings = {m.group(1).strip().lower()
                for m in map(_HEADING.match, text.splitlines()) if m}
    has_effects = (bool(headings & set(_EFFECT_HEADINGS))
                   or "effects-boundary" in deps
                   or path.stem == "effects-boundary")  # the pack itself
    if effect_evidence and not has_effects:
        findings.append({
            "code": "LK002", "rule": "missing-effects-declaration",
            "message": "contract mentions side effects (writes, network, "
                       "time, randomness) but declares no effects "
                       "section and does not depend on "
                       "lemma:effects-boundary",
            "evidence": effect_evidence,
            "fix": "add a ## Effects section declaring reads, writes, "
                   "network, time, and randomness, or a ## Depends on "
                   "bullet: - lemma:effects-boundary",
        })

    return {
        "kind": "lemma-check",
        "path": str(path),
        "ok": not findings,
        "depends_on": sorted(deps),
        "findings": findings,
        "limits": LIMITS,
    }


# ------------------------------------------------------------- formatting

def format_result(result: dict) -> str:
    kind = result.get("kind")
    lines = []
    if kind == "lemma-graph":
        lines.append(f"rattle-kit lemma graph: {len(result['nodes'])} "
                     f"node(s), {len(result['edges'])} edge(s), "
                     f"{'ok' if result['ok'] else 'NOT ok'}")
        for edge in result["edges"]:
            lines.append(f"  {edge['from']} -> {edge['to']} "
                         f"({edge['via']}, line {edge['line']})")
        if result["topological_order"]:
            lines.append("  order (dependencies first): "
                         + ", ".join(result["topological_order"]))
        for edge in result["missing"]:
            lines.append(f"[ERROR] {edge['from']} depends on missing "
                         f"lemma {edge['to']!r} (line {edge['line']})")
        for group in result["cycles"]:
            lines.append(f"[ERROR] dependency cycle among: "
                         f"{', '.join(group)}")
        if result.get("fix"):
            lines.append(f"fix: {result['fix']}")
    elif kind == "lemma-suggest":
        lines.append(f"rattle-kit lemma suggest: {result['path']} "
                     f"domain={result['domain']} "
                     f"risk={result['risk_tier']}")
        if not result["suggestions"]:
            lines.append("  no seed lemma scored above zero; nothing "
                         "to suggest")
        for s in result["suggestions"]:
            lines.append(f"  {s['name']} score={s['score']} "
                         f"domain={s['domain']} risk={s['risk_tier']}")
            for reason in s["reasons"]:
                lines.append(f"    - {reason}")
            lines.append(f"    add under ## Depends on: {s['add']}")
    elif kind == "lemma-check":
        if result["ok"]:
            lines.append(f"rattle-kit lemma check: OK, {result['path']} "
                         "has no heuristic lemma gaps. Heuristic only; "
                         "nothing proved.")
        else:
            for f in result["findings"]:
                evidence = ", ".join(
                    f"{e['signal']} (line {e['line']})"
                    for e in f["evidence"][:4])
                lines.append(f"[ERROR] {f['code']} {f['rule']}: "
                             f"{f['message']}")
                lines.append(f"  evidence: {evidence}")
                lines.append(f"  fix: {f['fix']}")
            lines.append(f"rattle-kit lemma check: "
                         f"{len(result['findings'])} finding(s)")
    elif kind == "lemma-query":
        lines.append(f"rattle-kit lemma query: {result['goal']!r} "
                     f"domain={result['domain']} "
                     f"terms={', '.join(result['terms'])}")
        if not result["matches"]:
            lines.append("  no lemma scored above zero for this goal")
        for m in result["matches"]:
            lines.append(f"  {m['name']} score={m['score']} "
                         f"domain={m['domain']} risk={m['risk_tier']}")
            for reason in m["reasons"]:
                lines.append(f"    - {reason}")
            for excerpt in m["excerpts"]:
                lines.append(f"    \"{excerpt}\"")
            lines.append(f"    add under ## Depends on: {m['add']}")
        if result["dependency_closure"]:
            lines.append("  load order (dependencies first): "
                         + ", ".join(result["dependency_closure"]))
    lines.append(f"  limits: {result.get('limits', LIMITS)}")
    return "\n".join(lines)


# ---------------------------------------------------------- query by goal

_STOPWORDS = frozenset(
    "a an and are as at be by for from how i in into is it me my of on "
    "or our so that the this to we what when with without".split())
_SYNONYMS = {
    "login": ("auth", "session", "token", "password"),
    "signup": ("auth", "password", "session"),
    "payment": ("money", "webhook", "signature"),
    "payments": ("money", "webhook", "signature"),
    "upload": ("file", "untrusted", "parser"),
    "parse": ("parser", "untrusted"),
    "parsing": ("parser", "untrusted"),
    "decompress": ("parser", "untrusted"),
    "archive": ("parser", "untrusted"),
    "secret": ("constant-time", "compare", "signature"),
    "compare": ("constant-time", "secret"),
    "comparison": ("constant-time", "secret"),
    "timing": ("constant-time", "secret"),
    "sandbox": ("permission", "effects"),
    "agent": ("sandbox", "permission", "effects"),
    "tool": ("sandbox", "permission"),
    "api": ("rate", "limiter", "pagination", "auth"),
    "csv": ("import", "parser", "untrusted"),
    "sql": ("query", "injection"),
    "database": ("sql", "query"),
    "money": ("arithmetic", "rounding", "conservation"),
    "rounding": ("money", "arithmetic"),
    "password": ("reset", "constant-time", "auth"),
    "webhook": ("signature", "constant-time", "effects"),
    "session": ("auth", "token"),
    "token": ("auth", "constant-time"),
    "effects": ("boundary", "side"),
    "network": ("effects", "boundary"),
}


def _goal_terms(goal: str) -> list[str]:
    raw = re.findall(r"[a-z0-9][a-z0-9-]*", goal.lower())
    terms: list[str] = []
    for term in raw:
        if term in _STOPWORDS:
            continue
        for candidate in (term, *_SYNONYMS.get(term, ())):
            if candidate not in terms:
                terms.append(candidate)
    return terms


def lemma_query(goal: str, paths=(), limit: int = 5) -> dict:
    """Rank lemmas by how well they serve a stated goal.

    Query-by-goal is the harness cache lookup: before spending model
    or solver tokens, ask which existing lemma already covers this
    obligation. Scoring is deterministic keyword evidence over the
    lemma name, headings, and clauses, plus classify domain match
    and the signal packs. Heuristic ranking, not proof of fit.
    """
    if not goal or not goal.strip():
        raise LemmaError("goal is empty")
    if limit < 1:
        raise LemmaError("--limit must be at least 1")
    terms = _goal_terms(goal)
    if not terms:
        raise LemmaError("goal has no searchable terms")
    nodes = _nodes(list(paths))
    goal_class = classify_contract_text(goal, "goal")
    matches = []
    for name in sorted(nodes):
        node = nodes[name]
        text, lower = node["text"], node["text"].lower()
        name_terms = set(name.split("-"))
        headings = " ".join(
            m.group(1).lower() for m in map(_HEADING.match,
                                            text.splitlines()) if m)
        score, reasons, excerpts = 0, [], []
        for term in terms:
            pattern = (r"(?<![a-z0-9-])" + re.escape(term)
                       + r"(?![a-z0-9])")
            if term in name_terms or term == name:
                score += 10
                reasons.append(f"goal term {term!r} in lemma name")
            elif re.search(pattern, headings):
                score += 5
                reasons.append(f"goal term {term!r} in a heading")
            hits = len(re.findall(pattern, lower))
            if hits:
                score += min(6, hits * 2)
                if term not in name_terms:
                    reasons.append(
                        f"goal term {term!r} appears {hits} time(s)")
                for line in text.splitlines():
                    stripped = line.strip().lstrip("- ").strip()
                    if (stripped and not stripped.startswith("#")
                            and re.search(pattern, stripped.lower())
                            and len(excerpts) < 2
                            and stripped not in excerpts):
                        excerpts.append(stripped[:160])
        seed = classify_contract_text(text, f"{name}.md")
        if seed["domain"] == goal_class["domain"] != "other":
            score += 6
            reasons.append(f"same domain as goal: {seed['domain']}")
        for pack, signals, reason in _SIGNAL_PACKS:
            if name == pack and _signal_hits(goal.lower(), signals):
                score += 8
                reasons.append(reason)
        if score > 0:
            matches.append({
                "name": name, "path": node["path"], "score": score,
                "domain": seed["domain"], "risk_tier": seed["risk_tier"],
                "reasons": reasons[:6], "excerpts": excerpts,
                "depends_on": [d["name"] for d in node["dependencies"]],
                "add": f"- lemma:{name} - <why this contract relies on it>",
            })
    matches.sort(key=lambda m: (-m["score"], m["name"]))
    top = matches[:limit]
    # Dependency closure of the top matches, dependencies first, so a
    # harness can load the whole lemma stack for the goal in order.
    closure: list[str] = []
    seen: set[str] = set()

    def visit(name: str) -> None:
        if name in seen or name not in nodes:
            return
        seen.add(name)
        for dep in nodes[name]["dependencies"]:
            visit(dep["name"])
        closure.append(name)

    for match in top:
        visit(match["name"])
    return {
        "kind": "lemma-query",
        "goal": goal,
        "terms": terms,
        "domain": goal_class["domain"],
        "source": "seed-library" if not paths else "paths",
        "matches": top,
        "dependency_closure": closure,
        "limits": LIMITS + "; query ranking is keyword evidence, "
                           "read the lemma before depending on it",
    }
