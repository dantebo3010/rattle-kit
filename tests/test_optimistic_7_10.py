import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rattle_kit.equiv import run_equiv
from rattle_kit.infer import infer_module
from rattle_kit.mcp.server import TOOLS, handle
from rattle_kit.receipt import build_receipt
from rattle_kit.slicing import edit_contract, slice_contract

CONTRACT = """# Parser contract

## Requires
- token is not expired and signature verifies
- input length is bounded

## Ensures
- result is bounded and never partial

## Failure modes
- invalid token is rejected with no state change

## Assumptions
- clock is monotonic
"""


def _call(name, args, meta=None):
    params = {"name": name, "arguments": args}
    if meta:
        params["_meta"] = meta
    return handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                   "params": params})


class TestSlicing(unittest.TestCase):
    def test_slice_returns_relevant_only(self):
        r = slice_contract(CONTRACT, "token expiry signature")
        titles = [s["title"] for s in r["sections"]]
        self.assertIn("Requires", titles)
        self.assertLess(r["returned_sections"], r["total_sections"])
        self.assertIn("token is not expired", r["markdown"])

    def test_slice_named_section(self):
        r = slice_contract(CONTRACT, "ensures")
        self.assertIn("Ensures", [s["title"] for s in r["sections"]])

    def test_edit_replace_and_relint(self):
        r = edit_contract(CONTRACT, "Ensures",
                          "- result is bounded\n- no partial effects")
        self.assertTrue(r["replaced"])
        self.assertIn("no partial effects", r["markdown"])
        self.assertIn("diagnostics", r["lint"])

    def test_edit_creates_missing_section(self):
        r = edit_contract(CONTRACT, "What a proof must cover",
                          "- bound preservation")
        self.assertTrue(r["created"])
        self.assertIn("What a proof must cover", r["markdown"])

    def test_mcp_tools_both_protocols(self):
        names = [t["name"] for t in TOOLS]
        self.assertIn("slice_contract", names)
        self.assertIn("edit_contract", names)
        legacy = _call("slice_contract",
                       {"markdown": CONTRACT, "query": "token"})
        self.assertNotIn("resultType", legacy["result"])
        modern = _call("edit_contract",
                       {"markdown": CONTRACT, "section": "Requires",
                        "new_body": "- token verified"},
                       meta={"io.modelcontextprotocol/protocolVersion":
                             "2026-07-28"})
        self.assertEqual(modern["result"]["resultType"], "complete")
        body = json.loads(modern["result"]["content"][0]["text"])
        self.assertIn("token verified", body["markdown"])


class TestEquiv(unittest.TestCase):
    def _module(self, td, name, src):
        p = Path(td) / f"{name}.py"
        p.write_text(src)
        sys.path.insert(0, td)
        return name

    def test_equivalent(self):
        with tempfile.TemporaryDirectory() as td:
            self._module(td, "eq_old", "def f(x: int):\n    return x * 2\n")
            self._module(td, "eq_new", "def f(x: int):\n    return x + x\n")
            r = run_equiv(None, "eq_old:f", "eq_new:f", rounds=50)
            self.assertTrue(r["equivalent_on_tested_inputs"])
            self.assertGreater(r["cases_run"], 50)

    def test_mismatch_minimal_counterexample(self):
        with tempfile.TemporaryDirectory() as td:
            self._module(td, "eq_old2",
                         "def f(x: int):\n    return abs(x)\n")
            self._module(td, "eq_new2",
                         "def f(x: int):\n    return x\n")
            r = run_equiv(None, "eq_old2:f", "eq_new2:f", rounds=50)
            self.assertFalse(r["equivalent_on_tested_inputs"])
            ce = r["counterexample"]
            self.assertEqual(ce["args"], [-1])
            self.assertEqual(ce["old"]["value"], 1)
            self.assertEqual(ce["new"]["value"], -1)
            json.dumps(r)  # certificate-ready


class TestReceiptInfer(unittest.TestCase):
    def test_receipt_reports_missing(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "contracts").mkdir()
            (root / "contracts" / "parser.md").write_text(CONTRACT)
            r = build_receipt(root)
            self.assertEqual(r["contract_count"], 1)
            self.assertTrue(r["contracts"][0]["sha256"])
            self.assertTrue(any("certificates" in m for m in r["missing"]))
            self.assertIn("Trust receipt", r["markdown"])

    def test_infer_draft_with_holes(self):
        with tempfile.TemporaryDirectory() as td:
            mod = Path(td) / "mod.py"
            mod.write_text(
                'def withdraw(amount: int) -> int:\n'
                '    """Withdraw funds.\n\n    Returns:\n'
                '    new balance\n    """\n'
                '    if amount <= 0:\n'
                '        raise ValueError("bad")\n'
                '    return amount\n\n'
                'def mystery(x):\n    return x\n')
            r = infer_module(mod)
            self.assertEqual(r["function_count"], 2)
            w = r["functions"][0]
            self.assertTrue(any("amount" in c for c in w["requires"]))
            self.assertTrue(any("ValueError" in c for c in w["ensures"]))
            self.assertIn("INFERRED", r["markdown"])
            self.assertIn("HOLE", r["markdown"])
            self.assertGreater(r["holes"], 0)


if __name__ == "__main__":
    unittest.main()
