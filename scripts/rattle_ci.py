#!/usr/bin/env python3
"""CI runner behind the rattle-kit GitHub Action.

Runs gate + lint + fmt --check, aggregates one JSON summary, writes
it to $GITHUB_OUTPUT (summary-json, ok, errors, warnings) and to
stdout, and exits according to --fail-level:

  error    fail on gate failure, lint errors, or fmt drift (default)
  warning  also fail on lint warnings
  never    always exit 0 (report only)

Heuristic checks only: a green run proves no contract true. It means
sensitive changes carried evidence, contracts say enough to review,
and contract layout is canonical.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path


def _run(argv: list[str], cwd: Path) -> tuple[int, dict | None, str]:
    env = dict(os.environ)
    # The action pip-installs rattle-kit, but keep the checkout that
    # ships this script importable too, so the runner also works
    # from a bare clone with no install step.
    action_root = str(Path(__file__).resolve().parent.parent)
    env["PYTHONPATH"] = action_root + os.pathsep + env.get("PYTHONPATH", "")
    proc = subprocess.run(
        [sys.executable, "-m", "rattle_kit", *argv],
        capture_output=True, text=True, cwd=cwd, env=env,
    )
    try:
        return proc.returncode, json.loads(proc.stdout), proc.stderr.strip()
    except (json.JSONDecodeError, ValueError):
        return proc.returncode, None, (proc.stdout + proc.stderr).strip()


def _auto_base(root: Path) -> str | None:
    proc = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", "HEAD~1"],
        capture_output=True, text=True, cwd=root,
    )
    return "HEAD~1" if proc.returncode == 0 else None


def run_ci(root: Path, contracts: str, base_ref: str,
           fail_level: str) -> tuple[dict, int]:
    root = root.resolve()
    checks: dict[str, dict] = {}
    errors = warnings = 0

    base = base_ref or _auto_base(root)
    if base:
        code, report, err = _run(["gate", "--base", base, "--json"], root)
        report = report or {"passed": False, "message": err or "gate failed to run"}
        checks["gate"] = {"base": base, "exit": code, **report}
        if not report.get("passed"):
            errors += 1
    else:
        checks["gate"] = {
            "status": "skipped",
            "message": "no base ref and no HEAD~1; pass base-ref with fetch-depth: 0",
        }

    code, report, err = _run(["lint", contracts, "--json"], root)
    report = report or {"ok": False, "errors": 1, "warnings": 0,
                        "diagnostics": [], "message": err}
    checks["lint"] = {"path": contracts, "exit": code, **report}
    errors += int(report.get("errors", 0))
    warnings += int(report.get("warnings", 0))

    code, report, err = _run(["fmt", contracts, "--check", "--json"], root)
    report = report or {"ok": False, "changed": 1, "files": [], "message": err}
    checks["fmt"] = {"path": contracts, "exit": code, **report}
    if not report.get("ok"):
        errors += max(1, int(report.get("changed", 1)))

    summary = {
        "ok": errors == 0,
        "errors": errors,
        "warnings": warnings,
        "fail_level": fail_level,
        "checks": checks,
        "limits": "heuristic CI checks; green proves no contract true",
    }
    if fail_level == "never":
        return summary, 0
    if fail_level == "warning":
        return summary, 0 if errors == 0 and warnings == 0 else 1
    return summary, 0 if errors == 0 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="rattle-ci")
    parser.add_argument("--path", default=".", help="repo root (default: .)")
    parser.add_argument("--contracts-path", default=None,
                        help="contracts dir for lint/fmt (default: path)")
    parser.add_argument("--base-ref", default="",
                        help="git base ref for gate (default: HEAD~1 if present)")
    parser.add_argument("--fail-level", choices=("error", "warning", "never"),
                        default="error")
    args = parser.parse_args(argv)

    summary, code = run_ci(
        Path(args.path), args.contracts_path or args.path,
        args.base_ref, args.fail_level,
    )
    text = json.dumps(summary, indent=2)
    print(text)
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"ok={str(summary['ok']).lower()}\n")
            fh.write(f"errors={summary['errors']}\n")
            fh.write(f"warnings={summary['warnings']}\n")
            fh.write("summary-json<<RATTLE_EOF\n")
            fh.write(json.dumps(summary) + "\nRATTLE_EOF\n")
    step = os.environ.get("GITHUB_STEP_SUMMARY")
    if step:
        with open(step, "a", encoding="utf-8") as fh:
            fh.write("## rattle-kit\n\n"
                     f"errors: {summary['errors']}, "
                     f"warnings: {summary['warnings']}, "
                     f"ok: {summary['ok']}\n\n"
                     "Heuristic checks only; green proves no contract true.\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
