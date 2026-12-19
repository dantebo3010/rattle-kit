import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rattle_kit.cli import main  # noqa: E402
from rattle_kit.toolchain import (  # noqa: E402
    RATTLE_REPO_URL, check_toolchain, execute_install, install_plan,
)


def fake_which(present):
    return lambda name: f"/usr/bin/{name}" if name in present else None


class FakeProc:
    def __init__(self, code=0, out="tool 1.0"):
        self.returncode = code
        self.stdout = out
        self.stderr = ""


def fake_runner(argv, **kwargs):
    return FakeProc(0, " ".join(argv[:1]) + " 1.0")


class TestToolchainCheck(unittest.TestCase):
    def test_reports_platform_tools_and_fixes(self):
        report = check_toolchain(
            which=fake_which({"git"}), runner=fake_runner,
            system="Darwin", machine="arm64",
        )
        self.assertEqual(report["platform"], "Darwin")
        self.assertFalse(report["rattle_compiler_supported_here"])
        by_name = {t["name"]: t for t in report["tools"]}
        self.assertTrue(by_name["git"]["present"])
        self.assertFalse(by_name["blender"]["present"])
        self.assertEqual(by_name["blender"]["fix"], "brew install --cask blender")
        self.assertIn("research preview", report["limits"])

    def test_gh_auth_by_exit_code_only(self):
        def runner(argv, **kwargs):
            if "auth" in argv:
                return FakeProc(1, "secret-account-name")
            return FakeProc(0, "gh 1.0")

        report = check_toolchain(
            which=fake_which({"git", "gh"}), runner=runner,
            system="Linux", machine="x86_64",
        )
        gh = {t["name"]: t for t in report["tools"]}["gh"]
        self.assertFalse(gh["authenticated"])
        self.assertEqual(gh["fix"], "gh auth login")
        self.assertNotIn("secret-account-name", json.dumps(report))


class TestInstallPlan(unittest.TestCase):
    def _plan(self):
        report = check_toolchain(
            which=fake_which({"git"}), runner=fake_runner,
            system="Linux", machine="x86_64",
        )
        return install_plan(report)

    def test_plan_only_documented_sources(self):
        plan = self._plan()
        text = json.dumps(plan)
        self.assertIn(RATTLE_REPO_URL, text)
        self.assertIn("sha256sum", text)
        self.assertIn("research preview", plan["limits"])
        for step in plan["steps"]:
            self.assertTrue(step["command"] and step["verify"])

    def test_install_without_yes_downloads_nothing(self):
        self.assertEqual(main(["toolchain", "install", "--dry-run", "--json"]), 0)
        self.assertEqual(main(["toolchain", "install", "--json"]), 1)

    def test_execute_only_clones_documented_url(self):
        calls = []

        def runner(argv, **kwargs):
            calls.append(argv)
            return FakeProc(0, "abc123")

        plan = self._plan()
        plan["dest"] = os.path.join(ROOT, "no-such-dir-xyz", "rattle")
        result = execute_install(plan, runner=runner)
        self.assertTrue(result["ok"])
        self.assertEqual(calls[0][:3], ["git", "clone", RATTLE_REPO_URL])


class TestAgentEaseAudit(unittest.TestCase):
    """Every subcommand supports --json; errors exit non-zero."""

    def _help(self, *argv):
        proc = subprocess.run(
            [sys.executable, "-m", "rattle_kit", *argv, "--help"],
            capture_output=True, text=True, cwd=ROOT,
        )
        return proc.stdout + proc.stderr

    def test_every_subcommand_has_json(self):
        for argv in (
            ("init",), ("check",), ("bench",), ("doctor",),
            ("scene", "init"), ("scene", "check"), ("render",),
            ("toolchain", "check"), ("toolchain", "install"),
            ("ensures", "scan"), ("gate",), ("review",), ("scan",),
            ("fuzz", "run"), ("fuzz", "gen"),
            ("certify", "issue"), ("certify", "verify"), ("abi",),
            ("mcp",), ("fmt",), ("lint",),
            ("pkg", "init"), ("pkg", "add"), ("pkg", "list"),
            ("pkg", "search"), ("pkg", "verify"),
            ("lsp",), ("conformance",), ("playground",),
            ("keyring", "init"), ("keyring", "set"), ("keyring", "get"),
            ("keyring", "list"), ("keyring", "serve"),
        ):
            self.assertIn("--json", self._help(*argv), argv)

    def test_errors_exit_nonzero(self):
        self.assertEqual(main(["check", "/no/such/dir-xyz"]), 2)
        self.assertEqual(main(["doctor", "/no/such/dir-xyz"]), 2)
        self.assertEqual(main(["fuzz", "run", "/no/such/spec.json"]), 2)


if __name__ == "__main__":
    unittest.main()
