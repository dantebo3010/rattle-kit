"""Contract linter with machine-readable, agent-fixable diagnostics.

Reuses the rattle-scan heuristics; every diagnostic carries a stable
code, severity, file, line, message, and a ``fix`` string an agent
can apply without guessing. Heuristic only: lint never judges
whether a contract is true, only whether it says enough to prove
or test against.
"""

from __future__ import annotations

from pathlib import Path
import re

from .scan.scanner import scan_markdown_text, scan_path

_CODES = {
    "missing-requires": ("RK001", "Add a '## Requires' section naming every precondition on untrusted input, then run: rattle-kit fmt <file>"),
    "missing-ensures": ("RK002", "Add a '## Ensures' section stating the guarantee in checkable terms (bounds, comparisons, named values)"),
    "missing-assumptions": ("RK003", "Add a '## Assumptions' section listing environment facts the proof rests on (keys, clocks, machine model)"),
    "missing-failure-modes": ("RK004", "Add a '## Failure modes' section naming how invalid input is rejected and what state survives rejection"),
    "empty-section": ("RK005", "Write at least one concrete clause in the empty section, or delete the heading"),
    "trivial-ensures": ("RK006", "Replace trivial ensures with the real guarantee: what value, within what bound, rejected when"),
    "trivial-ensures-line": ("RK007", "Delete the trivial ensures line; it adds no guarantee"),
    "vague-ensures": ("RK008", "Replace vague words with a bound, comparison, or named value an agent can check mechanically"),
    "missing-rejection": ("RK009", "State rejection explicitly in Ensures: invalid input is rejected, default deny, no partial effects"),
    "ensures-weaker-than-requires": ("RK010", "Strengthen Ensures to mention and bound everything Requires names; never weaken Requires to match"),
    "sensitive-missing-requires": ("RK011", "Add '## Requires' with preconditions on the untrusted input at this trust boundary"),
    "todo-in-contract": ("RK012", "Resolve the placeholder or delete it; a contract with TODO/admit/sorry is not reviewable"),
    "todo-in-proof": ("RK013", "Close the proof hole or mark the claim unproved in certify; admit/sorry must not ship"),
    "secret-logged-or-returned": ("RK015", "Secret<T> values must never be logged, printed, or returned; return a status or a redacted handle instead"),
    "secret-variable-time": ("RK016", "Compare secrets in constant time and say so in Ensures; never branch on secret bytes"),
    "effects-undeclared": ("RK017", "Declare effects explicitly: add '- effects: io|network|fs|none' naming every side effect"),
    "effects-unbounded": ("RK018", "Bound every effect: name the exact path/host/table, never 'the filesystem' or 'the network' in general"),
    "not-a-contract": ("RK014", "Add Requires/Ensures/Assumptions sections, or point lint at a contracts/ directory"),
}


def _diagnostics(findings, files_linted: int, display: str) -> dict:
    diagnostics = []
    for finding in findings:
        code, fix = _CODES.get(
            finding.rule,
            ("RK099", "Read the finding and strengthen the contract; then re-run rattle-kit lint"),
        )
        diagnostics.append({
            "code": code,
            "rule": finding.rule,
            "severity": finding.severity,
            "file": finding.file,
            "line": finding.line,
            "message": finding.message,
            "fix": fix,
        })
    if not files_linted:
        code, fix = _CODES["not-a-contract"]
        diagnostics.append({
            "code": code, "rule": "not-a-contract", "severity": "error",
            "file": display, "line": 1,
            "message": "no contract markdown or contracted Python found here",
            "fix": fix,
        })
    diagnostics.sort(key=lambda d: (d["file"], d["line"], d["code"]))
    errors = sum(1 for d in diagnostics if d["severity"] == "error")
    return {
        "ok": not diagnostics,
        "files_linted": files_linted,
        "errors": errors,
        "warnings": sum(1 for d in diagnostics if d["severity"] == "warning"),
        "diagnostics": diagnostics,
        "limits": "heuristic lint; says nothing about whether the contract is true or proved",
    }



