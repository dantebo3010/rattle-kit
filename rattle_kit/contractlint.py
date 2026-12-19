"""Contract linter with machine-readable, agent-fixable diagnostics.

Reuses the rattle-scan heuristics; every diagnostic carries a stable
code, severity, file, line, message, and a ``fix`` string an agent
can apply without guessing. Heuristic only: lint never judges
whether a contract is true, only whether it says enough to prove
or test against.
"""

from __future__ import annotations

from pathlib import Path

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


def lint_path(path: Path) -> dict:
    report = scan_path(path)
    return _diagnostics(report.findings, len(report.files), str(path))


def lint_text(text: str, display: str = "untitled.md") -> dict:
    """Lint contract markdown in memory (LSP documents, agents).

    ``display`` drives naming heuristics only; nothing is read from
    or written to disk. A document with no contract sections at all
    still gets the RK014 diagnostic instead of silence.
    """
    report = scan_markdown_text(Path(display), display, text)
    if report is None:
        return _diagnostics([], 0, display)
    return _diagnostics(report.findings, 1, display)
