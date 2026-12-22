"""v0.19.0: demo end-to-end, honest install docs, doctor probes."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class TestDemo(unittest.TestCase):
    def test_demo_json_ok_and_timed(self):
        proc = subprocess.run(
            [sys.executable, "-m", "rattle_kit", "demo", "--json"],
            capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertTrue(report["ok"])
        self.assertEqual(report["contracts_checked"], 5)
        self.assertEqual(report["lint_errors"], 0)
        self.assertEqual([s["step"] for s in report["steps"]],
                         ["init", "check", "lint", "classify", "scan", "receipt"])
        self.assertIn("Nothing is proved", report["limits"])
        self.assertFalse(report["kept"])

    def test_demo_keep_creates_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "kept"
            proc = subprocess.run(
                [sys.executable, "-m", "rattle_kit", "demo",
                 "--keep", str(target), "--json"],
                capture_output=True, text=True, cwd=ROOT)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue((target / "contracts").is_dir())
            self.assertTrue(json.loads(proc.stdout)["kept"])


class TestHonestInstall(unittest.TestCase):
    def test_no_pypi_claim_anywhere(self):
        for path in ROOT.rglob("*"):
            if path.is_file() and ".git" not in path.parts \
                    and "tests" not in path.parts \
                    and "__pycache__" not in path.parts \
                    and path.suffix in (".md", ".py", ".js", ".toml", ".yml"):
                self.assertNotIn("pip install rattle-kit",
                                 path.read_text(errors="replace"), str(path))

    def test_readme_says_not_on_pypi(self):
        self.assertIn("Not on PyPI yet", (ROOT / "README.md").read_text())


class TestDoctorParallel(unittest.TestCase):
    def test_doctor_still_reports_git_and_gh(self):
        from rattle_kit.doctor import run_checks
        checks = {c["name"]: c for c in run_checks(ROOT)}
        self.assertIn("git", checks)
        self.assertIn("gh", checks)


if __name__ == "__main__":
    unittest.main()
