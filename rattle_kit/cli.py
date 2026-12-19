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


def _cmd_bench(args: argparse.Namespace) -> int:
    from .bench import BenchError, format_report, load_config, run_bench

    config_path = Path(args.config)
    try:
        config = load_config(config_path)
        report = run_bench(
            config, config_path.resolve().parent, repeats_override=args.repeats
        )
    except BenchError as exc:
        print(f"rattle-kit bench: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_report(report))
    return 0 if report["correct"] else 1


def _cmd_doctor(args: argparse.Namespace) -> int:
    from .doctor import format_checks, run_checks

    root = Path(args.directory)
    if not root.exists():
        print(f"rattle-kit doctor: {root} does not exist", file=sys.stderr)
        return 2
    checks = run_checks(root)
    fails = sum(1 for c in checks if c["status"] == "fail")
    if args.json:
        print(
            json.dumps(
                {
                    "root": str(root),
                    "ok": fails == 0,
                    "checks": checks,
                },
                indent=2,
            )
        )
    else:
        print(format_checks(checks))
    return 1 if fails else 0


_DELEGATED = ("ensures", "gate", "review", "scan")


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in _DELEGATED:
        # Dispatch directly so the vendored tool sees its own flags,
        # including --help, exactly as the standalone CLI would.
        return _make_delegate(argv[0])(
            argparse.Namespace(rest=argv[1:])
        )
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

    p_bench = sub.add_parser(
        "bench",
        help="benchmark implementations of one spec, correctness gate first",
    )
    p_bench.add_argument("config", help="bench config JSON (or TOML on Python 3.11+)")
    p_bench.add_argument("--repeats", type=int, default=None, help="override config repeats")
    p_bench.add_argument("--json", action="store_true", help="machine-readable output")
    p_bench.set_defaults(func=_cmd_bench)

    p_doctor = sub.add_parser(
        "doctor", help="check this machine and repo are ready for Rattle work"
    )
    p_doctor.add_argument("directory", nargs="?", default=".", help="project directory (default: .)")
    p_doctor.add_argument("--json", action="store_true", help="machine-readable output")
    p_doctor.set_defaults(func=_cmd_doctor)

    # Vendored sibling tools, one toolchain: each delegates to the
    # subpackage copied from its standalone repo (same author, MIT),
    # so rattle-kit is self-contained with no extra installs.
    for name, help_text in (
        ("ensures", "runtime requires/ensures contracts for Python (rattle-ensures)"),
        ("gate", "CI gate: no sensitive change without evidence (rattle-gate)"),
        ("review", "flag contract weakening in a git diff (rattle-review)"),
        ("scan", "find weak or trivial contracts (rattle-scan)"),
    ):
        p = sub.add_parser(name, help=help_text, add_help=False)
        p.add_argument("rest", nargs=argparse.REMAINDER)
        p.set_defaults(func=_make_delegate(name))

    args = parser.parse_args(argv)
    return args.func(args)


def _make_delegate(name: str):
    def run(args: argparse.Namespace) -> int:
        if name == "ensures":
            from .ensures.cli import main as tool_main
        elif name == "gate":
            from .gate.cli import main as tool_main
        elif name == "review":
            from .review.cli import main as tool_main
        else:
            from .scan.cli import main as tool_main
        return tool_main(args.rest)

    return run


if __name__ == "__main__":
    raise SystemExit(main())