_SECRET_WORD = re.compile(r"secret|password|credential|private[_ ]key|api[_ ]key|token", re.I)
_SECRET_BAD = re.compile(r"\b(log|print|return|echo|send|expose)\b[^.\n]*\b(secret|password|credential|token|key)\b|\b(secret|password|credential|token)\b[^.\n]*\b(logged|printed|returned|exposed)\b", re.I)
_EFFECT_WORD = re.compile(r"\b(network|socket|http|filesystem|file system|disk|database|writes? to|reads? from|sends?|uploads?|downloads?)\b", re.I)
_EFFECT_DECL = re.compile(r"effects?\s*:\s*(io|network|fs|none)", re.I)


def extra_diagnostics(text: str, display: str) -> list[dict]:
    """Effects/Secret rules (RK015-RK018) over contract text."""
    out = []
    lines = text.splitlines()
    has_secret = bool(_SECRET_WORD.search(text))
    for i, line in enumerate(lines, 1):
        low = line.lower()
        negated = any(w in low for w in ("never", "must not", "not be", "no "))
        if has_secret and _SECRET_BAD.search(line) and not negated:
            code, fix = _CODES["secret-logged-or-returned"]
            out.append({"code": code, "rule": "secret-logged-or-returned",
                        "severity": "error", "file": display, "line": i,
                        "message": "secret value appears logged/returned/exposed",
                        "fix": fix})
        if has_secret and re.search(r"compar|equal|match", low) and \
                "constant" not in low and not negated:
            code, fix = _CODES["secret-variable-time"]
            out.append({"code": code, "rule": "secret-variable-time",
                        "severity": "warning", "file": display, "line": i,
                        "message": "secret comparison without constant-time clause",
                        "fix": fix})
    if _EFFECT_WORD.search(text) and not _EFFECT_DECL.search(text):
        code, fix = _CODES["effects-undeclared"]
        out.append({"code": code, "rule": "effects-undeclared",
                    "severity": "warning", "file": display, "line": 1,
                    "message": "side effects mentioned but no effects declaration",
                    "fix": fix})
    if re.search(r"effects?\s*:\s*(network|fs)\s*$", text, re.M | re.I):
        code, fix = _CODES["effects-unbounded"]
        out.append({"code": code, "rule": "effects-unbounded",
                    "severity": "warning", "file": display, "line": 1,
                    "message": "effects declared without naming exact path/host",
                    "fix": fix})
    return out


def _merge(report: dict, extra: list[dict]) -> dict:
    if extra:
        report["diagnostics"] = sorted(
            report["diagnostics"] + extra,
            key=lambda d: (d["file"], d["line"], d["code"]))
        report["errors"] = sum(1 for d in report["diagnostics"]
                                if d["severity"] == "error")
        report["warnings"] = sum(1 for d in report["diagnostics"]
                                  if d["severity"] == "warning")
        report["ok"] = not report["diagnostics"]
    return report

def lint_path(path: Path) -> dict:
    report = scan_path(path)
    result = _diagnostics(report.findings, len(report.files), str(path))
    files = [path] if path.is_file() else sorted(path.rglob("*.md"))
    extra = []
    for f in files:
        try:
            extra += extra_diagnostics(
                f.read_text(encoding="utf-8", errors="replace"), str(f))
        except OSError:
            pass
    return _merge(result, extra)


def lint_text(text: str, display: str = "untitled.md") -> dict:
    """Lint contract markdown in memory (LSP documents, agents).

    ``display`` drives naming heuristics only; nothing is read from
    or written to disk. A document with no contract sections at all
    still gets the RK014 diagnostic instead of silence.
    """
    report = scan_markdown_text(Path(display), display, text)
    if report is None:
        return _merge(_diagnostics([], 0, display),
                      extra_diagnostics(text, display))
    return _merge(_diagnostics(report.findings, 1, display),
                  extra_diagnostics(text, display))
