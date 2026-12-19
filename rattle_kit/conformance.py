"""Conformance suite: spec-by-tests for contract tooling.

Ships a corpus of contract fixtures (strong, weak, trivial,
missing sections, messy layout, valid and tampered certificates)
with expected lint/scan/fmt/certify outcomes in ``manifest.json``.
The runner executes the tools against the corpus and reports
pass/fail per case; exit 1 on any mismatch.

Expectations are minimums: ``codes_include``/``rules_include`` name
diagnostics that must be present and score bounds are one-sided,
so a stricter implementation still conforms. An exact ``codes``
list (used for clean fixtures) must match exactly.

This is the executable spec other implementations can run against
their own lint/scan/certify equivalents. It specifies heuristic
tool behaviour only; passing says nothing about whether any
contract is true or proved.
"""

from __future__ import annotations

import json
from pathlib import Path

SCHEMA = "rattle-kit/conformance"
KINDS = ("lint", "scan", "fmt", "certify")
DEFAULT_CORPUS = Path(__file__).parent / "data" / "conformance"


class ConformanceError(Exception):
    """Bad corpus: missing manifest, bad schema, unknown case kind."""


def load_manifest(corpus: Path) -> tuple[Path, dict]:
    """Resolve a corpus directory or manifest file. Returns (root, manifest)."""
    if corpus.is_file():
        manifest_path, root = corpus, corpus.parent
    else:
        manifest_path, root = corpus / "manifest.json", corpus
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConformanceError(f"no conformance manifest at {manifest_path}")
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ConformanceError(f"cannot read manifest {manifest_path}: {exc}")
    if not isinstance(manifest, dict) or manifest.get("schema") != SCHEMA:
        raise ConformanceError(f"{manifest_path} is not a {SCHEMA} manifest")
    cases = manifest.get("cases")
    if not isinstance(cases, list) or not cases:
        raise ConformanceError("manifest has no cases")
    for case in cases:
        if not isinstance(case, dict) or not case.get("id") \
                or case.get("kind") not in KINDS or not case.get("path"):
            raise ConformanceError(
                f"bad case {case!r}; each case needs id, kind in "
                f"{'/'.join(KINDS)}, and path")
    return root, manifest


def _check_subset(label: str, expected, actual: list, problems: list) -> None:
    missing = [item for item in expected or [] if item not in actual]
    if missing:
        problems.append(f"{label} missing {missing}; got {actual}")


def _run_case(root: Path, case: dict) -> dict:
    from .certify import CertifyError, verify_certificate
    from .contractfmt import format_contract
    from .contractlint import lint_path
    from .scan.scanner import scan_path

    path = root / case["path"]
    expect = case.get("expect") or {}
    problems: list[str] = []
    actual: dict = {}
    if not path.is_file():
        return {"id": case["id"], "kind": case["kind"], "path": case["path"],
                "pass": False, "actual": {},
                "problems": [f"fixture missing: {case['path']}"]}

    kind = case["kind"]
    if kind == "lint":
        report = lint_path(path)
        codes = [d["code"] for d in report["diagnostics"]]
        actual = {"ok": report["ok"], "codes": codes}
        if "ok" in expect and report["ok"] != expect["ok"]:
            problems.append(f"ok: expected {expect['ok']}, got {report['ok']}")
        if "codes" in expect and codes != expect["codes"]:
            problems.append(f"codes: expected exactly {expect['codes']}, got {codes}")
        _check_subset("codes", expect.get("codes_include"), codes, problems)
    elif kind == "scan":
        report = scan_path(path)
        rules = [f.rule for f in report.findings]
        actual = {"score": report.score, "rules": rules}
        if "score_min" in expect and report.score < expect["score_min"]:
            problems.append(f"score {report.score} below min {expect['score_min']}")
        if "score_max" in expect and report.score > expect["score_max"]:
            problems.append(f"score {report.score} above max {expect['score_max']}")
        if "rules" in expect and rules != expect["rules"]:
            problems.append(f"rules: expected exactly {expect['rules']}, got {rules}")
        _check_subset("rules", expect.get("rules_include"), rules, problems)
    elif kind == "fmt":
        text = path.read_text(encoding="utf-8", errors="replace")
        canonical = format_contract(text) == text
        idempotent = format_contract(format_contract(text)) == format_contract(text)
        actual = {"canonical": canonical, "idempotent": idempotent}
        if "canonical" in expect and canonical != expect["canonical"]:
            problems.append(
                f"canonical: expected {expect['canonical']}, got {canonical}")
        if not idempotent:
            problems.append("formatter is not idempotent on this fixture")
    else:  # certify
        try:
            report = verify_certificate(path, root=path.parent)
        except CertifyError as exc:
            report = {"ok": False,
                      "findings": [{"code": "bad-certificate",
                                    "message": str(exc)}]}
        codes = [f["code"] for f in report["findings"]]
        actual = {"ok": report["ok"], "codes": codes}
        if "ok" in expect and report["ok"] != expect["ok"]:
            problems.append(f"ok: expected {expect['ok']}, got {report['ok']}")
        if "codes" in expect and codes != expect["codes"]:
            problems.append(f"codes: expected exactly {expect['codes']}, got {codes}")
        _check_subset("codes", expect.get("codes_include"), codes, problems)

    return {"id": case["id"], "kind": kind, "path": case["path"],
            "pass": not problems, "actual": actual, "problems": problems}


def run_conformance(corpus: Path | None = None) -> dict:
    root, manifest = load_manifest(corpus or DEFAULT_CORPUS)
    cases = [_run_case(root, case) for case in manifest["cases"]]
    passed = sum(1 for c in cases if c["pass"])
    return {
        "corpus": str(root),
        "schema": SCHEMA,
        "ok": passed == len(cases),
        "passed": passed,
        "failed": len(cases) - passed,
        "cases": cases,
        "limits": "specifies heuristic lint/scan/fmt/certify behaviour; "
                  "passing proves no contract true",
    }
