"""Structural checks for a rattle-kit project.

This verifies that the scaffold is complete and that every contract
file carries Requires, Ensures, and Assumptions sections with actual
content under them. It proves nothing about any code; it only makes
sure the contract-first paperwork exists before proof work starts.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

REQUIRED_FILES = ("AGENTS.md", "CLAUDE.md", "README.md")
REQUIRED_DIRS = ("contracts", "specs", "proofs", "src")
REQUIRED_SECTIONS = ("requires", "ensures", "assumptions")
CONTRACT_DIRS = ("contracts", "specs")

_HEADING = re.compile(r"^#{1,6}\s+(.*?)\s*$", re.MULTILINE)


@dataclass
class Finding:
    path: str
    code: str
    message: str

    def as_dict(self) -> dict:
        return {"path": self.path, "code": self.code, "message": self.message}


@dataclass
class CheckResult:
    root: str
    findings: list[Finding] = field(default_factory=list)
    contracts_checked: int = 0

    @property
    def ok(self) -> bool:
        return not self.findings

    def as_dict(self) -> dict:
        return {
            "root": self.root,
            "ok": self.ok,
            "contracts_checked": self.contracts_checked,
            "findings": [f.as_dict() for f in self.findings],
        }


def _sections(text: str) -> dict[str, str]:
    """Map normalized heading text to the body under it."""
    matches = list(_HEADING.finditer(text))
    sections: dict[str, str] = {}
    for i, match in enumerate(matches):
        title = match.group(1).strip().lower()
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        sections[title] = text[start:end].strip()
    return sections


def _check_contract(path: Path, root: Path, result: CheckResult) -> None:
    rel = str(path.relative_to(root))
    text = path.read_text(encoding="utf-8", errors="replace")
    sections = _sections(text)
    for required in REQUIRED_SECTIONS:
        body = sections.get(required)
        if body is None:
            result.findings.append(
                Finding(rel, "MISSING_SECTION", f"contract has no '{required.title()}' section")
            )
        elif not body:
            result.findings.append(
                Finding(rel, "EMPTY_SECTION", f"'{required.title()}' section is empty")
            )


def check(root: Path) -> CheckResult:
    """Check scaffold completeness and contract structure under root."""
    root = Path(root)
    result = CheckResult(root=str(root))
    if not root.is_dir():
        result.findings.append(Finding(str(root), "NOT_A_DIRECTORY", "path is not a directory"))
        return result

    for name in REQUIRED_FILES:
        if not (root / name).is_file():
            result.findings.append(Finding(name, "MISSING_FILE", "required scaffold file is missing"))
    for name in REQUIRED_DIRS:
        if not (root / name).is_dir():
            result.findings.append(Finding(name, "MISSING_DIR", "required scaffold folder is missing"))

    agents = root / "AGENTS.md"
    if agents.is_file():
        text = agents.read_text(encoding="utf-8", errors="replace").lower()
        if "contract" not in text:
            result.findings.append(
                Finding("AGENTS.md", "BRIEF_MISSING_CONTRACT", "agent brief does not mention contracts")
            )

    contract_files: list[Path] = []
    for dirname in CONTRACT_DIRS:
        folder = root / dirname
        if folder.is_dir():
            contract_files.extend(sorted(folder.glob("*.md")))
    if (root / "contracts").is_dir() and not list((root / "contracts").glob("*.md")):
        result.findings.append(
            Finding("contracts", "NO_CONTRACTS", "contracts/ contains no contract files")
        )
    for path in contract_files:
        result.contracts_checked += 1
        _check_contract(path, root, result)
    return result
