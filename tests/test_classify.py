"""Rattle classifiers (v0.11.0): contract, path/diff, route, cache."""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rattle_kit.classify import (  # noqa: E402
    classify_contract, classify_contract_text, classify_path,
    classify_paths, classify_route)
from rattle_kit.cli import main  # noqa: E402
from rattle_kit.gate.gate import Config, classify as gate_classify  # noqa: E402

PARSER = """# Untrusted parser

## Requires

- input is at most 4096 bytes of untrusted bytes

## Ensures

- malformed input is rejected, no partial decode escapes

## Failure modes

- oversized input is rejected, default deny

## Assumptions

- caller bounds total input size
"""

MONEY = """# Money split

## Requires

- amounts are non-negative minor units

## Ensures

- conservation: parts sum to the total, rounding remainder assigned once
- no balance goes negative

## Failure modes

- negative amount is rejected

## Assumptions

- single currency per split
"""


def _run(argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(argv)
    return code, out.getvalue()


class TestContractClassifier(unittest.TestCase):
    def test_parser_domain_risk_tools_evidence(self):
        result = classify_contract_text(PARSER, "untrusted-parser.md")
        self.assertEqual(result["domain"], "parser")
        self.assertIn(result["risk_tier"], ("high", "critical", "medium"))
        self.assertTrue(result["evidence"])
        self.assertEqual(result["recommended_tools"][0], "fmt")
        self.assertIn("fuzz", result["recommended_tools"])
        self.assertEqual(result["recommended_tools"][-1], "certify")
        self.assertIn("not ML", result["limits"])

    def test_money_domain_and_missing_sections_raise_risk(self):
        result = classify_contract_text(MONEY, "money.md")
        self.assertEqual(result["domain"], "money")
        weak = classify_contract_text("# Money\n\n## Ensures\n- ok\n", "money.md")
        self.assertGreater(weak["risk_score"], 0)
        self.assertIn("failure modes", weak["sections_missing"])

    def test_deterministic(self):
        self.assertEqual(classify_contract_text(PARSER, "p.md"),
                         classify_contract_text(PARSER, "p.md"))

    def test_seed_templates_classify_to_expected_domains(self):
        templates = ROOT / "rattle_kit" / "data" / "templates"
        expected = {
            "untrusted-parser.md": "parser",
            "auth-token-check.md": "auth",
            "money-arithmetic.md": "money",
            "webhook-signature.md": "crypto",
        }
        for name, domain in expected.items():
            with tempfile.TemporaryDirectory() as tmp:
                result = classify_contract(templates / name, tmp)
            self.assertEqual(result["domain"], domain, name)


class TestPathClassifier(unittest.TestCase):
    def test_at_least_as_strict_as_gate(self):
        paths = ["src/auth.py", "src/payment_checkout.py", "lib/crypto.py",
                 "app/upload_handler.py", "db/schema.sql", "README.md",
                 "src/author_bio.py"]
        for path in paths:
            gate = set(gate_classify(path, Config()))
            ours = set(classify_path(path)["categories"])
            self.assertTrue(gate <= ours, path)

    def test_extra_categories_and_evidence(self):
        result = classify_paths(
            [".github/workflows/ci.yml", ".env", "package-lock.json",
             "src/parser.py"], use_cache=False)
        by_path = {f["path"]: f for f in result["files"]}
        self.assertIn("workflow", by_path[".github/workflows/ci.yml"]["categories"])
        self.assertEqual(by_path[".env"]["risk_tier"], "critical")
        self.assertIn("dependency", by_path["package-lock.json"]["categories"])
        self.assertIn("fuzz", by_path["src/parser.py"]["required_evidence"])
        self.assertEqual(result["risk_tier"], "critical")

    def test_diff_subcommand(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            def git(*argv):
                subprocess.run(["git", "-C", str(repo), *argv], check=True,
                               capture_output=True, text=True)
            git("init", "-q"); git("config", "user.email", "t@example.com")
            git("config", "user.name", "t")
            (repo / "README.md").write_text("x\n")
            git("add", "-A"); git("commit", "-qm", "base")
            (repo / "auth.py").write_text("x = 1\n")
            git("add", "-A"); git("commit", "-qm", "auth")
            import os
            cwd = os.getcwd()
            os.chdir(repo)
            try:
                code, out = _run(["classify", "diff", "--base", "HEAD~1",
                                  "--no-cache", "--json"])
            finally:
                os.chdir(cwd)
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual(report["files"][0]["path"], "auth.py")
        self.assertTrue(report["files"][0]["sensitive"])


class TestRouteClassifier(unittest.TestCase):
    def test_tiers(self):
        self.assertEqual(
            classify_route("format the contracts and run lint")["tier"],
            "local-tool")
        self.assertEqual(
            classify_route("summarize this readme and draft a docstring")["tier"],
            "small-model")
        self.assertEqual(
            classify_route("design the architecture and prove the parser")["tier"],
            "large-model")
        self.assertEqual(
            classify_route("deploy to production and delete the old table")["tier"],
            "human-review")

    def test_reasons_and_scores_present(self):
        result = classify_route("run tests and classify changed paths")
        self.assertTrue(result["reasons"])
        self.assertGreater(result["scores"]["local-tool"], 0)


class TestCacheAndIntegration(unittest.TestCase):
    def test_cache_miss_then_hit_and_content_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = Path(tmp) / "parser.md"
            contract.write_text(PARSER, encoding="utf-8")
            cache = str(Path(tmp) / "cache")
            first = classify_contract(contract, cache)
            second = classify_contract(contract, cache)
            self.assertFalse(first["cache"]["hit"])
            self.assertTrue(second["cache"]["hit"])
            contract.write_text(PARSER + "\n- extra clause\n", encoding="utf-8")
            third = classify_contract(contract, cache)
            self.assertFalse(third["cache"]["hit"])
            self.assertNotEqual(first["cache"]["key"], third["cache"]["key"])

    def test_no_cache_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = classify_paths(["src/auth.py"], tmp, use_cache=False)
            self.assertFalse(result["cache"]["hit"])
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_cli_json_and_bad_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            contract = Path(tmp) / "money.md"
            contract.write_text(MONEY, encoding="utf-8")
            code, out = _run(["classify", "contract", str(contract),
                              "--cache-dir", tmp, "--json"])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out)["domain"], "money")
            code, _ = _run(["classify", "contract", str(Path(tmp) / "no.md")])
            self.assertEqual(code, 2)
            code, out = _run(["classify", "route", "lint", "contracts",
                              "--cache-dir", tmp, "--json"])
            self.assertEqual(json.loads(out)["tier"], "local-tool")

    def test_gate_and_lint_classify_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out = _run(["gate", "src/auth.py", "tests/test_auth.py",
                              "--classify", "--cache-dir", tmp, "--json"])
            self.assertEqual(code, 0)
            report = json.loads(out)
            self.assertIn("classification", report)
            self.assertEqual(report["classification"]["risk_tier"], "critical")

            contract = Path(tmp) / "parser.md"
            contract.write_text(PARSER, encoding="utf-8")
            code, out = _run(["lint", str(contract), "--classify",
                              "--cache-dir", tmp, "--json"])
            report = json.loads(out)
            self.assertEqual(report["classification"][0]["domain"], "parser")
            self.assertIn("cache", report["classification"][0])

    def test_benchmark_100_contracts(self):
        templates = sorted((ROOT / "rattle_kit" / "data" / "templates").glob("*.md"))
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for i in range(100):
                p = Path(tmp) / f"c{i}.md"
                p.write_text(templates[i % len(templates)].read_text()
                             + f"\n<!-- {i} -->\n", encoding="utf-8")
                paths.append(p)
            cache = str(Path(tmp) / "cache")
            start = time.perf_counter()
            for p in paths:
                classify_contract(p, cache)
            cold = time.perf_counter() - start
            start = time.perf_counter()
            results = [classify_contract(p, cache) for p in paths]
            warm = time.perf_counter() - start
        self.assertTrue(all(r["cache"]["hit"] for r in results))
        # Generous ceilings: the point is regression detection, and the
        # measured numbers are reported in the README/release.
        self.assertLess(cold, 10.0)
        self.assertLess(warm, cold)


if __name__ == "__main__":
    unittest.main()
