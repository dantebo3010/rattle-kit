"""rattle-gate command line interface.

Exit codes: 0 gate passed, 1 gate failed, 2 usage or I/O error.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys

from .config import ConfigError, load_config
from .gate import EVIDENCE_HINT, evaluate


def _git_changed(base: str) -> list:
    """Changed files between base and HEAD, three-dot diff first."""
    for spec in (f"{base}...HEAD", base):
        proc = subprocess.run(
            ["git", "diff", "--name-only", spec],
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            return [line for line in proc.stdout.splitlines() if line.strip()]
    raise RuntimeError(
        f"git diff against {base!r} failed. Is this a git repo, and is the "
        f"base ref fetched? In CI, check out with fetch-depth: 0."
    )


def _read_files_from(path: str) -> list:
    if path == "-":
        return sys.stdin.read().splitlines()
    with open(path, encoding="utf-8") as fh:
        return fh.read().splitlines()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rattle-kit gate",
        description=(
            "Fail a change that touches security-sensitive code (auth, "
            "payments, parsers, crypto, permissions...) without evidence: "
            "tests, specs, proofs, contracts, or a PROOF.md note."
        ),
    )
    parser.add_argument("files", nargs="*", help="changed file paths")
    parser.add_argument(
        "--files-from",
        metavar="FILE",
        help="read changed file paths from FILE, one per line ('-' for stdin)",
    )
    parser.add_argument(
        "--base",
        metavar="REF",
        help="git base ref; changed files come from git diff --name-only REF...HEAD",
    )
    parser.add_argument(
        "--config",
        metavar="FILE",
        help="config file (default: ./rattle-gate.toml if present)",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--packet", action="store_true",
                        help="emit FailurePacket JSON (one schema "
                             "across oracle/fuzz/equiv/gate)")
    parser.add_argument(
        "--classify", action="store_true",
        help="add per-file sensitivity classification (risk tier, "
             "required evidence) to output",
    )
    parser.add_argument("--cache-dir", default=".rattle-cache",
                        help="classification cache directory")
    parser.add_argument("--no-cache", action="store_true",
                        help="do not read or write the classification cache")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)

    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"rattle-gate: config error: {exc}", file=sys.stderr)
        return 2

    changed = list(args.files)
    try:
        if args.files_from:
            changed.extend(_read_files_from(args.files_from))
        if args.base:
            changed.extend(_git_changed(args.base))
    except OSError as exc:
        print(f"rattle-gate: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(f"rattle-gate: {exc}", file=sys.stderr)
        return 2

    if not changed:
        print(
            "rattle-gate: no changed files given. Pass paths, --files-from, or --base.",
            file=sys.stderr,
        )
        return 2

    result = evaluate(changed, config)

    classification = None
    if args.classify:
        from ..classify import classify_paths
        classification = classify_paths(changed, args.cache_dir,
                                        not args.no_cache)

    if args.packet:
        from ..failure import packet_envelope, packets_from_gate
        print(json.dumps(packet_envelope(
            "gate", result.passed, packets_from_gate(result.to_dict())),
            indent=2))
    elif args.json:
        report = result.to_dict()
        if classification is not None:
            report["classification"] = classification
        print(json.dumps(report, indent=2))
    else:
        if result.sensitive:
            print("Sensitive files changed:")
            for s in result.sensitive:
                print(f"  {s.path}  [{', '.join(s.categories)}]")
        if result.evidence:
            print("Evidence files changed:")
            for path in result.evidence:
                print(f"  {path}")
        print(result.message)
        if not result.passed:
            print(EVIDENCE_HINT)
        if classification is not None:
            print(f"classify: overall risk={classification['risk_tier']}, "
                  f"required evidence: "
                  f"{', '.join(classification['required_evidence']) or 'none'} "
                  f"(cache {'hit' if classification['cache']['hit'] else 'miss'})")

    return 0 if result.passed else 1


if __name__ == "__main__":
    sys.exit(main())
