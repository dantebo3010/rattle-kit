"""Top-60% optimistic plan: oracle, hole, abi import, slider, effects, target."""
import json
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rattle_kit.abi import import_header
from rattle_kit.assumed import scan_assumed
from rattle_kit.certify import issue_certificate, verify_certificate
from rattle_kit.cli import main
from rattle_kit.contractlint import lint_text
from rattle_kit.hole import fill_holes, find_holes
from rattle_kit.oracle import repair_contract, run_oracle
from rattle_kit.target import build_plans

STRONG = """# Parser

## Requires

- data is bytes with length at most 1024

## Ensures

- invalid input is rejected with no partial effects (default deny)
- result length is at most 1024

## Failure modes

- oversized input is rejected; no state changes

## Assumptions

- caller bounds allocation before calling
"""


class OracleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "mod.py").write_text(
            "def div(a: int, b: int):\n    return a // b\n"
            "def safe(a: int):\n    return abs(a)\n")
        sys.path.insert(0, str(self.dir))
        self.contract = self.dir / "c.md"
        self.contract.write_text(STRONG)

    def tearDown(self):
        sys.path.remove(str(self.dir))
        sys.modules.pop("mod", None)
        self.tmp.cleanup()

    def test_counterexample_minimal(self):
        report = run_oracle(self.contract, target="mod:div")
        self.assertFalse(report["ok"])
        ce = report["probe"]["counterexample"]
        self.assertEqual(ce["inputs"]["b"], "0")
        self.assertIn("ZeroDivisionError", ce["error"])
        self.assertTrue(any(r["kind"] == "counterexample"
                            for r in report["repairs"]))

    def test_safe_target_passes(self):
        report = run_oracle(self.contract, target="mod:safe")
        self.assertTrue(report["probe"]["ok"])

    def test_repair_applies_and_rechecks(self):
        weak = self.dir / "weak.md"
        weak.write_text("# C\n\n## Ensures\n\n- it works\n")
        dry = repair_contract(weak)
        self.assertFalse(dry["written"])
        self.assertIn("add-section:Requires", dry["applied"])
        done = repair_contract(weak, apply=True)
        self.assertTrue(done["written"])
        text = weak.read_text()
        self.assertIn("## Requires", text)
        self.assertIn("rejected", text)


class HoleTests(unittest.TestCase):
    def test_find_classify_fill(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "c.md"
            p.write_text("# C\n\n- TODO: reject invalid input here\n"
                         "- TODO: prove the invariant holds\n")
            report = find_holes(p)
            self.assertEqual(report["count"], 2)
            types = {h["type"] for h in report["holes"]}
            self.assertIn("rejection", types)
            self.assertIn("proof", types)
            filled = fill_holes(p, apply=True)
            self.assertEqual(len(filled["filled"]), 1)  # mechanical only
            self.assertIn("default deny", p.read_text())
            self.assertIn("prove the invariant", p.read_text())


class AbiImportTests(unittest.TestCase):
    def test_import_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Path(tmp) / "varint.h"
            h.write_text(
                "#pragma once\n#include <stdint.h>\n#include <stddef.h>\n"
                "int varint_decode(const uint8_t *data, size_t len, uint64_t *out);\n"
                "void varint_reset(void);\n"
                "mystery_t weird(mystery_t x);\n")
            report = import_header(h)
            names = [f["name"] for f in report["spec"]["functions"]]
            self.assertIn("varint_decode", names)
            self.assertIn("varint_reset", names)
            self.assertTrue(report["skipped"])
            self.assertIn("TODO", report["stubs"][0])
            fn = report["spec"]["functions"][0]
            self.assertEqual(fn["params"][0]["type"], "bytes")


class SliderTests(unittest.TestCase):
    def test_assumed_expiry(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "c.md"
            p.write_text("@assumed(review-by: 2020-01-01) clock monotonic\n"
                         "@assumed no date here\n"
                         "@assumed(review-by: 2999-01-01) future\n")
            report = scan_assumed(p, today=date(2026, 12, 19))
            self.assertFalse(report["ok"])
            self.assertEqual(report["expired_or_undated"], 2)
            self.assertEqual(report["levels"][0], "assumed")

    def test_certify_assumed_claim(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = Path(tmp) / "c.md"
            c.write_text(STRONG)
            cert = issue_certificate(c, "c.md", [],
                                     [("assumed", "clock is monotonic")],
                                     timestamp="2026-12-19T00:00:00+00:00")
            self.assertEqual(cert["claims"][0]["status"], "assumed")
            cert_path = Path(tmp) / "cert.json"
            cert_path.write_text(json.dumps(cert))
            report = verify_certificate(cert_path, root=Path(tmp))
            self.assertTrue(report["ok"], report["findings"])


class EffectsSecretTests(unittest.TestCase):
    def test_secret_logged_flagged(self):
        text = STRONG + "\n- the token is logged for debugging\n"
        codes = {d["code"] for d in lint_text(text, "auth.md")["diagnostics"]}
        self.assertIn("RK015", codes)

    def test_secret_never_logged_clean(self):
        text = STRONG + "\n- secret token values are never logged or returned\n"
        codes = {d["code"] for d in lint_text(text, "auth.md")["diagnostics"]}
        self.assertNotIn("RK015", codes)

    def test_effects_undeclared(self):
        text = STRONG + "\n- sends the result over the network to a server\n"
        codes = {d["code"] for d in lint_text(text, "net.md")["diagnostics"]}
        self.assertIn("RK017", codes)

    def test_effects_declared_bounded(self):
        text = STRONG + "\n- effects: network to api.example.com only\n"
        codes = {d["code"] for d in lint_text(text, "net.md")["diagnostics"]}
        self.assertNotIn("RK017", codes)
        self.assertNotIn("RK018", codes)


class TargetTests(unittest.TestCase):
    def test_plans_honest_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = Path(tmp) / "spec.json"
            spec.write_text(json.dumps({
                "name": "varint",
                "functions": [{"name": "decode", "return": "i32",
                               "params": [{"name": "len", "type": "usize"}],
                               "preconditions": ["len <= 1024"]}]}))
            report = build_plans(spec)
            self.assertEqual(len(report["plans"]), 4)
            statuses = {p["target"]: p["status"] for p in report["plans"]}
            self.assertEqual(statuses["wasm"], "planned")
            self.assertIn(statuses["c11"], ("scaffold", "planned"))


class CliTests(unittest.TestCase):
    def test_new_commands_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            c = Path(tmp) / "c.md"
            c.write_text(STRONG)
            self.assertEqual(main(["oracle", str(c), "--json"]), 0)
            self.assertEqual(main(["hole", str(c), "--json"]), 0)
            self.assertEqual(main(["assumed", str(c), "--json"]), 0)
            h = Path(tmp) / "x.h"
            h.write_text("int f(int x);\n")
            self.assertEqual(main(["abi", "import", str(h), "--json"]), 0)


if __name__ == "__main__":
    unittest.main()
