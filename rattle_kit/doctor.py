"""Environment checker for contract-first Rattle development.

One command answers "is this machine and repo ready to work on
Rattle with an agent?" Each check is pass, warn, or fail with a fix
hint. Failures (exit 1) are things that block work: no Python 3.9+,
no git. Warnings are things that slow you down: no gh login, no
agent brief, no contracts directory, no CI.

gh auth status is checked by exit code only; its output, which can
name accounts and hosts, is never printed. No tokens, ever.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

SIBLING_TOOLS = ("rattle-ensures", "rattle-gate", "rattle-review", "rattle-scan")


def _check(name, status, detail, fix=""):
    return {"name": name, "status": status, "detail": detail, "fix": fix}


def _run(argv, runner):
    try:
        proc = runner(argv, capture_output=True, text=True, timeout=5)
        return proc.returncode, (proc.stdout or "").strip()
    except (OSError, subprocess.TimeoutExpired):
        return None, ""


def run_checks(root: Path, which=shutil.which, runner=subprocess.run) -> list[dict]:
    checks = []

    version = sys.version_info
    if version >= (3, 9):
        checks.append(
            _check("python", "pass", f"Python {version.major}.{version.minor}.{version.micro}")
        )
    else:
        checks.append(
            _check(
                "python",
                "fail",
                f"Python {version.major}.{version.minor} is too old",
                "install Python 3.9 or newer",
            )
        )

    # git and gh probes are independent subprocesses; run them
    # concurrently so doctor latency is max(probes), not sum(probes).
    from concurrent.futures import ThreadPoolExecutor

    git, gh = which("git"), which("gh")
    probes = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        if git:
            probes["git"] = pool.submit(_run, [git, "--version"], runner)
        if gh:
            probes["gh"] = pool.submit(_run, [gh, "auth", "status"], runner)
        results = {name: fut.result() for name, fut in probes.items()}

    if git:
        code, out = results["git"]
        checks.append(_check("git", "pass", out or "git found"))
    else:
        checks.append(
            _check("git", "fail", "git not found on PATH", "install git; contracts and proofs live in version control")
        )

    if not gh:
        checks.append(
            _check("gh", "warn", "GitHub CLI not found", "install gh to publish repos and review PRs from the terminal")
        )
    elif results["gh"][0] == 0:
        checks.append(_check("gh", "pass", "gh installed and authenticated"))
    else:
        checks.append(
            _check("gh", "warn", "gh installed but not authenticated", "run: gh auth login")
        )

    briefs = [name for name in ("AGENTS.md", "CLAUDE.md") if (root / name).exists()]
    if briefs:
        checks.append(_check("agent-brief", "pass", f"{' and '.join(briefs)} present"))
    else:
        checks.append(
            _check(
                "agent-brief",
                "warn",
                "no AGENTS.md or CLAUDE.md",
                "run: rattle-kit init . --force  (agents need the contract-first brief)",
            )
        )

    contracts = root / "contracts"
    if contracts.is_dir():
        count = len(list(contracts.glob("*.md")))
        checks.append(_check("contracts", "pass", f"contracts/ present ({count} contract file(s))"))
    else:
        checks.append(
            _check(
                "contracts",
                "warn",
                "no contracts/ directory",
                "run: rattle-kit init . --force  (contracts are the part being trusted)",
            )
        )

    workflows = root / ".github" / "workflows"
    workflow_files = (
        sorted(workflows.glob("*.yml")) + sorted(workflows.glob("*.yaml"))
        if workflows.is_dir()
        else []
    )
    if workflow_files:
        checks.append(
            _check("ci", "pass", f"{len(workflow_files)} workflow(s) in .github/workflows/")
        )
    else:
        checks.append(
            _check(
                "ci",
                "warn",
                "no GitHub Actions workflow",
                "add CI so rattle-kit check and rattle-kit gate run on every PR",
            )
        )

    installed = [tool for tool in SIBLING_TOOLS if which(tool)]
    checks.append(
        _check(
            "rattle-tools",
            "pass",
            "ensures/gate/review/scan available as rattle-kit subcommands"
            + (f"; standalone also installed: {', '.join(installed)}" if installed else ""),
        )
    )

    if which("rattle"):
        checks.append(_check("rattle-compiler", "pass", "rattle found on PATH"))
    else:
        checks.append(
            _check(
                "rattle-compiler",
                "warn",
                "rattle compiler not on PATH",
                "expected for most people: Rattle is a research preview, "
                "x86-64 Linux only, and builds from source in hours; "
                "contract work does not need it",
            )
        )

    return checks


def format_checks(checks: list[dict]) -> str:
    marks = {"pass": "PASS", "warn": "WARN", "fail": "FAIL"}
    lines = ["rattle-kit doctor:"]
    for c in checks:
        lines.append(f"  [{marks[c['status']]}] {c['name']}: {c['detail']}")
        if c["fix"] and c["status"] != "pass":
            lines.append(f"         fix: {c['fix']}")
    fails = sum(1 for c in checks if c["status"] == "fail")
    warns = sum(1 for c in checks if c["status"] == "warn")
    lines.append(f"  {len(checks) - fails - warns} pass, {warns} warn, {fails} fail")
    return "\n".join(lines)
