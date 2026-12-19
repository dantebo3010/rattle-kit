"""Vendored sibling tools exposed as rattle-kit subcommands."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from rattle_kit.cli import main


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class SubcommandTests(unittest.TestCase):
    def test_ensures_scan_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "money.py"
            src.write_text(
                "from rattle_kit.ensures import requires\n\n"
                "@requires(lambda a: a >= 0)\n"
                "def pay(amount):\n    return amount\n",
                encoding="utf-8",
            )
            code, out, _ = run(["ensures", "scan", str(src), "--json"])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out)["coverage"], 100.0)

    def test_gate_fails_sensitive_without_evidence(self):
        code, out, _ = run(["gate", "src/auth/login.py"])
        self.assertEqual(code, 1)
        self.assertIn("FAIL", out)

    def test_gate_passes_with_evidence(self):
        code, _, _ = run(["gate", "src/auth/login.py", "tests/test_login.py"])
        self.assertEqual(code, 0)

    def test_review_flags_weakening_diff(self):
        diff = (
            "diff --git a/contracts/pay.md b/contracts/pay.md\n"
            "--- a/contracts/pay.md\n+++ b/contracts/pay.md\n"
            "@@ -1,2 +1,1 @@\n-Ensures: total is conserved\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "change.diff"
            f.write_text(diff, encoding="utf-8")
            code, out, _ = run(["review", "--diff-file", str(f), "--json"])
            self.assertEqual(code, 1)
            self.assertTrue(json.loads(out))

    def test_scan_strong_contract_passes(self):
        contract = (
            "# Pay\n\n## Requires\n- amount is a non-negative integer of cents\n\n"
            "## Ensures\n- the returned total equals the input amount exactly\n\n"
            "## Failure modes\n- negative amounts are rejected with an error\n\n"
            "## Assumptions\n- amounts fit in a 64-bit integer\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "pay.md"
            f.write_text(contract, encoding="utf-8")
            code, out, _ = run(["scan", str(tmp), "--json"])
            self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
