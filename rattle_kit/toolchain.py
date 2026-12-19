"""Toolchain check and pinned install plan, agent-first.

`toolchain check` answers, in human or --json form: what platform is
this, which tools exist, and what exact command fixes each gap. An
agent should never have to guess an install command.

`toolchain install` prints a pinned plan first and downloads nothing
by default. `--dry-run` is plan only. Without `--yes` it refuses.
With `--yes` the only fetch is a git clone of the Rattle repository
URL documented in this project's README; no unknown binaries, ever,
and the cloned commit is printed so it can be pinned and verified.

Honest limits, repeated in output: the Rattle compiler is a research
preview, x86-64 Linux only, not maintained, and builds from source
in hours. Contract work with rattle-kit needs none of it.
"""

from __future__ import annotations

import platform
import shutil
import subprocess
import sys
from pathlib import Path

# The only fetch source: documented in README.md and pyproject.toml.
RATTLE_REPO_URL = "https://github.com/anthropics/rattle"

LIMITS = (
    "Rattle compiler: research preview, x86-64 Linux only, not "
    "maintained, builds from source in hours. Contract work with "
    "rattle-kit does not need it."
)

_FIXES = {
    "Linux": {
        "python": "sudo apt-get install -y python3 python3-pip",
        "git": "sudo apt-get install -y git",
        "gh": "sudo apt-get install -y gh && gh auth login",
        "blender": "sudo apt-get install -y blender",
    },
    "Darwin": {
        "python": "brew install python@3.12",
        "git": "brew install git",
        "gh": "brew install gh && gh auth login",
        "blender": "brew install --cask blender",
    },
    "Windows": {
        "python": "winget install Python.Python.3.12",
        "git": "winget install Git.Git",
        "gh": "winget install GitHub.cli && gh auth login",
        "blender": "winget install BlenderFoundation.Blender",
    },
}


def _version(argv, runner):
    try:
        proc = runner(argv, capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = (proc.stdout or proc.stderr or "").strip().splitlines()
    return out[0] if out and proc.returncode == 0 else None


def check_toolchain(which=shutil.which, runner=subprocess.run,
                    system=None, machine=None) -> dict:
    system = system or platform.system()
    machine = machine or platform.machine()
    fixes = _FIXES.get(system, _FIXES["Linux"])
    tools = []

    version = sys.version_info
    tools.append({
        "name": "python",
        "present": version >= (3, 9),
        "version": f"Python {version.major}.{version.minor}.{version.micro}",
        "fix": "" if version >= (3, 9) else fixes["python"],
    })
    for name, argv in (
        ("git", ["--version"]),
        ("gh", ["--version"]),
        ("blender", ["--version"]),
        ("rattle", ["--version"]),
    ):
        path = which(name)
        entry = {"name": name, "present": bool(path), "path": path or "",
                 "version": _version([path] + argv, runner) if path else None,
                 "fix": ""}
        if name == "gh" and path:
            try:
                code = runner([path, "auth", "status"],
                              capture_output=True, text=True, timeout=15).returncode
            except (OSError, subprocess.TimeoutExpired):
                code = None
            entry["authenticated"] = code == 0
            if code != 0:
                entry["fix"] = "gh auth login"
        if not path:
            entry["fix"] = fixes.get(
                name,
                "build from source: git clone " + RATTLE_REPO_URL
                + " (hours; x86-64 Linux only, research preview)",
            )
        tools.append(entry)

    rattle_ready = system == "Linux" and machine in ("x86_64", "AMD64")
    return {
        "platform": system,
        "arch": machine,
        "rattle_compiler_supported_here": rattle_ready,
        "tools": tools,
        "limits": LIMITS,
    }


def format_check(report: dict) -> str:
    lines = [
        f"rattle-kit toolchain: {report['platform']} {report['arch']}",
        "  Rattle compiler supported here: "
        + ("yes (x86-64 Linux)" if report["rattle_compiler_supported_here"]
           else "no (compiler is x86-64 Linux only)"),
    ]
    for tool in report["tools"]:
        mark = "PASS" if tool["present"] else "MISS"
        detail = tool.get("version") or tool.get("path") or "not found"
        if tool["name"] == "gh" and tool["present"]:
            detail += ", authenticated" if tool.get("authenticated") else ", not authenticated"
        lines.append(f"  [{mark}] {tool['name']}: {detail}")
        if tool["fix"]:
            lines.append(f"         fix: {tool['fix']}")
    lines.append("  " + report["limits"])
    return "\n".join(lines)


def install_plan(report: dict, dest: str = "rattle") -> dict:
    fixes = _FIXES.get(report["platform"], _FIXES["Linux"])
    steps = [
        {
            "step": "rattle-kit itself",
            "command": "pip install git+https://github.com/gsing120/rattle-kit",
            "source": "GitHub; not on PyPI yet, as documented in README.md",
            "verify": "rattle-kit --version",
        },
    ]
    for tool in report["tools"]:
        if tool["name"] in ("git", "gh", "blender") and not tool["present"]:
            steps.append({
                "step": f"install {tool['name']}",
                "command": fixes[tool["name"]],
                "source": "OS package manager",
                "verify": f"{tool['name']} --version",
            })
    steps.append({
        "step": "fetch Rattle compiler source (only fetch this tool performs)",
        "command": f"git clone {RATTLE_REPO_URL} {dest}",
        "source": RATTLE_REPO_URL + " (documented in README.md)",
        "verify": f"git -C {dest} rev-parse HEAD  # pin this commit; "
                  "checksum any archive with sha256sum before use",
    })
    steps.append({
        "step": "build Rattle compiler (manual, hours)",
        "command": f"see {dest}/README.md build instructions",
        "source": "upstream docs in the clone",
        "verify": "rattle --version",
    })
    return {
        "platform": report["platform"],
        "arch": report["arch"],
        "rattle_compiler_supported_here": report["rattle_compiler_supported_here"],
        "dest": dest,
        "steps": steps,
        "limits": LIMITS,
        "downloads": "nothing without --yes; with --yes only the git clone above",
    }


def format_plan(plan: dict) -> str:
    lines = [f"rattle-kit toolchain install plan ({plan['platform']} {plan['arch']}):"]
    for i, step in enumerate(plan["steps"], 1):
        lines.append(f"  {i}. {step['step']}")
        lines.append(f"     $ {step['command']}")
        lines.append(f"     source: {step['source']}")
        lines.append(f"     verify: {step['verify']}")
    lines.append("  " + plan["limits"])
    lines.append("  " + plan["downloads"] + ".")
    return "\n".join(lines)


def execute_install(plan: dict, runner=subprocess.run) -> dict:
    """With explicit --yes: perform only the documented git clone."""
    dest = Path(plan["dest"])
    if dest.exists():
        return {"ok": True, "action": "clone skipped, destination exists",
                "dest": str(dest)}
    proc = runner(["git", "clone", RATTLE_REPO_URL, str(dest)],
                  capture_output=True, text=True, timeout=1800)
    if proc.returncode != 0:
        return {"ok": False, "action": "git clone failed",
                "error": (proc.stderr or "").strip()[-500:],
                "fix": "check network and git, then re-run with --yes"}
    head = _version(["git", "-C", str(dest), "rev-parse", "HEAD"], runner)
    return {"ok": True, "action": "cloned", "dest": str(dest),
            "pinned_commit": head,
            "next": "build manually per upstream README (hours); "
                    "contract work does not need the compiler"}
