"""bench and doctor subcommands."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from rattle_kit.cli import main
from rattle_kit.doctor import run_checks


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


def write_bench(tmp, module_src, implementations, sizes=(100, 1000)):
    Path(tmp, "impls.py").write_text(module_src, encoding="utf-8")
    config = {
        "name": "test-bench",
        "sizes": list(sizes),
        "repeats": 3,
        "warmup": 1,
        "implementations": implementations,
    }
    path = Path(tmp, "bench.json")
    path.write_text(json.dumps(config), encoding="utf-8")
    return path


class BenchTests(unittest.TestCase):
    def test_matching_outputs_report_speedup(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = write_bench(
                tmp,
                "def a(n):\n    return sum(range(n))\n\n"
                "def b(n):\n    return n * (n - 1) // 2\n",
                [
                    {"name": "loop", "python": "impls:a"},
                    {"name": "formula", "python": "impls:b"},
                ],
            )
            code, out, _ = run(["bench", str(config), "--json"])
            self.assertEqual(code, 0)
            report = json.loads(out)
            self.assertTrue(report["correct"])
            self.assertEqual(len(report["sizes"]), 2)
            for size in report["sizes"]:
                self.assertTrue(size["correct"])
                first, second = size["results"]
                self.assertEqual(first["speedup_vs_first"], 1.0)
                self.assertGreater(second["speedup_vs_first"], 0)
                self.assertGreater(first["throughput_per_second"], 0)
                self.assertLessEqual(first["min_seconds"], first["median_seconds"] * 2)

    def test_mismatched_outputs_fail_gate_and_claim_no_speed(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = write_bench(
                tmp,
                "def a(n):\n    return n\n\ndef b(n):\n    return n + 1\n",
                [
                    {"name": "right", "python": "impls:a"},
                    {"name": "wrong", "python": "impls:b"},
                ],
                sizes=(10,),
            )
            code, out, _ = run(["bench", str(config)])
            self.assertEqual(code, 1)
            self.assertIn("CORRECTNESS GATE FAILED", out)
            self.assertIn("no speed claimed", out)

    def test_command_implementations(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = write_bench(
                tmp,
                "",
                [
                    {"name": "echo-a", "command": ["python3", "-c",
                     "import sys; print(int(sys.argv[1]) * 2)", "{size}"]},
                    {"name": "echo-b", "command": "python3 -c \"import sys; print(int(sys.argv[1]) * 2)\" {size}"},
                ],
                sizes=(21,),
            )
            code, out, _ = run(["bench", str(config), "--json", "--repeats", "2"])
            self.assertEqual(code, 0)
            report = json.loads(out)
            self.assertTrue(report["correct"])
            self.assertEqual(report["repeats"], 2)
            self.assertEqual(report["sizes"][0]["results"][0]["output"], "42")

    def test_bad_config_is_usage_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "bench.json")
            path.write_text('{"implementations": [{"name": "solo", "python": "x:y"}]}')
            code, _, err = run(["bench", str(path)])
            self.assertEqual(code, 2)
            self.assertIn("at least two", err)

    def test_worked_example_runs(self):
        example = Path(__file__).parent.parent / "examples" / "bench" / "bench.json"
        code, out, _ = run(["bench", str(example), "--json", "--repeats", "2"])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["correct"])


class DoctorTests(unittest.TestCase):
    def test_empty_dir_warns_but_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _ = run(["doctor", tmp, "--json"])
            self.assertEqual(code, 0)
            report = json.loads(out)
            self.assertTrue(report["ok"])
            by_name = {c["name"]: c for c in report["checks"]}
            self.assertEqual(by_name["python"]["status"], "pass")
            self.assertEqual(by_name["agent-brief"]["status"], "warn")
            self.assertEqual(by_name["contracts"]["status"], "warn")
            self.assertEqual(by_name["ci"]["status"], "warn")
            self.assertTrue(by_name["agent-brief"]["fix"])

    def test_scaffolded_dir_passes_project_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "AGENTS.md").write_text("# brief\n")
            (root / "contracts").mkdir()
            (root / "contracts" / "pay.md").write_text("# Pay\n")
            workflows = root / ".github" / "workflows"
            workflows.mkdir(parents=True)
            (workflows / "ci.yml").write_text("name: ci\n")
            code, out, _ = run(["doctor", tmp])
            self.assertEqual(code, 0)
            self.assertIn("[PASS] agent-brief", out)
            self.assertIn("[PASS] contracts", out)
            self.assertIn("[PASS] ci", out)

    def test_missing_git_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            checks = run_checks(Path(tmp), which=lambda name: None)
            by_name = {c["name"]: c for c in checks}
            self.assertEqual(by_name["git"]["status"], "fail")
            self.assertEqual(by_name["gh"]["status"], "warn")

    def test_missing_directory_is_usage_error(self):
        code, _, _ = run(["doctor", "/nonexistent-rattle-kit-dir"])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
