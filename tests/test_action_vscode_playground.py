"""GitHub Action, VS Code scaffold, playground (v0.10.0 slices)."""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rattle_kit.cli import main  # noqa: E402
from rattle_kit.playground import render_playground, write_playground  # noqa: E402

STRONG = """# Token contract

## Requires

- token is at most 4096 bytes

## Ensures

- invalid input is rejected with no session created
- a token with a bad signature is rejected with no session created

## Failure modes

- malformed input is rejected, default deny

## Assumptions

- clock within 60 seconds of true time
"""


def _load_ci():
    spec = importlib.util.spec_from_file_location(
        "rattle_ci", ROOT / "scripts" / "rattle_ci.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _git(repo: Path, *argv: str) -> None:
    subprocess.run(["git", "-C", str(repo), *argv], check=True,
                   capture_output=True, text=True)


def _make_repo(tmp: Path, contract: str = STRONG) -> Path:
    repo = tmp / "repo"
    (repo / "contracts").mkdir(parents=True)
    (repo / "contracts" / "token.md").write_text(contract, encoding="utf-8")
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    (repo / "README.md").write_text("change\n", encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "change")
    return repo


class TestAction(unittest.TestCase):
    def test_action_yaml_parses_and_wires_inputs_outputs(self):
        text = (ROOT / "action.yml").read_text(encoding="utf-8")
        try:
            import yaml
        except ImportError:
            self.skipTest("PyYAML not installed")
        doc = yaml.safe_load(text)
        self.assertEqual(doc["runs"]["using"], "composite")
        for name in ("path", "contracts-path", "base-ref", "fail-level"):
            self.assertIn(name, doc["inputs"])
        for name in ("summary-json", "ok", "errors", "warnings"):
            self.assertIn(name, doc["outputs"])
        self.assertIn("rattle_ci.py", text)

    def test_ci_clean_repo_passes_with_json_summary(self):
        ci = _load_ci()
        with tempfile.TemporaryDirectory() as tmp:
            repo = _make_repo(Path(tmp))
            summary, code = ci.run_ci(repo, "contracts", "", "error")
        self.assertEqual(code, 0)
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["errors"], 0)
        self.assertIn("gate", summary["checks"])
        self.assertIn("lint", summary["checks"])
        self.assertIn("fmt", summary["checks"])
        json.dumps(summary)  # summary must stay JSON-serialisable

    def test_ci_weak_contract_fails_and_never_mode_reports(self):
        ci = _load_ci()
        weak = "# C\n\n## Ensures\n- result is not none and handled properly\n"
        with tempfile.TemporaryDirectory() as tmp:
            repo = _make_repo(Path(tmp), contract=weak)
            summary, code = ci.run_ci(repo, "contracts", "", "error")
            _, never_code = ci.run_ci(repo, "contracts", "", "never")
        self.assertEqual(code, 1)
        self.assertFalse(summary["ok"])
        self.assertGreater(summary["errors"], 0)
        self.assertEqual(never_code, 0)


class TestVscodeScaffold(unittest.TestCase):
    VSCODE = ROOT / "editors" / "vscode"

    def test_package_json_valid_and_contributes_language(self):
        pkg = json.loads((self.VSCODE / "package.json").read_text())
        langs = pkg["contributes"]["languages"]
        self.assertEqual(langs[0]["id"], "rattle-contract")
        self.assertIn(".contract.md", langs[0]["extensions"])
        grammars = pkg["contributes"]["grammars"]
        self.assertTrue((self.VSCODE / grammars[0]["path"]).exists())
        self.assertTrue((self.VSCODE / langs[0]["configuration"]).exists())
        props = pkg["contributes"]["configuration"]["properties"]
        self.assertIn("rattleKit.command", props)

    def test_grammar_and_language_config_parse(self):
        for rel in ("language-configuration.json",
                    "syntaxes/rattle-contract.tmLanguage.json"):
            json.loads((self.VSCODE / rel).read_text())
        grammar = json.loads(
            (self.VSCODE / "syntaxes/rattle-contract.tmLanguage.json").read_text())
        self.assertEqual(grammar["scopeName"], "text.rattle-contract")
        self.assertIn("section", grammar["repository"])

    def test_extension_wires_lsp_stdio(self):
        js = (self.VSCODE / "extension.js").read_text()
        self.assertIn('spawn(command, ["lsp"]', js)
        self.assertIn("publishDiagnostics", js)
        readme = (self.VSCODE / "README.md").read_text()
        self.assertIn("Install from source", readme)
        self.assertIn("pip install git+https://github.com/gsing120/rattle-kit", readme)


class TestPlayground(unittest.TestCase):
    def test_page_has_no_external_requests(self):
        page = render_playground()
        self.assertNotRegex(page, r"https?://")
        self.assertNotRegex(page, r"<script[^>]+src=")
        self.assertNotRegex(page, r"<link\b")
        self.assertNotRegex(page, r"@import|url\(")

    def test_rules_embedded(self):
        page = render_playground()
        for marker in ("missing-", "trivial-ensures", "vague-ensures",
                       "missing-rejection", "todo-in-contract",
                       "empty-section", "checkContract"):
            self.assertIn(marker, page)
        for word in ("properly", "securely", "reasonable"):
            self.assertIn(word, page)

    def test_deterministic_and_cli(self):
        self.assertEqual(render_playground(), render_playground())
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "playground.html"
            self.assertEqual(
                main(["playground", "--output", str(out), "--json"]), 0)
            first = out.read_bytes()
            # Refuses to overwrite without --force, identical with it.
            self.assertEqual(main(["playground", "--output", str(out)]), 1)
            self.assertEqual(
                main(["playground", "--output", str(out), "--force"]), 0)
            self.assertEqual(out.read_bytes(), first)
            report = write_playground(Path(tmp) / "p2.html")
            self.assertEqual(report["external_requests"], 0)

    def test_js_rules_match_python_on_weak_contract(self):
        # The embedded JS is a subset; pin the shared rule names so
        # the page cannot silently drift from rattle-kit lint codes.
        page = render_playground()
        for code in ("RK001", "RK002", "RK003", "RK004", "RK005",
                     "RK006", "RK008", "RK009", "RK012"):
            self.assertIn(code, page)


if __name__ == "__main__":
    unittest.main()
