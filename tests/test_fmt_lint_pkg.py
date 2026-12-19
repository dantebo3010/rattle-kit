import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from rattle_kit.cli import main
from rattle_kit.contractfmt import format_contract, format_path
from rattle_kit.contractlint import lint_path
from rattle_kit.pkg import (PkgError, add_package, init_registry,
                            list_packages, verify_registry)

MESSY = """# Contract: thing   \r
Intro line.   

### Ensures
* result is not None
* Output is bounded by `max_len` and invalid input is rejected.

## Assumptions
- The clock is trustworthy.

# Requires
+ Input is attacker-controlled bytes with a stated maximum length.

## Failure modes to name in the contract
* Oversized input is rejected.
"""

STRONG = """# Contract: parser

## Requires

- Input is attacker-controlled bytes, length at most `max_len`.

## Ensures

- Output length is at most `max_len`; invalid input is rejected
  with no partial state mutated.

## Failure modes

- Oversized input is rejected before allocation.

## Assumptions

- The allocator honours stated limits.
"""


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


class TestFmt(unittest.TestCase):
    def test_canonical_order_levels_markers(self):
        out = format_contract(MESSY)
        order = [out.index(f"## {t}") for t in
                 ("Requires", "Ensures", "Failure modes", "Assumptions")]
        self.assertEqual(order, sorted(order))
        self.assertNotIn("\r", out)
        self.assertNotIn("* result", out)
        self.assertIn("- result is not None", out)
        self.assertTrue(out.endswith("\n"))
        self.assertNotIn("   \n", out)

    def test_idempotent(self):
        once = format_contract(MESSY)
        self.assertEqual(format_contract(once), once)
        self.assertEqual(format_contract(STRONG), STRONG)

    def test_check_exit_and_diff(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "c.md"
            f.write_text(MESSY)
            code, out, _ = run(["fmt", str(f), "--check", "--json"])
            self.assertEqual(code, 1)
            report = json.loads(out)
            self.assertEqual(report["changed"], 1)
            self.assertGreater(report["files"][0]["diff"]["lines_added"], 0)
            self.assertEqual(run(["fmt", str(f)])[0], 0)
            self.assertEqual(run(["fmt", str(f), "--check"])[0], 0)

    def test_missing_path_exit_2(self):
        self.assertEqual(run(["fmt", "/no/such-xyz"])[0], 2)


class TestLint(unittest.TestCase):
    def test_diagnostics_have_code_and_fix(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "contracts" / "auth.md"
            f.parent.mkdir()
            f.write_text("# Auth\n\n## Ensures\n\n- result is not None\n\nTODO fix\n")
            report = lint_path(Path(tmp))
            self.assertFalse(report["ok"])
            rules = {d["rule"] for d in report["diagnostics"]}
            self.assertIn("missing-requires", rules)
            self.assertTrue({"trivial-ensures", "trivial-ensures-line"} & rules)
            self.assertIn("todo-in-contract", rules)
            for d in report["diagnostics"]:
                self.assertRegex(d["code"], r"^RK\d{3}$")
                self.assertTrue(d["fix"])
                self.assertGreaterEqual(d["line"], 1)

    def test_strong_contract_clean_and_cli(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "parser-contract.md"
            f.write_text(STRONG)
            code, out, _ = run(["lint", str(f), "--json"])
            self.assertEqual(code, 0, out)
            self.assertTrue(json.loads(out)["ok"])

    def test_missing_path_exit_2(self):
        self.assertEqual(run(["lint", "/no/such-xyz"])[0], 2)


class TestPkg(unittest.TestCase):
    def test_seed_library_shipped_and_verifies(self):
        report = list_packages(None)
        self.assertEqual(report["count"], 12)
        self.assertTrue(all(p["claims"] for p in report["packages"]))
        self.assertTrue(verify_registry(None)["ok"])
        self.assertGreaterEqual(list_packages(None, "token")["count"], 1)

    def test_init_add_verify_tamper(self):
        with tempfile.TemporaryDirectory() as tmp:
            reg = Path(tmp) / "reg"
            report = init_registry(reg)
            self.assertEqual(report["seeded"], 12)
            self.assertTrue(verify_registry(reg)["ok"])
            src = Path(tmp) / "my-contract.md"
            src.write_text(STRONG)
            added = add_package(reg, src, None, "1.2.3")
            self.assertTrue(added["added"])
            self.assertTrue(added["entry"]["claims"])
            again = add_package(reg, src, None, "1.2.3")
            self.assertFalse(again["added"])
            src.write_text(STRONG + "\nChanged.\n")
            with self.assertRaises(PkgError):
                add_package(reg, src, None, "1.2.3")
            victim = reg / added["entry"]["path"]
            victim.write_text(victim.read_text() + "tamper\n")
            report = verify_registry(reg)
            self.assertFalse(report["ok"])
            self.assertEqual(report["findings"][0]["code"], "hash-mismatch")

    def test_cli_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            reg = str(Path(tmp) / "reg")
            self.assertEqual(run(["pkg", "init", reg, "--json"])[0], 0)
            code, out, _ = run(["pkg", "search", "parser",
                                "--registry", reg, "--json"])
            self.assertEqual(code, 0)
            self.assertGreaterEqual(json.loads(out)["count"], 1)
            self.assertEqual(run(["pkg", "verify", "--registry", reg])[0], 0)
            self.assertEqual(run(["pkg", "verify", "--registry",
                                  "/no/such-xyz"])[0], 2)


if __name__ == "__main__":
    unittest.main()
