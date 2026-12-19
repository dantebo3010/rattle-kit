"""Heuristic checks for weak contracts.

A contract is weak when it has the shape of a guarantee (Requires /
Ensures headings, contract decorators) but the content would pass for
almost any implementation: trivially true postconditions, no stated
assumptions, no failure modes, placeholders left in proofs, or a
sensitive function (parser, auth, money) with no precondition at all.

This module never judges whether a contract is *true*. It only flags
contracts that say too little to be worth proving or testing against.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path

SEVERITY_DEDUCTION = {"error": 25, "warning": 12, "info": 5}

SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", "dist", "build"}
MARKDOWN_SUFFIXES = {".md", ".markdown"}
CONTRACT_DIR_NAMES = {"contracts", "specs", "proofs", "spec", "contract"}

# Names that mark a trust boundary. A function or contract named like
# one of these with no precondition is the classic weak contract.
SENSITIVE_TOKENS = {
    "parse", "parser", "auth", "authenticate", "authorize", "token",
    "session", "login", "password", "credential", "permission",
    "sandbox", "pay", "payment", "charge", "transfer", "refund",
    "withdraw", "deposit", "billing", "decrypt", "decode",
    "deserialize", "upload", "webhook", "signature", "verify",
}

SECTION_ALIASES = {
    "requires": "requires",
    "preconditions": "requires",
    "precondition": "requires",
    "ensures": "ensures",
    "postconditions": "ensures",
    "postcondition": "ensures",
    "guarantees": "ensures",
    "assumptions": "assumptions",
    "assumption": "assumptions",
    "failure modes": "failure_modes",
    "failure mode": "failure_modes",
    "failures": "failure_modes",
    "errors": "failure_modes",
    "error handling": "failure_modes",
    "rejection": "failure_modes",
}

TODO_RE = re.compile(r"\b(TODO|FIXME|XXX|HACK|admit|sorry)\b", re.IGNORECASE)
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
LABEL_RE = re.compile(
    r"^\s*(?:[-*]\s*)?\*\*(Requires|Ensures|Assumptions?|Failure modes?|Errors?)\s*:?\*\*\s*:?\s*(.*)$"
    r"|^\s*(Requires|Ensures|Assumptions?|Failure modes?|Errors?)\s*:\s*(.*)$",
    re.IGNORECASE,
)

# Postcondition lines that would hold for nearly any implementation.
TRIVIAL_PATTERNS = [
    re.compile(r"^\W*(true|always true|holds|is true)\W*$", re.I),
    re.compile(r"\b(result|output|return value|it)\s+is\s+not\s+(none|null|nil)\b", re.I),
    re.compile(r"\b(result|output)\s*!=\s*(none|null|nil)\b", re.I),
    re.compile(r"^\W*(returns?|produces?|gives?)\s+(a\s+)?(value|result|output)\W*$", re.I),
    re.compile(r"^\W*(succeeds|works|completes|runs|does not crash|no crash)\W*$", re.I),
    re.compile(r"\bnon-?empty\b.*\bonly\b|\bonly\b.*\bnon-?empty\b", re.I),
    re.compile(r"^\W*(the\s+)?(result|output)\s+is\s+(a\s+)?(string|list|dict|int|integer|bool|boolean|object)\W*$", re.I),
]

VAGUE_WORDS = {
    "appropriate", "appropriately", "properly", "correctly", "reasonable",
    "reasonably", "secure", "securely", "safe", "safely", "valid",
    "as expected", "normal", "sensible", "good",
}

STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "is", "are", "be",
    "must", "shall", "will", "with", "for", "on", "at", "by", "if",
    "when", "then", "than", "that", "this", "it", "its", "all", "any",
    "each", "every", "not", "no", "from", "into", "after", "before",
    "result", "output", "return", "returns", "value", "caller",
}


@dataclass
class Finding:
    file: str
    line: int
    rule: str
    severity: str
    message: str

    @property
    def deduction(self) -> int:
        return SEVERITY_DEDUCTION[self.severity]

    def to_dict(self) -> dict:
        return {
            "file": self.file,
            "line": self.line,
            "rule": self.rule,
            "severity": self.severity,
            "message": self.message,
            "deduction": self.deduction,
        }


@dataclass
class FileReport:
    file: str
    kind: str  # "markdown" or "python"
    findings: list[Finding] = field(default_factory=list)

    @property
    def score(self) -> int:
        return max(0, 100 - sum(f.deduction for f in self.findings))

    def to_dict(self) -> dict:
        return {
            "file": self.file,
            "kind": self.kind,
            "score": self.score,
            "findings": [f.to_dict() for f in self.findings],
        }


@dataclass
class ScanReport:
    files: list[FileReport] = field(default_factory=list)
    skipped: int = 0

    @property
    def score(self) -> int:
        if not self.files:
            return 100
        return round(sum(f.score for f in self.files) / len(self.files))

    @property
    def findings(self) -> list[Finding]:
        return [f for report in self.files for f in report.findings]

    def to_dict(self) -> dict:
        return {
            "score": self.score,
            "files_scanned": len(self.files),
            "files_skipped": self.skipped,
            "findings": [f.to_dict() for f in self.findings],
            "files": [f.to_dict() for f in self.files],
        }


def _tokens(name: str) -> set[str]:
    parts = re.split(r"[^A-Za-z]+", name)
    tokens: set[str] = set()
    for part in parts:
        for piece in re.findall(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+", part):
            tokens.add(piece.lower())
    return tokens


def _is_sensitive_name(name: str) -> bool:
    return bool(_tokens(name) & SENSITIVE_TOKENS)


def _significant_words(text: str) -> set[str]:
    words = re.findall(r"[a-z][a-z0-9_]{2,}", text.lower())
    return {w for w in words if w not in STOPWORDS}


# ---------------------------------------------------------------- markdown

@dataclass
class _Section:
    name: str
    line: int
    lines: list[tuple[int, str]] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(text for _, text in self.lines).strip()

    @property
    def content_lines(self) -> list[tuple[int, str]]:
        return [(n, t) for n, t in self.lines if t.strip() and t.strip() not in {"-", "*"}]


def _parse_sections(lines: list[str]) -> dict[str, _Section]:
    sections: dict[str, _Section] = {}
    current: _Section | None = None
    for number, raw in enumerate(lines, start=1):
        heading = HEADING_RE.match(raw)
        if heading:
            title = re.sub(r"[^a-z ]", "", heading.group(2).lower()).strip()
            title = re.sub(r"\s+", " ", title)
            canonical = SECTION_ALIASES.get(title)
            if canonical:
                current = sections.setdefault(canonical, _Section(canonical, number))
                continue
            current = None
            continue
        label = LABEL_RE.match(raw)
        if label:
            name = (label.group(1) or label.group(3)).lower()
            canonical = SECTION_ALIASES.get(name)
            if canonical:
                current = sections.setdefault(canonical, _Section(canonical, number))
                rest = label.group(2) if label.group(1) else label.group(4)
                if rest and rest.strip():
                    current.lines.append((number, rest.strip()))
                continue
        if current is not None:
            current.lines.append((number, raw))
    return sections


def _looks_like_contract(path: Path, text: str) -> bool:
    if any(part.lower() in CONTRACT_DIR_NAMES for part in path.parts):
        return True
    if "contract" in path.name.lower() or "spec" in path.name.lower():
        return True
    return bool(
        re.search(r"(?im)^#{1,6}\s+(requires|ensures|assumptions|failure modes)\b", text)
        or re.search(r"(?im)^\s*(?:[-*]\s*)?(\*\*)?(requires|ensures)\s*(\*\*)?\s*:", text)
    )


def scan_markdown(path: Path, display: str) -> FileReport | None:
    text = path.read_text(encoding="utf-8", errors="replace")
    return scan_markdown_text(path, display, text)


def scan_markdown_text(path: Path, display: str, text: str) -> FileReport | None:
    """Scan contract markdown already in memory (LSP documents).

    ``path`` is used only for naming heuristics (trust-boundary names,
    proofs/ directories); nothing is read from disk.
    """
    if not _looks_like_contract(path, text):
        return None
    lines = text.splitlines()
    report = FileReport(file=display, kind="markdown")
    sections = _parse_sections(lines)
    sensitive = _is_sensitive_name(path.stem) or any(
        _is_sensitive_name(line) for line in lines[:3]
    )

    def add(line: int, rule: str, severity: str, message: str) -> None:
        report.findings.append(Finding(display, line, rule, severity, message))

    for required, rule, severity in [
        ("requires", "missing-requires", "error"),
        ("ensures", "missing-ensures", "error"),
        ("assumptions", "missing-assumptions", "warning"),
        ("failure_modes", "missing-failure-modes", "warning"),
    ]:
        if required not in sections:
            label = required.replace("_", " ")
            add(1, rule, severity,
                f"contract has no {label} section; a reader cannot tell "
                f"what is {'assumed' if required == 'assumptions' else 'promised' if required == 'ensures' else 'required' if required == 'requires' else 'rejected'}")

    for section in sections.values():
        if not section.content_lines:
            add(section.line, "empty-section", "error",
                f"{section.name.replace('_', ' ')} section is present but empty")

    ensures = sections.get("ensures")
    requires = sections.get("requires")
    if ensures and ensures.content_lines:
        content = ensures.content_lines
        trivial = [
            (n, t) for n, t in content
            if any(p.search(t.strip(" -*`")) for p in TRIVIAL_PATTERNS)
        ]
        if len(trivial) == len(content):
            add(trivial[0][0], "trivial-ensures", "error",
                "every ensures line is trivially true (for example "
                "'result is not None'); almost any implementation passes")
        elif trivial:
            add(trivial[0][0], "trivial-ensures-line", "info",
                "one ensures line is trivially true and adds no guarantee")
        vague = [w for w in VAGUE_WORDS if re.search(rf"\b{re.escape(w)}\b", ensures.text, re.I)]
        concrete = re.search(r"\d|<=|>=|==|!=|<|>|`[^`]+`", ensures.text)
        if vague and not concrete:
            add(ensures.line, "vague-ensures", "warning",
                f"ensures relies on vague words ({', '.join(sorted(vague))}) "
                "with no bound, comparison or named value to check against")
        if sensitive and not re.search(
            r"\b(reject|deny|denied|error|fail|invalid|refuse|raise|exception|abort)\b",
            ensures.text, re.I,
        ):
            add(ensures.line, "missing-rejection", "warning",
                "sensitive contract (parser/auth/money naming) never says "
                "what happens to invalid input; rejection is unstated")

    if requires and ensures and requires.content_lines and ensures.content_lines:
        req_words = _significant_words(requires.text)
        ens_words = _significant_words(ensures.text)
        if len(req_words) >= 4:
            shared = req_words & ens_words
            if len(shared) / len(req_words) < 0.2:
                add(ensures.line, "ensures-weaker-than-requires", "warning",
                    "ensures barely mentions what requires names "
                    f"({', '.join(sorted(req_words - ens_words)[:5])}); "
                    "the guarantee looks weaker than the precondition")

    if sensitive and "requires" not in sections:
        add(1, "sensitive-missing-requires", "error",
            "contract is named like a trust boundary (parser/auth/money) "
            "but states no precondition on untrusted input")

    for number, raw in enumerate(lines, start=1):
        if TODO_RE.search(raw):
            in_proof = any(p.lower() == "proofs" for p in path.parts)
            add(number, "todo-in-proof" if in_proof else "todo-in-contract",
                "error" if in_proof else "warning",
                "placeholder left in a proof" if in_proof
                else "placeholder left in a contract")

    report.findings.sort(key=lambda f: (f.line, f.rule))
    return report


# ------------------------------------------------------------------ python

CONTRACT_DECORATORS = {"requires", "ensures", "contract"}


def _decorator_name(node: ast.expr) -> str | None:
    target = node.func if isinstance(node, ast.Call) else node
    if isinstance(target, ast.Name):
        return target.id
    if isinstance(target, ast.Attribute):
        return target.attr
    return None


def _is_trivial_expr(node: ast.expr) -> bool:
    if isinstance(node, ast.Constant):
        return node.value is True
    if isinstance(node, ast.BoolOp):
        return all(_is_trivial_expr(v) for v in node.values)
    if isinstance(node, ast.Compare) and len(node.ops) == 1:
        left, op, right = node.left, node.ops[0], node.comparators[0]
        # result is not None / result != None
        if isinstance(op, (ast.IsNot, ast.NotEq)) and (
            (isinstance(right, ast.Constant) and right.value is None)
            or (isinstance(left, ast.Constant) and left.value is None)
        ):
            return True
        # len(result) > 0 / len(result) >= 1
        if (
            isinstance(left, ast.Call)
            and isinstance(left.func, ast.Name)
            and left.func.id == "len"
            and isinstance(op, (ast.Gt, ast.GtE))
            and isinstance(right, ast.Constant)
            and right.value in (0, 1)
        ):
            return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        # isinstance(result, T) alone says nothing about the value
        return node.func.id == "isinstance"
    return False


def _lambda_body(decorator: ast.expr) -> ast.expr | None:
    if isinstance(decorator, ast.Call) and decorator.args:
        first = decorator.args[0]
        if isinstance(first, ast.Lambda):
            return first.body
    return None


def _names_in(node: ast.expr) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def scan_python(path: Path, display: str) -> FileReport | None:
    text = path.read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    lines = text.splitlines()
    report = FileReport(file=display, kind="python")
    found_any = False

    def add(line: int, rule: str, severity: str, message: str) -> None:
        report.findings.append(Finding(display, line, rule, severity, message))

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        decorators = {
            name: dec for dec in node.decorator_list
            if (name := _decorator_name(dec)) in CONTRACT_DECORATORS
        }
        docstring = ast.get_docstring(node) or ""
        doc_requires = bool(re.search(r"(?im)^\s*requires\s*:", docstring))
        doc_ensures = bool(re.search(r"(?im)^\s*ensures\s*:", docstring))
        doc_assumptions = bool(re.search(r"(?im)^\s*assumptions?\s*:", docstring))
        sensitive = _is_sensitive_name(node.name)
        has_contract = bool(decorators) or doc_requires or doc_ensures
        if not has_contract and not sensitive:
            continue
        if node.name.startswith("_") and not has_contract:
            continue
        found_any = True
        has_requires = "requires" in decorators or "contract" in decorators or doc_requires
        has_ensures = "ensures" in decorators or "contract" in decorators or doc_ensures

        if sensitive and not has_requires:
            add(node.lineno, "sensitive-missing-requires", "error",
                f"{node.name} is named like a trust boundary (parser/auth/money) "
                "but has no requires contract on its input")
        elif has_contract and not has_requires:
            add(node.lineno, "missing-requires", "warning",
                f"{node.name} states ensures but no requires")
        if has_contract and not has_ensures:
            add(node.lineno, "missing-ensures", "warning",
                f"{node.name} states requires but no ensures")
        if sensitive and has_contract and not doc_assumptions:
            add(node.lineno, "missing-assumptions", "info",
                f"{node.name} has a contract but no Assumptions: line in "
                "its docstring; environment assumptions are unstated")

        for clause in ("requires", "ensures"):
            decorator = decorators.get(clause)
            if decorator is None:
                continue
            body = _lambda_body(decorator)
            if body is not None and _is_trivial_expr(body):
                add(decorator.lineno, f"trivial-{clause}", "error",
                    f"{node.name} @{clause} is trivially true "
                    "(for example 'result is not None'); it excludes nothing")

        req_body = _lambda_body(decorators["requires"]) if "requires" in decorators else None
        ens_body = _lambda_body(decorators["ensures"]) if "ensures" in decorators else None
        if req_body is not None and ens_body is not None:
            req_names = _names_in(req_body) - {"result"}
            ens_names = _names_in(ens_body) - {"result"}
            if len(req_names) >= 2 and not (req_names & ens_names):
                add(decorators["ensures"].lineno, "ensures-weaker-than-requires",
                    "warning",
                    f"{node.name} ensures mentions none of what requires "
                    f"names ({', '.join(sorted(req_names))}); the guarantee "
                    "looks weaker than the precondition")

        for label, present in (("Requires", doc_requires), ("Ensures", doc_ensures)):
            if present:
                match = re.search(rf"(?im)^\s*{label}\s*:\s*$", docstring)
                if match:
                    add(node.lineno, "empty-section", "error",
                        f"{node.name} docstring {label}: section is empty")

    in_proof = any(p.lower() == "proofs" for p in path.parts)
    for number, raw in enumerate(lines, start=1):
        if TODO_RE.search(raw) and ("#" in raw or in_proof):
            found_any = True
            add(number, "todo-in-proof" if in_proof else "todo-in-contract",
                "error" if in_proof else "warning",
                "placeholder left in a proof" if in_proof
                else "placeholder left beside contract code")

    if not found_any:
        return None
    report.findings.sort(key=lambda f: (f.line, f.rule))
    return report


# -------------------------------------------------------------------- walk

def scan_path(root: Path) -> ScanReport:
    report = ScanReport()
    if root.is_file():
        candidates = [root]
        base = root.parent
    else:
        candidates = sorted(
            p for p in root.rglob("*")
            if p.is_file() and not any(part in SKIP_DIRS for part in p.parts)
        )
        base = root
    for path in candidates:
        suffix = path.suffix.lower()
        if suffix not in MARKDOWN_SUFFIXES and suffix != ".py":
            continue
        try:
            display = str(path.relative_to(base)) if root.is_dir() else path.name
        except ValueError:
            display = str(path)
        result = (
            scan_markdown(path, display)
            if suffix in MARKDOWN_SUFFIXES
            else scan_python(path, display)
        )
        if result is None:
            report.skipped += 1
        else:
            report.files.append(result)
    return report
