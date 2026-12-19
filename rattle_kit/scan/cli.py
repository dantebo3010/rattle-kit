"""Command line interface for rattle-scan.

Exit codes: 0 score meets the gate, 1 score below --fail-under,
2 usage error or no contract files found (unless --allow-empty).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .scanner import ScanReport, scan_path


def _render(report: ScanReport, fail_under: int) -> str:
    lines: list[str] = []
    for file_report in report.files:
        lines.append(f"{file_report.file}: score {file_report.score}/100")
        for finding in file_report.findings:
            lines.append(
                f"  {finding.file}:{finding.line} "
                f"[{finding.severity.upper()}] {finding.rule}: {finding.message}"
            )
    verdict = "pass" if report.score >= fail_under else "FAIL"
    lines.append(
        f"rattle-scan: {len(report.files)} contract file(s), "
        f"{len(report.findings)} finding(s), score {report.score}/100 "
        f"(gate {fail_under}) {verdict}"
    )
    lines.append(
        "Heuristics only: this flags contracts that say too little, "
        "it does not prove any contract true."
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="rattle-kit scan",
        description="Scan contract/spec markdown and Python contract "
        "decorators for weak contracts that look strong but say nothing.",
    )
    parser.add_argument("path", nargs="?", default=".",
                        help="file or directory to scan (default: .)")
    parser.add_argument("--json", action="store_true",
                        help="emit the report as JSON")
    parser.add_argument("--fail-under", type=int, default=70, metavar="N",
                        help="exit 1 when the score is below N (default: 70; "
                        "0 reports without gating)")
    parser.add_argument("--allow-empty", action="store_true",
                        help="pass when no contract files are found "
                        "(default: exit 2, an empty scan proves nothing)")
    parser.add_argument("--version", action="version",
                        version=f"rattle-scan {__version__}")
    args = parser.parse_args(argv)

    if not 0 <= args.fail_under <= 100:
        parser.error("--fail-under must be between 0 and 100")
    root = Path(args.path)
    if not root.exists():
        print(f"rattle-scan: path does not exist: {root}", file=sys.stderr)
        return 2

    report = scan_path(root)
    if not report.files and not args.allow_empty:
        message = (
            "rattle-scan: no contract files found under "
            f"{root} ({report.skipped} file(s) skipped as non-contracts). "
            "Use --allow-empty to pass anyway."
        )
        if args.json:
            payload = report.to_dict()
            payload["error"] = "no contract files found"
            print(json.dumps(payload, indent=2))
        else:
            print(message, file=sys.stderr)
        return 2

    if args.json:
        payload = report.to_dict()
        payload["fail_under"] = args.fail_under
        payload["passed"] = report.score >= args.fail_under
        print(json.dumps(payload, indent=2))
    else:
        print(_render(report, args.fail_under))
    return 0 if report.score >= args.fail_under else 1


if __name__ == "__main__":
    raise SystemExit(main())
