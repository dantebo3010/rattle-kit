"""Command line interface for rattle-kit.

Exit codes: 0 success, 1 check findings or refused scaffold,
2 usage error (argparse) or unreadable path.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .checker import check
from .scaffold import scaffold


def _cmd_init(args: argparse.Namespace) -> int:
    target = Path(args.directory)
    try:
        created = scaffold(target, force=args.force)
    except FileExistsError as exc:
        print(f"rattle-kit: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"rattle-kit: could not scaffold {target}: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({"root": str(target), "created": [str(p) for p in created]}, indent=2))
    else:
        print(f"rattle-kit: scaffolded {target} ({len(created)} files)")
        for path in created:
            print(f"  {path}")
        print("Next: read AGENTS.md, pick a contract in contracts/, get it approved.")
        print("Rattle is a research preview; nothing here is proved or production-safe.")
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    root = Path(args.directory)
    if not root.exists():
        print(f"rattle-kit: {root} does not exist", file=sys.stderr)
        return 2
    result = check(root)
    if args.json:
        print(json.dumps(result.as_dict(), indent=2))
    elif result.ok:
        print(
            f"rattle-kit: OK, scaffold complete, {result.contracts_checked} contract(s) "
            "with Requires, Ensures and Assumptions. Structure only; nothing is proved."
        )
    else:
        for finding in result.findings:
            print(f"[ERROR] {finding.path} {finding.code}: {finding.message}")
        print(f"rattle-kit: {len(result.findings)} problem(s) found")
    return 0 if result.ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="rattle-kit",
        description=(
            "Scaffold and check contract-first Rattle projects: agent brief, "
            "contract templates for real security boundaries, and structural "
            "checks. Rattle itself is a research preview; this tool proves nothing."
        ),
    )
    parser.add_argument("--version", action="version", version=f"rattle-kit {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_init = sub.add_parser("init", help="scaffold a new contract-first Rattle project")
    p_init.add_argument("directory", help="directory to create the project in")
    p_init.add_argument("--force", action="store_true", help="scaffold into a non-empty directory")
    p_init.add_argument("--json", action="store_true", help="machine-readable output")
    p_init.set_defaults(func=_cmd_init)

    p_check = sub.add_parser("check", help="verify scaffold and contract structure")
    p_check.add_argument("directory", nargs="?", default=".", help="project directory (default: .)")
    p_check.add_argument("--json", action="store_true", help="machine-readable output")
    p_check.set_defaults(func=_cmd_check)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
