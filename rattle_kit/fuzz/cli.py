"""rattle-fuzz command line: gen a standalone test, or run a spec now.

Exit codes: 0 pass / generated, 1 counterexample found, 2 spec or
usage error.
"""

import argparse
import json
import sys

from . import __version__
from .codegen import generate_test, test_name
from .engine import run_spec
from .spec import SpecError, load_spec


def _parser():
    parser = argparse.ArgumentParser(
        prog="rattle-kit fuzz",
        description="Generate and run property/fuzz tests from contract specs. "
        "A contract nobody tests against hostile inputs is just a comment.",
    )
    parser.add_argument("--version", action="version", version="rattle-kit fuzz " + __version__)
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("gen", help="generate a standalone pytest-style test file")
    gen.add_argument("spec", help="path to a .json or .toml contract spec")
    gen.add_argument("-o", "--output", help="write the test file here (default: stdout)")
    gen.add_argument("--target", help="override the spec target, module:function")
    gen.add_argument("--seed", type=int, help="override the spec seed")
    gen.add_argument("--cases", type=int, help="override the number of generated cases")
    gen.add_argument("--json", action="store_true", help="emit a JSON report")

    run = sub.add_parser("run", help="run a spec now and report any counterexample")
    run.add_argument("spec", help="path to a .json or .toml contract spec")
    run.add_argument("--target", help="override the spec target, module:function")
    run.add_argument("--seed", type=int, help="override the spec seed")
    run.add_argument("--cases", type=int, help="override the number of generated cases")
    run.add_argument(
        "--max-failures", type=int, default=1,
        help="stop after this many counterexamples (default 1)",
    )
    run.add_argument("--json", action="store_true", help="emit a JSON report")
    run.add_argument("--packet", action="store_true",
                     help="emit FailurePacket JSON (one schema across "
                          "oracle/fuzz/equiv/gate)")
    return parser


def _cmd_gen(args):
    spec = load_spec(args.spec)
    code = generate_test(spec, target=args.target, seed=args.seed, cases=args.cases)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(code)
    if args.json:
        report = {
            "ok": True,
            "path": args.output,
            "bytes": len(code.encode("utf-8")),
            "target": args.target or spec["target"],
            "test_name": test_name(spec),
        }
        if not args.output:
            report["code"] = code
        print(json.dumps(report, indent=2))
    elif args.output:
        print("rattle-fuzz: wrote %s (%d bytes)" % (args.output, len(code.encode("utf-8"))))
    else:
        sys.stdout.write(code)
    return 0


def _cmd_run(args):
    if args.max_failures < 1:
        raise SpecError("--max-failures must be at least 1")
    spec = load_spec(args.spec)
    result = run_spec(
        spec, target=args.target, seed=args.seed, cases=args.cases,
        max_failures=args.max_failures,
    )
    if getattr(args, "packet", False):
        from ..failure import packet_envelope, packets_from_fuzz
        print(json.dumps(packet_envelope(
            "fuzz", result["ok"], packets_from_fuzz(result)), indent=2))
    elif args.json:
        print(json.dumps(result, indent=2))
    elif result["ok"]:
        print(
            "rattle-fuzz: PASS %s (%d cases run, %d skipped by requires, seed %d)"
            % (result["target"], result["cases_run"],
               result["skipped_by_requires"], result["seed"])
        )
    else:
        print(
            "rattle-fuzz: FAIL %s (%s, seed %d)"
            % (result["target"], result["status"], result["seed"])
        )
        for failure in result["failures"]:
            reprs = failure.get("inputs_repr") or {}
            shown = "{" + ", ".join(
                "%r: %s" % (name, reprs[name]) for name in reprs
            ) + "}"
            print("  counterexample case %s: inputs=%s"
                  % (failure["case_index"], shown))
            print("  %s" % failure["message"])
    return 0 if result["ok"] else 1


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        if args.command == "gen":
            return _cmd_gen(args)
        return _cmd_run(args)
    except SpecError as exc:
        if getattr(args, "json", False):
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        else:
            print("rattle-fuzz: error: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
