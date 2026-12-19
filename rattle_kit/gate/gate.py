"""Core logic for rattle-gate.

rattle-gate answers one question about a change set: does it touch
security-sensitive code, and if so, does it also carry evidence that
someone thought about correctness (tests, specs, proofs, contracts,
or an evidence note)?

It checks that evidence exists. It does not check that the evidence
is good, and it certainly does not check proofs. That endgame is
real formal verification, for example Anthropic's Rattle, where the
model writes the code and a machine-checked proof of its contract.
rattle-gate is the cheap tripwire you can adopt today.
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field

# Default sensitive categories: category name -> path tokens that imply it.
# A token matches when it equals a keyword or starts with it, so
# "authentication" and "auth_handler" match "auth", while the explicit
# exclusions below keep "author" from matching.
DEFAULT_SENSITIVE = {
    "auth": ["auth", "login", "logout", "password", "credential", "oauth", "sso", "mfa", "otp"],
    "payment": ["payment", "checkout", "charge", "refund", "stripe", "paypal"],
    "billing": ["billing", "invoice", "subscription", "pricing"],
    "crypto": ["crypto", "cipher", "encrypt", "decrypt", "hash", "signing", "signature", "keystore"],
    "token": ["token", "jwt", "apikey", "api_key", "secret"],
    "session": ["session", "cookie"],
    "permission": ["permission", "rbac", "acl", "role", "access_control", "policy"],
    "parser": ["parser", "parse", "deserialize", "unmarshal", "decoder", "codec"],
    "upload": ["upload", "attachment", "multipart"],
    "webhook": ["webhook"],
    "sql": ["sql", "migration", "schema"],
}

# Tokens that look sensitive by prefix but are not.
TOKEN_EXCLUSIONS = {"author", "authors", "authority", "tokenizer", "roleplay"}

# Default evidence patterns, matched as globs against the whole path
# and against the basename.
DEFAULT_EVIDENCE_PATTERNS = [
    "tests/*",
    "test/*",
    "specs/*",
    "spec/*",
    "proofs/*",
    "contracts/*",
    "evidence/*",
    "test_*",
    "*_test.*",
    "*.test.*",
    "*.spec.*",
    "*_spec.*",
    "*contract*",
    "PROOF.md",
    "EVIDENCE.md",
    "*evidence*",
    "*proof*",
]


@dataclass
class Config:
    sensitive: dict = field(default_factory=lambda: {k: list(v) for k, v in DEFAULT_SENSITIVE.items()})
    evidence_patterns: list = field(default_factory=lambda: list(DEFAULT_EVIDENCE_PATTERNS))
    ignore_patterns: list = field(default_factory=list)
    min_evidence: int = 1


@dataclass
class SensitiveFile:
    path: str
    categories: list


@dataclass
class Result:
    passed: bool
    changed: list
    sensitive: list  # list[SensitiveFile]
    evidence: list  # list[str]
    message: str

    def to_dict(self) -> dict:
        return {
            "passed": self.passed,
            "changed_count": len(self.changed),
            "sensitive": [
                {"path": s.path, "categories": s.categories} for s in self.sensitive
            ],
            "evidence": self.evidence,
            "message": self.message,
        }


def _tokens(path: str) -> list:
    """Split a path into lowercase word tokens.

    Splits on separators and camelCase humps, so
    ``src/AuthHandler.py`` -> ["src", "auth", "handler", "py"].
    """
    parts = re.split(r"[^A-Za-z0-9]+", path)
    tokens = []
    for part in parts:
        if not part:
            continue
        # camelCase / PascalCase humps, keeping acronym runs together.
        humps = re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+", part)
        tokens.extend(h.lower() for h in humps)
    return tokens


def classify(path: str, config: Config) -> list:
    """Return the sensitive categories a path belongs to (possibly empty)."""
    tokens = [t for t in _tokens(path) if t not in TOKEN_EXCLUSIONS]
    categories = []
    for category, keywords in config.sensitive.items():
        for keyword in keywords:
            kw = keyword.lower()
            if any(t == kw or t.startswith(kw) for t in tokens):
                categories.append(category)
                break
    return categories


def is_evidence(path: str, config: Config) -> bool:
    basename = path.rsplit("/", 1)[-1]
    for pattern in config.evidence_patterns:
        if fnmatch.fnmatch(path, pattern) or fnmatch.fnmatch(basename, pattern):
            return True
        # Directory patterns like "tests/*" should also match nested paths.
        if pattern.endswith("/*") and ("/" + pattern[:-2] + "/") in ("/" + path):
            return True
    return False


def _ignored(path: str, config: Config) -> bool:
    basename = path.rsplit("/", 1)[-1]
    return any(
        fnmatch.fnmatch(path, p) or fnmatch.fnmatch(basename, p)
        for p in config.ignore_patterns
    )


EVIDENCE_HINT = (
    "Add evidence in the same PR: tests covering the change, a spec in "
    "specs/, a proof in proofs/, a contract, or a PROOF.md / EVIDENCE.md "
    "note explaining why the change is correct."
)


def evaluate(changed_files, config: Config | None = None) -> Result:
    config = config or Config()
    changed = [f.strip() for f in changed_files if f and f.strip()]
    changed = [f for f in changed if not _ignored(f, config)]

    evidence = [f for f in changed if is_evidence(f, config)]
    sensitive = []
    for path in changed:
        if path in evidence:
            continue
        categories = classify(path, config)
        if categories:
            sensitive.append(SensitiveFile(path=path, categories=categories))

    if not sensitive:
        return Result(
            passed=True,
            changed=changed,
            sensitive=[],
            evidence=evidence,
            message="rattle-gate: no security-sensitive files changed. Pass.",
        )

    if len(evidence) >= config.min_evidence:
        return Result(
            passed=True,
            changed=changed,
            sensitive=sensitive,
            evidence=evidence,
            message=(
                f"rattle-gate: {len(sensitive)} sensitive file(s) changed with "
                f"{len(evidence)} evidence file(s). Pass."
            ),
        )

    names = ", ".join(s.path for s in sensitive)
    return Result(
        passed=False,
        changed=changed,
        sensitive=sensitive,
        evidence=evidence,
        message=(
            f"rattle-gate: FAIL. Sensitive files changed with no evidence: {names}. "
            + EVIDENCE_HINT
        ),
    )
