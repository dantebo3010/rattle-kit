import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
sys.path.insert(0, ROOT)
sys.path.insert(0, FIXTURES)

from rattle_kit.fuzz.codegen import generate_test  # noqa: E402
from rattle_kit.fuzz.engine import run_spec  # noqa: E402
from rattle_kit.fuzz.spec import SpecError, load_spec, validate_spec  # noqa: E402


def spec_path(name):
    return os.path.join(ROOT, "examples", "fuzz", "specs", name)


class TestExamplesPass(unittest.TestCase):
    def test_money_contract_holds(self):
        result = run_spec(load_spec(spec_path("money.json")))
        self.assertTrue(result["ok"], result)
        self.assertGreater(result["cases_run"], 400)

    def test_money_toml_spec_holds(self):
        result = run_spec(load_spec(spec_path("money.toml")))
        self.assertTrue(result["ok"], result)

    def test_token_boundary_holds(self):
        result = run_spec(load_spec(spec_path("token.json")))
        self.assertTrue(result["ok"], result)

    def test_parser_never_crashes(self):
        result = run_spec(load_spec(spec_path("parser.json")))
        self.assertTrue(result["ok"], result)
        self.assertGreater(result["cases_run"], 900)


class TestBuggyFixturesCaught(unittest.TestCase):
    def test_buggy_transfer_counterexample(self):
        result = run_spec(
            load_spec(spec_path("money.json")), target="buggy:transfer_buggy"
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "counterexample")
        failure = result["failures"][0]
        inputs = failure["inputs"]
        # The counterexample must be a real violation: overdraft or creation.
        self.assertTrue(
            inputs["amount"] > inputs["balance"] or inputs["amount"] < 0,
            failure,
        )
        self.assertIn(failure["invariant"], ("no_overdraft", "no_creation"))

    def test_buggy_token_boundary_counterexample(self):
        result = run_spec(
            load_spec(spec_path("token.json")), target="buggy:is_expired_buggy"
        )
        self.assertFalse(result["ok"])
        failure = result["failures"][0]
        self.assertEqual(failure["inputs"]["now"], failure["inputs"]["expires_at"])

    def test_buggy_parser_counterexample(self):
        result = run_spec(
            load_spec(spec_path("parser.json")), target="buggy:parse_header_buggy"
        )
        self.assertFalse(result["ok"])
        self.assertEqual(result["failures"][0]["invariant"], "no_unexpected_exception")

    def test_counterexample_is_deterministic(self):
        spec = load_spec(spec_path("money.json"))
        first = run_spec(spec, target="buggy:transfer_buggy")
        second = run_spec(spec, target="buggy:transfer_buggy")
        self.assertEqual(first["failures"], second["failures"])


class TestGeneratedTestFile(unittest.TestCase):
    def _write_and_run(self, spec, target=None):
        code = generate_test(spec, target=target)
        compile(code, "test_generated.py", "exec")  # must be valid Python
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "test_generated.py")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(code)
            env = dict(os.environ, PYTHONPATH=ROOT + os.pathsep + FIXTURES)
            return subprocess.run(
                [sys.executable, path], capture_output=True, text=True,
                cwd=ROOT, env=env,
            )

    def test_generated_passes_for_good_code(self):
        proc = self._write_and_run(load_spec(spec_path("money.json")))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)

    def test_generated_fails_with_counterexample_for_buggy_code(self):
        proc = self._write_and_run(
            load_spec(spec_path("money.json")), target="buggy:transfer_buggy"
        )
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("counterexample", proc.stdout + proc.stderr)
        self.assertIn("inputs=", proc.stdout + proc.stderr)

    def test_generated_is_standalone(self):
        code = generate_test(load_spec(spec_path("parser.json")))
        self.assertNotIn("import rattle_fuzz", code)
        self.assertIn("def test_rattle_fuzz_parser_never_crashes", code)


class TestCli(unittest.TestCase):
    def _cli(self, *argv):
        env = dict(os.environ, PYTHONPATH=ROOT + os.pathsep + FIXTURES)
        return subprocess.run(
            [sys.executable, "-m", "rattle_kit", "fuzz"] + list(argv),
            capture_output=True, text=True, cwd=ROOT, env=env,
        )

    def test_run_pass_exit_0(self):
        proc = self._cli("run", spec_path("token.json"))
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("PASS", proc.stdout)

    def test_run_buggy_exit_1_json_counterexample(self):
        proc = self._cli(
            "run", spec_path("money.json"),
            "--target", "buggy:transfer_buggy", "--json",
        )
        self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
        report = json.loads(proc.stdout)
        self.assertFalse(report["ok"])
        self.assertIn("inputs", report["failures"][0])

    def test_gen_writes_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "test_money.py")
            proc = self._cli("gen", spec_path("money.json"), "-o", out, "--json")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertTrue(os.path.isfile(out))
            self.assertEqual(json.loads(proc.stdout)["path"], out)

    def test_bad_spec_exit_2(self):
        proc = self._cli("run", os.path.join(ROOT, "nope.json"))
        self.assertEqual(proc.returncode, 2)


class TestSpecValidation(unittest.TestCase):
    def test_vacuous_spec_fails(self):
        spec = validate_spec({
            "target": "examples.fuzz.money:transfer",
            "cases": 10,
            "args": [
                {"name": "balance", "type": "int", "min": 0, "max": 10},
                {"name": "amount", "type": "int", "min": 0, "max": 10},
            ],
            "requires": ["balance > 1000000"],
            "invariants": ["result >= 0"],
        })
        result = run_spec(spec)
        self.assertFalse(result["ok"])
        self.assertEqual(result["status"], "vacuous")

    def test_unknown_generator_rejected(self):
        with self.assertRaises(SpecError):
            validate_spec({
                "target": "m:f",
                "args": [{"name": "x", "type": "wat"}],
            })

    def test_explicit_case_keys_must_match(self):
        with self.assertRaises(SpecError):
            validate_spec({
                "target": "m:f",
                "args": [{"name": "x", "type": "int"}],
                "explicit_cases": [{"y": 1}],
            })


if __name__ == "__main__":
    unittest.main()
