"""Command line: rattle-ensures scan <path> [--json] [--fail-under N]"""

from __future__ import annotations

import argparse
import json
import os
import sys

from .scanner import scan_path


def main(argv: list[str] | None = None) -> int:
    """Run the CLI.

    Requires: argv is None or a list of argument strings
    Ensures: result is 0 on pass, 1 below the coverage gate, 2 on a bad path
    """
    parser = argparse.ArgumentParser(
        prog="rattle-kit ensures",
        description="Check that public functions state a contract.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    scan = sub.add_parser("scan", help="scan Python files for contract coverage")
    scan.add_argument("path", help="file or directory to scan")
    scan.add_argument("--json", action="store_true", help="emit JSON")
    scan.add_argument(
        "--fail-under",
        type=float,
        default=None,
        metavar="N",
        help="exit 1 if coverage percent is below N (CI gate)",
    )
    args = parser.parse_args(argv)

    if not os.path.exists(args.path):
        print(f"rattle-ensures: no such path: {args.path}", file=sys.stderr)
        return 2

    report = scan_path(args.path)

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for fn in report["uncovered"]:
            note = (
                "partial docstring contract (needs both Requires: and Ensures:)"
                if fn["contract"] == "partial-docstring"
                else "no contract"
            )
            print(f"{fn['file']}:{fn['line']} {fn['name']}: {note}")
        for error in report["errors"]:
            print(f"rattle-ensures: could not parse {error}", file=sys.stderr)
        print(
            f"rattle-ensures: {report['covered']}/{report['total']} public functions "
            f"have contracts ({report['coverage']:.1f}% coverage, "
            f"{report['files_scanned']} file(s) scanned)"
        )

    if args.fail_under is not None and report["coverage"] < args.fail_under:
        if not args.json:
            print(
                f"rattle-ensures: coverage {report['coverage']:.1f}% is below "
                f"the {args.fail_under:g}% gate",
                file=sys.stderr,
            )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
