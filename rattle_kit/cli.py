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


def _cmd_init(args: argparse.Namespace) -> int:
    from .scaffold import scaffold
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
    from .checker import check
    root = Path(args.directory)
    if not root.exists():
        print(f"rattle-kit: {root} does not exist\nfix: rattle-kit init {root}", file=sys.stderr)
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


def _cmd_demo(args: argparse.Namespace) -> int:
    from .demo import run_demo
    try:
        report = run_demo(keep=args.keep)
    except (OSError, FileExistsError) as exc:
        print(f"rattle-kit demo: {exc}\nfix: pass --keep with a new directory", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for st in report["steps"]:
            print(f"  {st['step']:<9} {st['seconds']:.3f}s")
        print(f"rattle-kit demo: {'OK' if report['ok'] else 'FAILED'}, "
              f"{report['contracts_checked']} contracts, lint errors "
              f"{report['lint_errors']}, scan score {report['scan_score']}, "
              f"total {report['total_seconds']:.3f}s")
        print(report["limits"])
        if report["kept"]:
            print(f"Kept demo project at {report['root']}")
    return 0 if report["ok"] else 1


def _cmd_bench(args: argparse.Namespace) -> int:
    from .bench import BenchError, format_report, load_config, run_bench

    config_path = Path(args.config)
    try:
        config = load_config(config_path)
        report = run_bench(
            config, config_path.resolve().parent, repeats_override=args.repeats
        )
    except BenchError as exc:
        print(f"rattle-kit bench: {exc}\nfix: check the config path and schema in examples/bench/", file=sys.stderr)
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
        print(f"rattle-kit doctor: {root} does not exist\nfix: pass an existing directory, or rattle-kit init {root}", file=sys.stderr)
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


def _cmd_scene_init(args) -> int:
    from .scene import scaffold_scene
    target = Path(args.directory)
    try:
        created = scaffold_scene(target, force=args.force)
    except FileExistsError as exc:
        print(f"rattle-kit scene: {exc}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps({"root": str(target), "created": [str(x) for x in created]}, indent=2))
    else:
        print(f"rattle-kit scene: scaffolded {target}")
        for x in created:
            print(f"  {x}")
        print("Next: edit scene.json, then rattle-kit scene check, then rattle-kit render.")
    return 0


def _cmd_scene_check(args) -> int:
    from .scene import SceneError, load_scene, validate_scene
    path = Path(args.scene)
    try:
        spec = load_scene(path)
    except SceneError as exc:
        print(f"rattle-kit scene: {exc}", file=sys.stderr)
        return 2
    findings = validate_scene(spec, path.resolve().parent)
    errors = [f for f in findings if f["severity"] == "error"]
    if args.json:
        print(json.dumps({"scene": str(path), "ok": not errors, "findings": findings}, indent=2))
    elif not findings:
        print(f"rattle-kit scene: OK, {path} satisfies the scene contract rules. Spec only; no image checked.")
    else:
        for f in findings:
            print(f"[{f['severity'].upper()}] {f['path']} {f['code']}: {f['message']}")
        print(f"rattle-kit scene: {len(errors)} error(s)")
    return 1 if errors else 0


def _parse_resolution(text):
    try:
        w, h = text.lower().split("x")
        return [int(w), int(h)]
    except ValueError:
        raise argparse.ArgumentTypeError(f"resolution must look like 640x360, got {text!r}")


def _cmd_render(args) -> int:
    from .scene import SceneError, apply_overrides, load_scene, run_render, validate_scene
    path = Path(args.scene)
    try:
        spec = load_scene(path)
    except SceneError as exc:
        print(f"rattle-kit render: {exc}", file=sys.stderr)
        return 2
    spec = apply_overrides(spec, samples=args.samples, resolution=args.resolution,
                           seed=args.seed, denoising=args.denoising, engine=args.engine)
    findings = [f for f in validate_scene(spec, path.resolve().parent)
                if f["severity"] == "error"]
    if findings:
        for f in findings:
            print(f"[ERROR] {f['path']} {f['code']}: {f['message']}", file=sys.stderr)
        print("rattle-kit render: spec fails scene check; not rendering", file=sys.stderr)
        return 1
    scene_dir = path.resolve().parent
    output = Path(args.output) if args.output else scene_dir / spec.get("render", {}).get("output", "frame.png")
    if not output.is_absolute():
        output = (Path.cwd() / output).resolve() if args.output else output.resolve()
    script_path = Path(args.script_out).resolve() if args.script_out else scene_dir / "blender_scene.py"
    report = run_render(spec, scene_dir, output, script_path)
    if args.json:
        print(json.dumps(report, indent=2))
    elif report["status"] == "rendered":
        print(f"rattle-kit render: {output} {report['png_dimensions'][0]}x{report['png_dimensions'][1]} "
              f"in {report['render_seconds']}s (seed {report['seed']}, {report['engine']}, {report['samples']} samples)")
    elif report["status"] == "blender-missing":
        print(f"rattle-kit render: blender not on PATH, script written to {script_path}")
        print(f"Run it yourself: {report['run_it_yourself']}")
    else:
        print(f"rattle-kit render: failed. {report.get('error', 'see blender output')}", file=sys.stderr)
        if report.get("blender_tail"):
            print(report["blender_tail"], file=sys.stderr)
    return {"rendered": 0, "blender-missing": 3, "failed": 1}[report["status"]]


def _cmd_toolchain_check(args) -> int:
    from .toolchain import check_toolchain, format_check

    report = check_toolchain()
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(format_check(report))
    missing_core = any(
        not t["present"] for t in report["tools"] if t["name"] in ("python", "git")
    )
    return 1 if missing_core else 0


def _cmd_toolchain_install(args) -> int:
    from .toolchain import (check_toolchain, execute_install, format_plan,
                            install_plan)

    plan = install_plan(check_toolchain(), dest=args.dest)
    if args.dry_run:
        print(json.dumps(plan, indent=2) if args.json else format_plan(plan))
        return 0
    if not args.yes:
        print(json.dumps(plan, indent=2) if args.json else format_plan(plan))
        print("rattle-kit toolchain: nothing downloaded. "
              "Re-run with --yes to perform only the documented git clone.",
              file=sys.stderr)
        return 1
    result = execute_install(plan)
    if args.json:
        print(json.dumps({"plan": plan, "result": result}, indent=2))
    else:
        print(format_plan(plan))
        print(f"rattle-kit toolchain: {result['action']}"
              + (f" at {result.get('dest')}, pinned commit {result.get('pinned_commit')}"
                 if result["ok"] and result.get("pinned_commit") else ""))
        if not result["ok"]:
            print(f"rattle-kit toolchain: {result.get('error', '')}", file=sys.stderr)
            print(f"fix: {result.get('fix', '')}", file=sys.stderr)
    return 0 if result["ok"] else 1


def _parse_kind_value(text, flag):
    if "=" not in text:
        raise argparse.ArgumentTypeError(
            f"{flag} must look like kind=value, got {text!r}")
    kind, value = text.split("=", 1)
    return kind.strip(), value


def _cmd_certify_issue(args) -> int:
    from .certify import CertifyError, issue_certificate

    evidence = []
    for kind, display in args.evidence or []:
        evidence.append((kind, Path(display), display))
    claims = [(kind, text) for kind, text in args.claim or []]
    try:
        cert = issue_certificate(
            Path(args.contract), args.contract, evidence, claims,
            timestamp=args.timestamp,
        )
    except CertifyError as exc:
        print(f"rattle-kit certify: {exc}", file=sys.stderr)
        print("fix: attach evidence as --evidence tested=<file> and only "
              "claim what the evidence backs", file=sys.stderr)
        return 2
    if args.output:
        Path(args.output).write_text(json.dumps(cert, indent=2) + "\n",
                                      encoding="utf-8")
    if args.json or not args.output:
        print(json.dumps(cert, indent=2))
    else:
        print(f"rattle-kit certify: wrote {args.output} "
              f"({len(cert['claims'])} claim(s), digest {cert['digest'][:12]}...)")
        for claim in cert["claims"]:
            print(f"  [{claim['status']}] {claim['text']}")
    return 0


def _cmd_certify_verify(args) -> int:
    from .certify import CertifyError, verify_certificate

    try:
        report = verify_certificate(
            Path(args.certificate),
            root=Path(args.root) if args.root else None,
        )
    except CertifyError as exc:
        print(f"rattle-kit certify: {exc}", file=sys.stderr)
        print("fix: pass a certificate written by rattle-kit certify issue",
              file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    elif report["ok"]:
        print(f"rattle-kit certify: OK, {args.certificate} matches its files")
        for claim in report["claims"]:
            print(f"  [{claim['status']}] {claim['text']}")
    else:
        for finding in report["findings"]:
            print(f"[ERROR] {finding['code']}: {finding['message']}")
        print("rattle-kit certify: verification failed; do not trust "
              "this certificate")
    return 0 if report["ok"] else 1


def _cmd_abi(args) -> int:
    from .abi import AbiError, generate, load_spec

    try:
        spec = load_spec(Path(args.spec))
        written = generate(spec, Path(args.out), force=args.force)
    except AbiError as exc:
        print(f"rattle-kit abi: {exc}", file=sys.stderr)
        print("fix: check the spec schema in examples/abi/", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps({
            "name": spec["name"],
            "functions": [fn["name"] for fn in spec["functions"]],
            "written": [str(p) for p in written],
            "limits": "scaffold, not a compiled verified binary",
        }, indent=2))
    else:
        print(f"rattle-kit abi: scaffolded {spec['name']} in {args.out}")
        for path in written:
            print(f"  {path}")
        print("Scaffold only: guards and reference checks, nothing proved.")
    return 0


def _cmd_fmt(args) -> int:
    from .contractfmt import format_path
    path = Path(args.path)
    if not path.exists():
        print(f"rattle-kit fmt: {path} does not exist\nfix: pass a contract file or directory", file=sys.stderr)
        return 2
    report = format_path(path, check=args.check)
    if args.json:
        print(json.dumps(report, indent=2))
    elif report["changed"] == 0:
        print("rattle-kit fmt: already canonical")
    else:
        for f in report["files"]:
            if f["changed"]:
                d = f["diff"]
                print(f"{'would reformat' if args.check else 'reformatted'} {f['file']} "
                      f"(+{d['lines_added']}/-{d['lines_removed']} lines)")
        if args.check:
            print("fix: rattle-kit fmt <path> to apply")
    return 0 if report["ok"] else 1


def _classifications_for(path: Path, cache_dir, use_cache) -> list:
    from .classify import classify_contract
    if path.is_file():
        return [classify_contract(path, cache_dir, use_cache)]
    return [classify_contract(p, cache_dir, use_cache)
            for p in sorted(path.rglob("*.md"))]


def _cmd_lint(args) -> int:
    from .contractlint import lint_path
    path = Path(args.path)
    if not path.exists():
        print(f"rattle-kit lint: {path} does not exist\nfix: pass a contract file or directory", file=sys.stderr)
        return 2
    report = lint_path(path)
    if getattr(args, "classify", False):
        report["classification"] = _classifications_for(
            path, args.cache_dir, not args.no_cache)
    if args.json:
        print(json.dumps(report, indent=2))
    elif report["ok"]:
        print(f"rattle-kit lint: OK, {report['files_linted']} file(s), no diagnostics. Heuristic only; nothing proved.")
    else:
        for d in report["diagnostics"]:
            print(f"{d['file']}:{d['line']} [{d['severity'].upper()}] {d['code']} {d['rule']}: {d['message']}")
            print(f"  fix: {d['fix']}")
        print(f"rattle-kit lint: {report['errors']} error(s), {report['warnings']} warning(s)")
    if getattr(args, "classify", False) and not args.json:
        for c in report["classification"]:
            print(f"classify {c['path']}: domain={c['domain']} "
                  f"risk={c['risk_tier']} difficulty={c['proof_difficulty']} "
                  f"cache={'hit' if c['cache']['hit'] else 'miss'}")
    return 0 if report["ok"] else 1


def _cmd_classify(args) -> int:
    from .classify import (classify_contract, classify_paths,
                           classify_route_cached, format_result, git_changed)
    use_cache = not args.no_cache
    try:
        if args.classify_command == "contract":
            path = Path(args.path)
            if not path.is_file():
                print(f"rattle-kit classify: {path} is not a file\n"
                      "fix: pass a contract markdown file", file=sys.stderr)
                return 2
            result = classify_contract(path, args.cache_dir, use_cache)
        elif args.classify_command == "path":
            if not args.paths:
                print("rattle-kit classify: no paths given\n"
                      "fix: rattle-kit classify path src/auth.py",
                      file=sys.stderr)
                return 2
            result = classify_paths(args.paths, args.cache_dir, use_cache)
        elif args.classify_command == "diff":
            result = classify_paths(git_changed(args.base),
                                    args.cache_dir, use_cache)
            result["base"] = args.base
        else:  # route
            result = classify_route_cached(" ".join(args.task),
                                           args.cache_dir, use_cache)
    except (OSError, RuntimeError) as exc:
        print(f"rattle-kit classify: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(format_result(result))
    return 0


def _pkg_registry(args):
    return Path(args.registry) if getattr(args, "registry", None) else None


def _cmd_pkg_init(args) -> int:
    from .pkg import PkgError, init_registry
    try:
        report = init_registry(Path(args.directory), seed=not args.no_seed)
    except PkgError as exc:
        print(f"rattle-kit pkg: {exc}\nfix: choose a fresh directory", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"rattle-kit pkg: registry at {report['registry']} "
              f"({report['seeded']} seed template(s) registered)")
    return 0


def _cmd_pkg_add(args) -> int:
    from .pkg import PkgError, add_package
    try:
        report = add_package(Path(args.registry), Path(args.path),
                             args.name, args.version)
    except PkgError as exc:
        print(f"rattle-kit pkg: {exc}", file=sys.stderr)
        print("fix: rattle-kit pkg init <dir>, then pkg add --registry <dir> <file>", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        e = report["entry"]
        print(f"rattle-kit pkg: {'registered' if report['added'] else 'already registered'} "
              f"{e['name']} {e['version']} sha256:{e['sha256'][:12]}... "
              f"({len(e['claims'])} claim(s))")
    return 0


def _cmd_pkg_list(args) -> int:
    from .pkg import PkgError, list_packages
    try:
        report = list_packages(_pkg_registry(args), getattr(args, "query", None))
    except PkgError as exc:
        print(f"rattle-kit pkg: {exc}\nfix: rattle-kit pkg init <dir>", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for e in report["packages"]:
            print(f"{e['name']} {e['version']} sha256:{e['sha256'][:12]}... "
                  f"{len(e['claims'])} claim(s)")
        print(f"rattle-kit pkg: {report['count']} package(s) in {report['registry']}")
    return 0


def _cmd_pkg_verify(args) -> int:
    from .pkg import PkgError, verify_registry
    try:
        report = verify_registry(_pkg_registry(args))
    except PkgError as exc:
        print(f"rattle-kit pkg: {exc}\nfix: rattle-kit pkg init <dir>", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    elif report["ok"]:
        print(f"rattle-kit pkg: OK, {report['checked']} package(s) match registered hashes")
    else:
        for f in report["findings"]:
            print(f"[ERROR] {f['name']} {f['code']}: {f['message']}")
        print("fix: restore the registered file or register a new version; never edit in place")
    return 0 if report["ok"] else 1


def _cmd_lemma(args) -> int:
    from .lemma import (LemmaError, format_result, lemma_check,
                        lemma_graph, lemma_query, lemma_suggest)
    try:
        if args.lemma_command == "graph":
            result = lemma_graph(args.paths)
        elif args.lemma_command == "suggest":
            result = lemma_suggest(Path(args.contract), limit=args.limit)
        elif args.lemma_command == "query":
            result = lemma_query(" ".join(args.goal), paths=args.path,
                                 limit=args.limit)
        else:  # check
            result = lemma_check(Path(args.contract))
    except LemmaError as exc:
        print(f"rattle-kit lemma: {exc}", file=sys.stderr)
        print("fix: pass contract markdown files, or no paths for the "
              "seed library (rattle-kit lemma graph)", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(format_result(result))
    if args.lemma_command in ("suggest", "query"):
        return 0
    return 0 if result["ok"] else 1


def _cmd_lsp(args) -> int:
    from .lsp import serve, server_info
    if args.json:
        print(json.dumps(server_info(), indent=2))
        return 0
    return serve()


def _cmd_conformance(args) -> int:
    from .conformance import ConformanceError, run_conformance
    try:
        report = run_conformance(Path(args.corpus) if args.corpus else None)
    except ConformanceError as exc:
        print(f"rattle-kit conformance: {exc}", file=sys.stderr)
        print("fix: pass a corpus directory containing manifest.json, "
              "or omit it for the shipped corpus", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for case in report["cases"]:
            mark = "PASS" if case["pass"] else "FAIL"
            print(f"[{mark}] {case['id']} ({case['kind']})")
            for problem in case["problems"]:
                print(f"       {problem}")
        print(f"rattle-kit conformance: {report['passed']} passed, "
              f"{report['failed']} failed. Spec-by-tests for heuristic "
              "tool behaviour; passing proves no contract true.")
    return 0 if report["ok"] else 1


def _cmd_playground(args) -> int:
    from .playground import write_playground
    try:
        report = write_playground(Path(args.output), force=args.force)
    except FileExistsError as exc:
        print(f"rattle-kit playground: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"rattle-kit playground: could not write {args.output}: {exc}\n"
              "fix: pass a writable --output path", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"rattle-kit playground: wrote {report['path']} "
              f"({report['bytes']} bytes, zero external requests). "
              "Open it in a browser; heuristic feedback only.")
    return 0


def _cmd_keyring(args) -> int:
    import os

    from .keyring import (DEFAULT_VAULT, KeyringError, Vault,
                          crypto_backend, public_item, serve)

    def passphrase() -> str:
        value = os.environ.get(args.passphrase_env, "")
        if not value:
            raise KeyringError(
                f"passphrase environment variable "
                f"{args.passphrase_env} is unset or empty",
                fix=f"export {args.passphrase_env}=... "
                    "(never pass passphrases in argv)")
        return value

    vault_path = Path(args.vault or DEFAULT_VAULT).expanduser()
    try:
        if args.keyring_command == "init":
            vault = Vault.create(vault_path, passphrase(),
                                 force=args.force)
            report = {"vault": str(vault_path), "items": 0,
                      "backend": crypto_backend(), "ok": True}
        elif args.keyring_command == "serve":
            if args.json:
                print(json.dumps({
                    "service": "org.freedesktop.secrets",
                    "vault": str(vault_path),
                    "backend": crypto_backend(),
                    "session_algorithms": ["plain"],
                    "note": "run without --json to serve; passphrase "
                            "from environment, collection unlocked",
                }, indent=2))
                return 0
            vault = Vault.load(vault_path, passphrase())
            print(f"rattle-kit keyring: serving "
                  f"org.freedesktop.secrets from {vault_path}",
                  file=sys.stderr)
            return serve(vault, ready_file=args.ready_file)
        else:
            vault = Vault.load(vault_path, passphrase())
            if args.keyring_command == "set":
                if args.value_env:
                    secret = os.environ.get(args.value_env)
                    if secret is None:
                        raise KeyringError(
                            f"value environment variable "
                            f"{args.value_env} is unset",
                            fix="export it, or use --value-stdin")
                    secret_bytes = secret.encode()
                else:
                    secret_bytes = sys.stdin.buffer.read().rstrip(b"\n")
                attributes = {"service": args.service,
                              "account": args.account,
                              "username": args.account}
                for pair in args.attr or []:
                    if "=" not in pair:
                        raise KeyringError(
                            f"--attr expects KEY=VALUE, got {pair!r}")
                    k, v = pair.split("=", 1)
                    attributes[k] = v
                item = vault.set_item(
                    args.label or f"{args.service}/{args.account}",
                    attributes, secret_bytes)
                report = {"ok": True, "item": public_item(item)}
            elif args.keyring_command in ("list", "search"):
                attrs = {}
                if args.service:
                    attrs["service"] = args.service
                if args.account:
                    attrs["account"] = args.account
                items = [public_item(i) for i in vault.search(attrs)]
                report = {"ok": True, "items": items, "count": len(items)}
            elif args.keyring_command == "get":
                found = vault.search({"service": args.service,
                                      "account": args.account})
                if not found:
                    print(f"rattle-kit keyring: no secret for "
                          f"{args.service}/{args.account}",
                          file=sys.stderr)
                    return 1
                item = found[0]
                report = {"ok": True, "item": public_item(item)}
                if args.show:
                    report["secret"] = item["secret"].decode(
                        "utf-8", errors="surrogateescape")
            elif args.keyring_command == "delete":
                found = vault.search({"service": args.service,
                                      "account": args.account})
                if not found:
                    print(f"rattle-kit keyring: no secret for "
                          f"{args.service}/{args.account}",
                          file=sys.stderr)
                    return 1
                vault.delete(found[0]["id"])
                report = {"ok": True, "deleted": public_item(found[0])}
            else:  # pragma: no cover
                return 2
    except KeyringError as exc:
        print(f"rattle-kit keyring: {exc}", file=sys.stderr)
        if exc.fix:
            print(f"fix: {exc.fix}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    elif args.keyring_command == "get" and args.show:
        print(report["secret"])
    elif args.keyring_command in ("list", "search"):
        for item in report["items"]:
            print(f"{item['service']}/{item['account']}  "
                  f"{item['label']}  id={item['id']}")
        print(f"rattle-kit keyring: {report['count']} item(s); "
              "values never listed, use get --show")
    else:
        print(f"rattle-kit keyring: {args.keyring_command} ok "
              f"({vault_path})")
    return 0



def _cmd_oracle(args) -> int:
    from .oracle import OracleError, repair_contract, run_oracle
    try:
        if getattr(args, "repair", False):
            report = repair_contract(Path(args.contract), apply=args.apply)
        else:
            report = run_oracle(Path(args.contract), target=args.target,
                                spec=Path(args.spec) if args.spec else None)
    except OracleError as exc:
        print(f"rattle-kit oracle: {exc}\nfix: pass a contract file and --target module:fn", file=sys.stderr)
        return 2
    if getattr(args, "packet", False):
        from .failure import packet_envelope, packets_from_oracle
        print(json.dumps(packet_envelope(
            "oracle", report["ok"], packets_from_oracle(report)),
            indent=2, default=str))
    elif args.json:
        print(json.dumps(report, indent=2, default=str))
    elif getattr(args, "repair", False):
        print(report["diff"] or "rattle-kit oracle: nothing to repair")
        print(f"applied: {report['applied'] or 'none'} written={report['written']}")
    else:
        probe = report.get("probe")
        if probe and not probe["ok"]:
            ce = probe["counterexample"]
            print(f"counterexample: {ce['inputs']} -> {ce['error']}")
        for r in report["repairs"]:
            print(r["diff"])
        print(f"rattle-kit oracle: {'OK' if report['ok'] else 'findings'}; {report['limits']}")
    return 0 if report["ok"] else 1


def _cmd_hole(args) -> int:
    from .hole import HoleError, fill_holes, find_holes
    try:
        report = fill_holes(Path(args.path), apply=args.apply) \
            if getattr(args, "fill", False) else find_holes(Path(args.path))
    except HoleError as exc:
        print(f"rattle-kit hole: {exc}\nfix: pass a file or directory", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for h in report["holes"]:
            print(f"{h['file']}:{h['line']} [{h['type']}] {h['text']}")
            for c in h["candidates"]:
                print(f"  candidate: {c}")
        print(f"rattle-kit hole: {report['count']} hole(s)"
              + (f", filled {len(report.get('filled', []))}" if report.get("filled") else ""))
    return 0 if report["ok"] else 1


def _cmd_assumed(args) -> int:
    from datetime import date as _date
    from .assumed import AssumedError, scan_assumed
    try:
        today = _date.fromisoformat(args.today) if args.today else None
        report = scan_assumed(Path(args.path), today=today)
    except (AssumedError, ValueError) as exc:
        print(f"rattle-kit assumed: {exc}\nfix: pass a path; mark assumptions @assumed(review-by: YYYY-MM-DD)", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for a in report["assumptions"]:
            print(f"{a['file']}:{a['line']} [{a['status']}] review-by={a['review_by']} {a['text']}")
        print(f"rattle-kit assumed: {report['count']} assumption(s), "
              f"{report['expired_or_undated']} expired/undated")
    return 0 if report["ok"] else 1


def _cmd_target(args) -> int:
    from .target import TargetError, build_plans
    try:
        report = build_plans(Path(args.spec), targets=args.target or None)
    except TargetError as exc:
        print(f"rattle-kit target: {exc}\nfix: pass an abi spec JSON, see examples/abi/", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for plan in report["plans"]:
            print(f"{plan['target']} ({plan['triple']}) [{plan['status']}] {plan['note']}")
            for c in plan["commands"]:
                print(f"  {c}")
        print(f"rattle-kit target: {report['limits']}")
    return 0


def _cmd_equiv(args) -> int:
    from .equiv import EquivError, run_equiv
    try:
        report = run_equiv(Path(args.spec) if args.spec else None,
                           args.old, args.new,
                           seed=args.seed, rounds=args.rounds)
    except EquivError as exc:
        print(f"rattle-kit equiv: {exc}\nfix: pass --old module:fn --new module:fn, spec JSON optional", file=sys.stderr)
        return 2
    if getattr(args, "packet", False):
        from .failure import packet_envelope, packets_from_equiv
        print(json.dumps(packet_envelope(
            "equiv", report["equivalent_on_tested_inputs"],
            packets_from_equiv(report)), indent=2))
    elif args.json:
        print(json.dumps(report, indent=2))
    elif report["equivalent_on_tested_inputs"]:
        print(f"rattle-kit equiv: equivalent on {report['cases_run']} tested inputs (evidence, not proof)")
    else:
        ce = report["counterexample"]
        print(f"rattle-kit equiv: MISMATCH args={ce['args']} old={ce['old']} new={ce['new']}")
    return 0 if report["equivalent_on_tested_inputs"] else 1


def _cmd_receipt(args) -> int:
    import os

    from .receipt import (ReceiptError, build_receipt, sign_receipt,
                          vault_signing_key, verify_signed_receipt)

    def signing_key(create: bool):
        from .keyring import DEFAULT_VAULT, KeyringError, Vault
        passphrase = os.environ.get(args.passphrase_env, "")
        if not passphrase:
            raise ReceiptError(
                f"passphrase environment variable "
                f"{args.passphrase_env} is unset or empty; signing "
                "key lives in the keyring vault")
        vault_path = Path(args.vault or DEFAULT_VAULT).expanduser()
        try:
            vault = Vault.load(vault_path, passphrase)
        except KeyringError as exc:
            raise ReceiptError(str(exc)) from exc
        return vault_signing_key(vault, account=args.key_account,
                                 create=create)

    try:
        if args.verify_signed:
            doc = json.loads(Path(args.verify_signed).read_text(
                encoding="utf-8"))
            key, _key_id = signing_key(create=False)
            verdict = verify_signed_receipt(doc, key)
            if args.json:
                print(json.dumps(verdict, indent=2))
            elif verdict["ok"]:
                print(f"rattle-kit receipt: signature OK "
                      f"key={verdict['key_id']} "
                      f"sha256:{verdict['receipt_sha256'][:16]}... "
                      f"signed_at={verdict['signed_at']}")
            else:
                for problem in verdict["problems"]:
                    print(f"[ERROR] {problem}")
                print("rattle-kit receipt: signature INVALID")
            return 0 if verdict["ok"] else 1
        report = build_receipt(Path(args.directory))
        signed = None
        if args.sign:
            key, key_id = signing_key(create=True)
            signed = sign_receipt(report, key, key_id)
            if args.signed_output:
                Path(args.signed_output).write_text(
                    json.dumps(signed, indent=2) + "\n",
                    encoding="utf-8")
    except (ReceiptError, OSError, ValueError) as exc:
        print(f"rattle-kit receipt: {exc}\n"
              "fix: pass a project directory; for --sign/--verify-signed "
              "set the passphrase env var and point --vault at the "
              "keyring vault (rattle-kit keyring init)", file=sys.stderr)
        return 2
    if args.output:
        Path(args.output).write_text(report["markdown"], encoding="utf-8")
    if args.json:
        print(json.dumps(signed if signed is not None else report,
                         indent=2))
    else:
        print(report["markdown"], end="")
        if signed is not None:
            sig = signed["signature"]
            print(f"Signed: {sig['alg']} key={sig['key_id']} "
                  f"sha256:{sig['receipt_sha256'][:16]}... "
                  f"at {sig['signed_at']}"
                  + (f" -> {args.signed_output}"
                     if args.signed_output else
                     " (use --signed-output or --json to keep it)"))
    return 0 if not report["missing"] else 1


def _cmd_infer(args) -> int:
    from .infer import InferError, infer_module
    try:
        report = infer_module(Path(args.module))
    except InferError as exc:
        print(f"rattle-kit infer: {exc}\nfix: pass a Python module path", file=sys.stderr)
        return 2
    if args.output:
        Path(args.output).write_text(report["markdown"], encoding="utf-8")
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(report["markdown"], end="")
        print(f"rattle-kit infer: {report['function_count']} function(s), {report['holes']} hole(s) to fill")
    return 0



def _cmd_abi_import(argv) -> int:
    import argparse as _ap
    from .abi import AbiError, import_header
    parser = _ap.ArgumentParser(prog="rattle-kit abi import")
    parser.add_argument("header")
    parser.add_argument("--out", default=None, help="write stubs + spec.json here")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = import_header(Path(args.header))
    except AbiError as exc:
        print(f"rattle-kit abi import: {exc}", file=sys.stderr)
        return 2
    if args.out:
        out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
        (out / "spec.json").write_text(json.dumps(report["spec"], indent=2) + "\n")
        for fn, stub in zip(report["spec"]["functions"], report["stubs"]):
            (out / f"{fn['name']}.contract.md").write_text(stub)
        report["written_to"] = str(out)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for fn in report["spec"]["functions"]:
            print(f"{fn['name']} -> {fn['return']} ({len(fn['params'])} params) stub ready")
        for sk in report["skipped"]:
            print(f"skipped {sk['function']}: {sk['reason']}")
        print(f"rattle-kit abi import: {report['limits']}")
    return 0 if report["ok"] else 1


def _cmd_swarm(args) -> int:
    from .swarm import Ledger, SwarmError
    ledger = Ledger(args.ledger)
    verb = args.swarm_command
    try:
        if verb == "init":
            result = ledger.init(force=args.force)
        elif verb == "add":
            result = ledger.add(
                args.title, contract=args.contract,
                budget_tokens=args.budget_tokens,
                budget_seconds=args.budget_seconds,
                permissions=args.permission, acceptance=args.accept,
                evidence_required=args.evidence_required, risk=args.risk)
        elif verb == "claim":
            result = ledger.claim(args.task, agent=args.agent,
                                  model=args.model)
        elif verb == "complete":
            result = ledger.complete(
                args.task, evidence=args.evidence,
                spend_tokens=args.spend_tokens,
                spend_seconds=args.spend_seconds, note=args.note)
        elif verb == "fail":
            result = ledger.fail(
                args.task, reason=args.reason,
                counterexample=args.counterexample,
                spend_tokens=args.spend_tokens,
                spend_seconds=args.spend_seconds)
        elif verb == "list":
            result = ledger.list_tasks(status=args.status)
        elif verb == "events":
            result = ledger.events(since=args.since, kind=args.kind,
                                   task_id=args.task)
        elif verb == "verify":
            result = ledger.verify()
        elif verb == "route":
            result = ledger.route(task_id=args.task,
                                  description=args.description)
        elif verb == "handoff":
            result = ledger.handoff(args.task)
        elif verb == "lease":
            import os
            if args.lease_command == "issue":
                result = ledger.lease_issue(
                    args.scope, subject=args.subject, task_id=args.task,
                    ttl_seconds=args.ttl_seconds)
            elif args.lease_command == "check":
                token = (os.environ.get(args.token_env, "")
                         if args.token_env else args.token or "")
                result = ledger.lease_check(
                    token, required_scope=args.scope, task_id=args.task)
            elif args.lease_command == "revoke":
                result = ledger.lease_revoke(args.lease_id)
            else:  # list
                result = ledger.lease_list(task_id=args.task)
        else:  # pragma: no cover - argparse constrains verbs
            return 2
    except SwarmError as exc:
        if args.json:
            print(json.dumps({"ok": False, "error": str(exc),
                              "fix": exc.fix}, indent=2))
        else:
            print(f"rattle-kit swarm: {exc}", file=sys.stderr)
            if exc.fix:
                print(f"fix: {exc.fix}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, indent=2, default=str))
    elif verb == "handoff":
        print(result["brief"], end="")
    elif verb == "list":
        print(f"rattle-kit swarm: {result['summary']} in {result['ledger']}")
        for task in result["tasks"]:
            print(f"  {task['id']:<32} {task['status']:<10} "
                  f"agent={task['agent'] or '-'} model={task['model'] or '-'} "
                  f"spend={task['spend']} budget={task['budget']}")
    elif verb == "events":
        for event in result["events"]:
            print(f"  #{event['seq']} {event['ts']} {event['kind']} "
                  f"task={event['task_id'] or '-'}")
        print(f"rattle-kit swarm: {result['count']} event(s) since {result['since']}")
    elif verb == "verify":
        print(f"rattle-kit swarm verify: {result['events_checked']} events, "
              f"{'chain OK' if result['ok'] else 'TAMPERED'}")
        for problem in result["problems"]:
            print(f"  {problem}")
    elif verb == "lease":
        lease = result.get("lease") or {}
        if args.lease_command == "issue":
            print(f"rattle-kit swarm lease: {lease['id']} "
                  f"subject={lease['subject']} scope={lease['scope']} "
                  f"expires={lease['expires_at']}")
            print(f"token (shown once): {result['token']}")
        elif args.lease_command == "check":
            print(f"rattle-kit swarm lease check: "
                  f"{'OK' if result['ok'] else 'DENIED'} "
                  f"{lease.get('id', '')}")
            for problem in result["problems"]:
                print(f"  {problem}")
        elif args.lease_command == "list":
            for entry in result["leases"]:
                print(f"  {entry['id']} subject={entry['subject']} "
                      f"scope={entry['scope']} "
                      f"active={entry['active']} "
                      f"expires={entry['expires_at']}")
            print(f"rattle-kit swarm lease: {result['count']} lease(s)")
        else:
            print(f"rattle-kit swarm lease: {lease['id']} revoked")
    elif verb == "route":
        print(f"rattle-kit swarm route: tier={result['tier']} "
              f"budget={result['budget_estimate']}")
        for reason in result["reasons"]:
            print(f"  {reason}")
    elif verb == "init":
        print(f"rattle-kit swarm: ledger ready at {result['ledger']}")
    else:
        task = result["task"]
        print(f"rattle-kit swarm: {task['id']} -> {task['status']}"
              + (f" agent={task['agent']} model={task['model']}"
                 if task["agent"] else ""))
        for over in result.get("over_budget", []):
            print(f"  OVER BUDGET {over}")
    return 0 if result.get("ok", True) else 1


_DELEGATED = ("ensures", "gate", "review", "scan", "fuzz", "mcp")


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:2] == ["abi", "import"]:
        return _cmd_abi_import(argv[2:])
    if argv[:2] == ["oracle", "repair"]:
        argv = ["oracle", "--repair"] + argv[2:]
    if argv[:2] == ["hole", "fill"]:
        argv = ["hole", "--fill"] + argv[2:]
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

    p_demo = sub.add_parser("demo", help="end-to-end smoke: init, check, lint, classify, scan, receipt")
    p_demo.add_argument("--keep", default=None, metavar="DIR", help="keep demo project in DIR (must not exist or be empty)")
    p_demo.add_argument("--json", action="store_true", help="machine-readable output")
    p_demo.set_defaults(func=_cmd_demo)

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


    p_scene = sub.add_parser("scene", help="contract-first Blender scene specs")
    scene_sub = p_scene.add_subparsers(dest="scene_command", required=True)
    p_si = scene_sub.add_parser("init", help="scaffold scene.json + scene-contract.md")
    p_si.add_argument("directory")
    p_si.add_argument("--force", action="store_true")
    p_si.add_argument("--json", action="store_true")
    p_si.set_defaults(func=_cmd_scene_init)
    p_sc = scene_sub.add_parser("check", help="validate a scene spec against contract rules")
    p_sc.add_argument("scene", nargs="?", default="scene.json")
    p_sc.add_argument("--json", action="store_true")
    p_sc.set_defaults(func=_cmd_scene_check)

    p_render = sub.add_parser("render", help="generate Blender script from spec, render headless if blender exists")
    p_render.add_argument("scene", nargs="?", default="scene.json")
    p_render.add_argument("--samples", type=int, default=None)
    p_render.add_argument("--resolution", type=_parse_resolution, default=None, metavar="WxH")
    p_render.add_argument("--seed", type=int, default=None)
    p_render.add_argument("--denoise", dest="denoising", action="store_true", default=None)
    p_render.add_argument("--no-denoise", dest="denoising", action="store_false")
    p_render.add_argument("--engine", choices=("cycles", "eevee"), default=None)
    p_render.add_argument("--output", default=None)
    p_render.add_argument("--script-out", default=None)
    p_render.add_argument("--json", action="store_true")
    p_render.set_defaults(func=_cmd_render)


    p_tc = sub.add_parser(
        "toolchain", help="check platform/tools, print pinned install plan"
    )
    tc_sub = p_tc.add_subparsers(dest="toolchain_command", required=True)
    p_tcc = tc_sub.add_parser("check", help="platform, arch, tools, exact fix commands")
    p_tcc.add_argument("--json", action="store_true", help="machine-readable output")
    p_tcc.set_defaults(func=_cmd_toolchain_check)
    p_tci = tc_sub.add_parser(
        "install", help="pinned install plan; downloads nothing without --yes"
    )
    p_tci.add_argument("--dry-run", action="store_true", help="print plan only")
    p_tci.add_argument("--yes", action="store_true",
                       help="perform only the documented git clone of anthropics/rattle")
    p_tci.add_argument("--dest", default="rattle", help="clone destination (default: rattle)")
    p_tci.add_argument("--json", action="store_true", help="machine-readable output")
    p_tci.set_defaults(func=_cmd_toolchain_install)

    p_cert = sub.add_parser(
        "certify",
        help="issue/verify proof certificates binding contracts to evidence",
    )
    cert_sub = p_cert.add_subparsers(dest="certify_command", required=True)
    p_ci = cert_sub.add_parser(
        "issue", help="emit a certificate for a contract plus evidence")
    p_ci.add_argument("contract", help="contract file the claims are about")
    p_ci.add_argument(
        "--evidence", action="append", metavar="KIND=PATH",
        type=lambda t: _parse_kind_value(t, "--evidence"),
        help="evidence file; KIND is proved, tested, fuzzed, or benchmarked",
    )
    p_ci.add_argument(
        "--claim", action="append", metavar="STATUS=TEXT",
        type=lambda t: _parse_kind_value(t, "--claim"),
        help="claim with honest status; needs matching evidence",
    )
    p_ci.add_argument("--output", default=None, help="write certificate here")
    p_ci.add_argument("--timestamp", default=None,
                      help="ISO timestamp override (reproducible certs)")
    p_ci.add_argument("--json", action="store_true", help="machine-readable output")
    p_ci.set_defaults(func=_cmd_certify_issue)
    p_cv = cert_sub.add_parser(
        "verify", help="recompute hashes; fail on tampering or missing evidence")
    p_cv.add_argument("certificate", help="certificate JSON to verify")
    p_cv.add_argument("--root", default=None,
                      help="resolve evidence paths against this directory")
    p_cv.add_argument("--json", action="store_true", help="machine-readable output")
    p_cv.set_defaults(func=_cmd_certify_verify)

    p_abi = sub.add_parser(
        "abi", help="generate a C-ABI drop-in scaffold from a spec JSON")
    p_abi.add_argument("spec", help="spec JSON naming functions, types, preconditions")
    p_abi.add_argument("--out", default=".", help="output directory (default: .)")
    p_abi.add_argument("--force", action="store_true", help="overwrite generated files")
    p_abi.add_argument("--json", action="store_true", help="machine-readable output")
    p_abi.set_defaults(func=_cmd_abi)


    p_fmt = sub.add_parser("fmt", help="canonical formatter for contract markdown")
    p_fmt.add_argument("path", nargs="?", default=".", help="contract file or directory (default: .)")
    p_fmt.add_argument("--check", action="store_true", help="exit 1 listing files that would change")
    p_fmt.add_argument("--json", action="store_true", help="machine-readable output")
    p_fmt.set_defaults(func=_cmd_fmt)

    p_lint = sub.add_parser("lint", help="contract linter, diagnostics with agent-applicable fixes")
    p_lint.add_argument("path", nargs="?", default=".", help="contract file or directory (default: .)")
    p_lint.add_argument("--classify", action="store_true",
                        help="add contract classification (domain/risk/tools) to output")
    p_lint.add_argument("--cache-dir", default=".rattle-cache",
                        help="classification cache directory (default: .rattle-cache)")
    p_lint.add_argument("--no-cache", action="store_true",
                        help="do not read or write the classification cache")
    p_lint.add_argument("--json", action="store_true", help="machine-readable output")
    p_lint.set_defaults(func=_cmd_lint)

    p_cls = sub.add_parser(
        "classify",
        help="deterministic classifiers: contract domain/risk, path "
             "sensitivity, cheapest sufficient task tier")
    cls_sub = p_cls.add_subparsers(dest="classify_command", required=True)
    for verb, help_text in (
        ("contract", "classify a contract: domain, risk, proof difficulty, tools"),
        ("path", "classify file paths: sensitivity, risk, required evidence"),
        ("diff", "classify changed files in a git diff"),
        ("route", "route a task to the cheapest sufficient model/tool tier"),
    ):
        p = cls_sub.add_parser(verb, help=help_text)
        if verb == "contract":
            p.add_argument("path", help="contract markdown file")
        elif verb == "path":
            p.add_argument("paths", nargs="+", help="file paths to classify")
        elif verb == "diff":
            p.add_argument("--base", required=True, help="git base ref")
        else:
            p.add_argument("task", nargs="+", help="task description")
        p.add_argument("--cache-dir", default=".rattle-cache",
                       help="cache directory (default: .rattle-cache)")
        p.add_argument("--no-cache", action="store_true",
                       help="do not read or write the cache")
        p.add_argument("--json", action="store_true",
                       help="machine-readable output")
        p.set_defaults(func=_cmd_classify)

    p_pkg = sub.add_parser("pkg", help="local package/lemma registry, content-addressed, offline")
    pkg_sub = p_pkg.add_subparsers(dest="pkg_command", required=True)
    p_pi = pkg_sub.add_parser("init", help="create a registry, seeded with the template library")
    p_pi.add_argument("directory", nargs="?", default=".")
    p_pi.add_argument("--no-seed", action="store_true", help="start empty")
    p_pi.add_argument("--json", action="store_true", help="machine-readable output")
    p_pi.set_defaults(func=_cmd_pkg_init)
    p_pa = pkg_sub.add_parser("add", help="register a contract/template by hash")
    p_pa.add_argument("path", help="contract or template file to register")
    p_pa.add_argument("--registry", default=".", help="registry directory (default: .)")
    p_pa.add_argument("--name", default=None, help="package name (default: file stem)")
    p_pa.add_argument("--version", default="0.1.0", help="X.Y.Z (default: 0.1.0)")
    p_pa.add_argument("--json", action="store_true", help="machine-readable output")
    p_pa.set_defaults(func=_cmd_pkg_add)
    for verb, help_text in (("list", "list registered packages"),
                            ("search", "search names and claims")):
        p_pl = pkg_sub.add_parser(verb, help=help_text)
        if verb == "search":
            p_pl.add_argument("query")
        p_pl.add_argument("--registry", default=None,
                          help="registry directory (default: shipped seed library)")
        p_pl.add_argument("--json", action="store_true", help="machine-readable output")
        p_pl.set_defaults(func=_cmd_pkg_list)
    p_pv = pkg_sub.add_parser("verify", help="recompute hashes, fail on tampering")
    p_pv.add_argument("--registry", default=None,
                      help="registry directory (default: shipped seed library)")
    p_pv.add_argument("--json", action="store_true", help="machine-readable output")
    p_pv.set_defaults(func=_cmd_pkg_verify)


    p_lemma = sub.add_parser(
        "lemma",
        help="lemma graph, dependency suggestions, heuristic gap checks")
    lemma_sub = p_lemma.add_subparsers(dest="lemma_command", required=True)
    p_lg = lemma_sub.add_parser(
        "graph",
        help="dependency graph: nodes, edges, order, missing, cycles "
             "(default: seed library)")
    p_lg.add_argument("paths", nargs="*",
                      help="contract files or directories (default: seed library)")
    p_lg.add_argument("--json", action="store_true",
                      help="machine-readable output")
    p_lg.set_defaults(func=_cmd_lemma)
    p_ls = lemma_sub.add_parser(
        "suggest", help="rank seed lemmas worth depending on, with reasons")
    p_ls.add_argument("contract", help="contract markdown file")
    p_ls.add_argument("--limit", type=int, default=5,
                      help="maximum suggestions (default: 5)")
    p_ls.add_argument("--json", action="store_true",
                      help="machine-readable output")
    p_ls.set_defaults(func=_cmd_lemma)
    p_lq = lemma_sub.add_parser(
        "query", help="query lemmas by goal: which lemma covers this "
                      "obligation, with dependency closure")
    p_lq.add_argument("goal", nargs="+", help="goal in plain words")
    p_lq.add_argument("--path", action="append", default=[],
                      help="contract file/dir to search instead of "
                           "the seed library (repeatable)")
    p_lq.add_argument("--limit", type=int, default=5,
                      help="maximum matches (default: 5)")
    p_lq.add_argument("--json", action="store_true",
                      help="machine-readable output")
    p_lq.set_defaults(func=_cmd_lemma)
    p_lc = lemma_sub.add_parser(
        "check",
        help="flag missing constant-time / effects declarations (heuristic)")
    p_lc.add_argument("contract", help="contract markdown file")
    p_lc.add_argument("--json", action="store_true",
                      help="machine-readable output")
    p_lc.set_defaults(func=_cmd_lemma)

    p_lsp = sub.add_parser(
        "lsp", help="language server for contract markdown (stdio)")
    p_lsp.add_argument("--json", action="store_true",
                       help="print server info and exit instead of serving")
    p_lsp.set_defaults(func=_cmd_lsp)

    p_conf = sub.add_parser(
        "conformance",
        help="run the shipped conformance corpus (spec-by-tests)")
    p_conf.add_argument("corpus", nargs="?", default=None,
                        help="corpus directory or manifest.json "
                             "(default: shipped corpus)")
    p_conf.add_argument("--json", action="store_true",
                        help="machine-readable output")
    p_conf.set_defaults(func=_cmd_conformance)

    p_play = sub.add_parser(
        "playground",
        help="write a self-contained offline contract playground page")
    p_play.add_argument("--output", default="playground.html",
                        help="HTML file to write (default: playground.html)")
    p_play.add_argument("--force", action="store_true",
                        help="overwrite an existing file")
    p_play.add_argument("--json", action="store_true",
                        help="machine-readable output")
    p_play.set_defaults(func=_cmd_playground)

    p_kr = sub.add_parser(
        "keyring",
        help="our own encrypted vault + Secret Service daemon "
             "(org.freedesktop.secrets) for headless Linux")
    kr_sub = p_kr.add_subparsers(dest="keyring_command", required=True)
    for verb, help_text in (
        ("init", "create an encrypted vault (passphrase from env)"),
        ("set", "store a secret by service+account (value env/stdin)"),
        ("get", "show metadata; value only with explicit --show"),
        ("delete", "delete a secret by service+account"),
        ("list", "list item metadata, never values"),
        ("search", "search item metadata, never values"),
        ("serve", "serve org.freedesktop.secrets on the session bus"),
    ):
        p = kr_sub.add_parser(verb, help=help_text)
        p.add_argument("--vault", default=None,
                       help="vault file (default: "
                            "~/.local/share/rattle-kit/keyring-vault.json)")
        p.add_argument("--passphrase-env",
                       default="RATTLE_KEYRING_PASSPHRASE",
                       help="env var holding the passphrase "
                            "(default: RATTLE_KEYRING_PASSPHRASE)")
        if verb == "init":
            p.add_argument("--force", action="store_true",
                           help="replace an existing vault")
        if verb in ("set", "get", "delete"):
            p.add_argument("--service", required=True)
            p.add_argument("--account", required=True)
        if verb == "set":
            p.add_argument("--label", default=None)
            p.add_argument("--attr", action="append", metavar="KEY=VALUE",
                           help="extra attribute (repeatable)")
            p.add_argument("--value-env", default=None,
                           help="env var holding the secret value")
            p.add_argument("--value-stdin", action="store_true",
                           help="read secret value from stdin (default)")
        if verb == "get":
            p.add_argument("--show", action="store_true",
                           help="print the secret value (explicit)")
        if verb in ("list", "search"):
            p.add_argument("--service", default=None)
            p.add_argument("--account", default=None)
        if verb == "serve":
            p.add_argument("--ready-file", default=None,
                           help="write this file once the bus name "
                                "is claimed")
        p.add_argument("--json", action="store_true",
                       help="machine-readable output")
        p.set_defaults(func=_cmd_keyring)


    p_oracle = sub.add_parser("oracle", help="counterexample oracle; 'oracle repair <contract> [--apply]' for mechanical repairs")
    p_oracle.add_argument("contract", nargs="?", default=None)
    p_oracle.add_argument("--target", default=None, help="module:fn to probe")
    p_oracle.add_argument("--spec", default=None, help="fuzz spec JSON")
    p_oracle.add_argument("--apply", action="store_true")
    p_oracle.add_argument("--repair", action="store_true", help=argparse.SUPPRESS)
    p_oracle.add_argument("--packet", action="store_true",
                          help="emit FailurePacket JSON (one schema "
                               "across oracle/fuzz/equiv/gate)")
    p_oracle.add_argument("--json", action="store_true")
    p_oracle.set_defaults(func=_cmd_oracle, oracle_command="check")

    p_hole = sub.add_parser("hole", help="find/classify typed holes; 'hole fill <path> [--apply]'")
    p_hole.add_argument("path", nargs="?", default=".")
    p_hole.add_argument("--apply", action="store_true")
    p_hole.add_argument("--fill", action="store_true", help=argparse.SUPPRESS)
    p_hole.add_argument("--json", action="store_true")
    p_hole.set_defaults(func=_cmd_hole, hole_command="find")

    p_asm = sub.add_parser("assumed", help="list @assumed markers, fail if expired/undated")
    p_asm.add_argument("path", nargs="?", default=".")
    p_asm.add_argument("--today", default=None, help="YYYY-MM-DD override")
    p_asm.add_argument("--json", action="store_true")
    p_asm.set_defaults(func=_cmd_assumed)

    p_tgt = sub.add_parser("target", help="multi-target build plans from an abi spec")
    p_tgt.add_argument("spec", help="abi spec JSON")
    p_tgt.add_argument("--target", action="append",
                       choices=("c11", "wasm", "arm64", "x86_64"),
                       help="repeatable; default all")
    p_tgt.add_argument("--json", action="store_true")
    p_tgt.set_defaults(func=_cmd_target)


    p_eq = sub.add_parser("equiv", help="differential-test old vs new implementation (strangler migration)")
    p_eq.add_argument("spec", nargs="?", default=None, help="optional spec JSON with cases")
    p_eq.add_argument("--old", required=True, help="module:fn")
    p_eq.add_argument("--new", required=True, help="module:fn")
    p_eq.add_argument("--seed", type=int, default=42)
    p_eq.add_argument("--rounds", type=int, default=200)
    p_eq.add_argument("--packet", action="store_true",
                      help="emit FailurePacket JSON (one schema "
                           "across oracle/fuzz/equiv/gate)")
    p_eq.add_argument("--json", action="store_true")
    p_eq.set_defaults(func=_cmd_equiv)

    p_rc = sub.add_parser("receipt", help="one-page trust receipt: contracts, lint, certs, assumed, bench")
    p_rc.add_argument("directory", nargs="?", default=".")
    p_rc.add_argument("--output", default=None, help="also write markdown here")
    p_rc.add_argument("--sign", action="store_true",
                      help="HMAC-sign the receipt with a key held in "
                           "the keyring vault (created there on "
                           "first sign, never printed)")
    p_rc.add_argument("--signed-output", default=None,
                      help="write the signed receipt JSON here")
    p_rc.add_argument("--verify-signed", default=None, metavar="FILE",
                      help="verify a signed receipt JSON against the "
                           "vault key; exit 1 if altered/forged")
    p_rc.add_argument("--vault", default=None,
                      help="keyring vault file for the signing key")
    p_rc.add_argument("--passphrase-env",
                      default="RATTLE_KEYRING_PASSPHRASE",
                      help="env var holding the vault passphrase")
    p_rc.add_argument("--key-account", default="receipt-signing",
                      help="vault account holding the signing key")
    p_rc.add_argument("--json", action="store_true")
    p_rc.set_defaults(func=_cmd_receipt)

    p_inf = sub.add_parser("infer", help="draft contract from Python hints/guards/docstrings, holes marked")
    p_inf.add_argument("module", help="Python module path")
    p_inf.add_argument("--output", default=None, help="also write markdown here")
    p_inf.add_argument("--json", action="store_true")
    p_inf.set_defaults(func=_cmd_infer)

    p_sw = sub.add_parser(
        "swarm",
        help="agent task ledger: contracts pinned by hash, budgets, "
             "evidence, hash-chained events (harness state plane)")
    sw_sub = p_sw.add_subparsers(dest="swarm_command", required=True)
    for verb, help_text in (
        ("init", "create a ledger (default .rattle-swarm)"),
        ("add", "add a task, pinning its contract by SHA-256"),
        ("claim", "claim a task as an agent/model"),
        ("complete", "complete with evidence hashes, never prose"),
        ("fail", "fail with reason + counterexample, kept as evidence"),
        ("list", "list tasks and status summary"),
        ("events", "ordered event stream for harness observability"),
        ("verify", "recompute the event hash chain, detect tampering"),
        ("route", "recommend model tier by risk/complexity + budget"),
        ("handoff", "self-contained agent brief for a task"),
    ):
        p = sw_sub.add_parser(verb, help=help_text)
        p.add_argument("--ledger", default=".rattle-swarm",
                       help="ledger directory (default: .rattle-swarm)")
        if verb == "init":
            p.add_argument("--force", action="store_true",
                           help="replace an existing ledger (history lost)")
        if verb == "add":
            p.add_argument("title")
            p.add_argument("--contract", default=None,
                           help="contract markdown, pinned by hash")
            p.add_argument("--budget-tokens", type=int, default=None)
            p.add_argument("--budget-seconds", type=int, default=None)
            p.add_argument("--permission", action="append", default=[],
                           help="granted permission (repeatable)")
            p.add_argument("--accept", action="append", default=[],
                           help="acceptance check (repeatable)")
            p.add_argument("--evidence-required", action="append", default=[],
                           help="evidence kind required (repeatable)")
            p.add_argument("--risk", default=None,
                           choices=("low", "medium", "high", "critical"))
        if verb in ("claim", "complete", "fail", "handoff"):
            p.add_argument("task", help="task id from swarm list")
        if verb == "claim":
            p.add_argument("--agent", required=True)
            p.add_argument("--model", default=None)
        if verb == "complete":
            p.add_argument("--evidence", action="append", default=[],
                           help="evidence file or SHA-256 (repeatable)")
            p.add_argument("--spend-tokens", type=int, default=None)
            p.add_argument("--spend-seconds", type=int, default=None)
            p.add_argument("--note", default=None)
        if verb == "fail":
            p.add_argument("--reason", required=True)
            p.add_argument("--counterexample", default=None)
            p.add_argument("--spend-tokens", type=int, default=None)
            p.add_argument("--spend-seconds", type=int, default=None)
        if verb == "list":
            p.add_argument("--status", default=None,
                           choices=("open", "claimed", "completed", "failed"))
        if verb == "events":
            p.add_argument("--since", type=int, default=0,
                           help="only events with seq greater than this")
            p.add_argument("--kind", default=None, help="filter by event kind")
            p.add_argument("--task", default=None, help="filter by task id")
        if verb == "route":
            p.add_argument("task", nargs="?", default=None,
                           help="task id (optional if --description given)")
            p.add_argument("--description", default=None,
                           help="route a free-text task description")
        p.add_argument("--json", action="store_true",
                       help="machine-readable output")
        p.set_defaults(func=_cmd_swarm)

    p_lease = sw_sub.add_parser(
        "lease",
        help="capability lease tokens: attenuated, expiring scope "
             "grants per worker (token shown once, hash stored)")
    lease_sub = p_lease.add_subparsers(dest="lease_command",
                                       required=True)
    for verb, help_text in (
        ("issue", "issue a lease token with scope + expiry"),
        ("check", "check a token: active, unexpired, scope granted"),
        ("revoke", "revoke a lease by id, effective immediately"),
        ("list", "list leases (metadata only, never tokens)"),
    ):
        p = lease_sub.add_parser(verb, help=help_text)
        p.add_argument("--ledger", default=".rattle-swarm",
                       help="ledger directory (default: .rattle-swarm)")
        if verb == "issue":
            p.add_argument("--scope", action="append", required=True,
                           help="capability scope, e.g. "
                                "fs:read:contracts/* (repeatable)")
            p.add_argument("--subject", required=True,
                           help="agent/worker the lease is issued to")
            p.add_argument("--task", default=None,
                           help="bind the lease to a swarm task")
            p.add_argument("--ttl-seconds", type=int, default=3600,
                           help="expiry in seconds (default: 3600, "
                                "max 7 days)")
        if verb == "check":
            p.add_argument("--token-env", default="RATTLE_LEASE_TOKEN",
                           help="env var holding the token "
                                "(default: RATTLE_LEASE_TOKEN)")
            p.add_argument("--token", default=None,
                           help="token directly (prefer --token-env; "
                                "argv is visible in process lists)")
            p.add_argument("--scope", default=None,
                           help="required capability scope to check")
            p.add_argument("--task", default=None,
                           help="require the lease to cover this task")
        if verb == "revoke":
            p.add_argument("lease_id")
        if verb == "list":
            p.add_argument("--task", default=None)
        p.add_argument("--json", action="store_true",
                       help="machine-readable output")
        p.set_defaults(func=_cmd_swarm, swarm_command="lease")

    p_ho = sub.add_parser(
        "handoff",
        help="self-contained agent brief for a swarm task "
             "(alias of swarm handoff)")
    p_ho.add_argument("task", help="task id from swarm list")
    p_ho.add_argument("--ledger", default=".rattle-swarm",
                      help="ledger directory (default: .rattle-swarm)")
    p_ho.add_argument("--json", action="store_true",
                      help="machine-readable output")
    p_ho.set_defaults(func=_cmd_swarm, swarm_command="handoff")

    # Vendored sibling tools, one toolchain: each delegates to the
    # subpackage copied from its standalone repo (same author, MIT),
    # so rattle-kit is self-contained with no extra installs.
    for name, help_text in (
        ("ensures", "runtime requires/ensures contracts for Python (rattle-ensures)"),
        ("gate", "CI gate: no sensitive change without evidence (rattle-gate)"),
        ("review", "flag contract weakening in a git diff (rattle-review)"),
        ("scan", "find weak or trivial contracts (rattle-scan)"),
        ("fuzz", "falsify contracts before proving them (rattle-fuzz)"),
        ("mcp", "MCP server: templates, checking, brief for agents (rattle-mcp)"),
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
        elif name == "fuzz":
            from .fuzz.cli import main as tool_main
        elif name == "mcp":
            from .mcp.cli import main as tool_main
        else:
            from .scan.cli import main as tool_main
        return tool_main(args.rest)

    return run


if __name__ == "__main__":
    raise SystemExit(main())
