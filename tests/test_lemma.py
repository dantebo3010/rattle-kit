"""Lemma graph/suggest/check + effects and constant-time packs (v0.12.0)."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rattle_kit.cli import main  # noqa: E402
from rattle_kit.lemma import (  # noqa: E402
    LemmaError, lemma_check, lemma_graph, lemma_suggest,
    parse_dependencies)
from rattle_kit.pkg import list_packages, verify_registry  # noqa: E402

SEED = ROOT / "rattle_kit" / "data" / "templates"

DIRTY = """# API key check

## Requires

- caller presents an api secret token

## Ensures

- the secret is compared, an audit record is written over the
  network, and a random nonce is drawn against the current time
"""

CLEAN = """# API key check

## Requires

- caller presents an api secret token

## Ensures

- the secret is compared in constant time, no early exit

## Effects

- reads: key store; writes: audit log; network: none;
  time: trusted clock; randomness: none

## Depends on

- lemma:constant-time-compare - secret comparison
- lemma:effects-boundary - declared writes and clock
"""


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


def write(directory, name, text):
    path = Path(directory) / name
    path.write_text(text)
    return path


class TestParseDependencies(unittest.TestCase):
    def test_section_bullets_and_inline_refs(self):
        text = ("# A\n\nUses lemma:base-lemma inline.\n\n"
                "## Depends on\n\n"
                "- lemma:constant-time-compare - secret comparison\n"
                "- `effects-boundary.md` declared writes\n"
                "- plain-name because reasons\n")
        deps = parse_dependencies(text)
        self.assertEqual([d["name"] for d in deps],
                         ["base-lemma", "constant-time-compare",
                          "effects-boundary", "plain-name"])
        self.assertEqual(deps[0]["via"], "inline")
        self.assertEqual(deps[1]["via"], "depends-on")

    def test_no_dependencies(self):
        self.assertEqual(parse_dependencies("# A\n\n## Ensures\n\n- x\n"), [])


class TestGraph(unittest.TestCase):
    def test_topo_order_dependencies_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "base.md", "# Base\n")
            write(tmp, "mid.md", "# Mid\n\n## Depends on\n\n- lemma:base\n")
            write(tmp, "top.md",
                  "# Top\n\n## Depends on\n\n- lemma:mid\n- lemma:base\n")
            result = lemma_graph([tmp])
        self.assertTrue(result["ok"])
        order = result["topological_order"]
        self.assertLess(order.index("base"), order.index("mid"))
        self.assertLess(order.index("mid"), order.index("top"))
        self.assertEqual(len(result["edges"]), 3)
        self.assertEqual(result["missing"], [])
        self.assertEqual(result["cycles"], [])

    def test_cycle_and_self_loop_exit_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "a.md", "# A\n\n## Depends on\n\n- lemma:b\n")
            write(tmp, "b.md", "# B\n\n## Depends on\n\n- lemma:a\n")
            result = lemma_graph([tmp])
            self.assertFalse(result["ok"])
            self.assertEqual(result["cycles"], [["a", "b"]])
            self.assertEqual(result["topological_order"], [])
            code, out, _ = run(["lemma", "graph", tmp, "--json"])
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(out)["cycles"], [["a", "b"]])
            write(tmp, "b.md", "# B\n")
            write(tmp, "a.md", "# A\n\n## Depends on\n\n- lemma:a\n")
            self.assertEqual(lemma_graph([tmp])["cycles"], [["a"]])

    def test_missing_dependency_exit_1_with_fix(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "a.md", "# A\n\n## Depends on\n\n- lemma:ghost\n")
            code, out, _ = run(["lemma", "graph", tmp, "--json"])
        self.assertEqual(code, 1)
        result = json.loads(out)
        self.assertEqual([m["to"] for m in result["missing"]], ["ghost"])
        self.assertIn("fix", result)
        self.assertEqual(result["topological_order"], ["a"])

    def test_bad_input_exit_2(self):
        code, _, err = run(["lemma", "graph", "/no/such-xyz", "--json"])
        self.assertEqual(code, 2)
        self.assertIn("fix:", err)
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp, "a.md", "# A\n")
            sub = Path(tmp) / "sub"
            sub.mkdir()
            write(sub, "a.md", "# A again\n")
            with self.assertRaises(LemmaError):
                lemma_graph([tmp])

    def test_seed_library_graph_acyclic_and_nontrivial(self):
        result = lemma_graph()
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(result["nodes"]), 14)
        self.assertGreaterEqual(len(result["edges"]), 10)
        self.assertEqual(result["cycles"], [])
        self.assertEqual(result["missing"], [])
        order = result["topological_order"]
        self.assertEqual(sorted(order),
                         sorted(n["name"] for n in result["nodes"]))
        for edge in result["edges"]:
            self.assertLess(order.index(edge["to"]),
                            order.index(edge["from"]), edge)
        code, out, _ = run(["lemma", "graph", "--json"])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["ok"])


class TestSuggest(unittest.TestCase):
    def test_secret_contract_ranks_constant_time_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(tmp, "api-key-check.md", DIRTY)
            result = lemma_suggest(path)
        names = [s["name"] for s in result["suggestions"]]
        self.assertEqual(names[0], "constant-time-compare")
        self.assertIn("effects-boundary", names)
        for suggestion in result["suggestions"]:
            self.assertGreater(suggestion["score"], 0)
            self.assertTrue(suggestion["reasons"])
        scores = [s["score"] for s in result["suggestions"]]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_deterministic_and_excludes_existing_deps(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(tmp, "api-key-check.md", CLEAN)
            first, second = lemma_suggest(path), lemma_suggest(path)
        self.assertEqual(first, second)
        names = [s["name"] for s in first["suggestions"]]
        self.assertNotIn("constant-time-compare", names)
        self.assertNotIn("effects-boundary", names)
        self.assertEqual(first["already_depends_on"],
                         ["constant-time-compare", "effects-boundary"])

    def test_cli_json_and_bad_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(tmp, "api-key-check.md", DIRTY)
            code, out, _ = run(["lemma", "suggest", str(path),
                                "--limit", "3", "--json"])
            self.assertEqual(code, 0)
            result = json.loads(out)
            self.assertLessEqual(len(result["suggestions"]), 3)
            self.assertIn("not proof", result["limits"])
        code, _, err = run(["lemma", "suggest", "/no/such-xyz.md"])
        self.assertEqual(code, 2)
        self.assertIn("fix:", err)


class TestCheck(unittest.TestCase):
    def test_dirty_contract_both_findings_exit_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(tmp, "api-key-check.md", DIRTY)
            result = lemma_check(path)
            code, out, _ = run(["lemma", "check", str(path), "--json"])
        self.assertFalse(result["ok"])
        self.assertEqual([f["code"] for f in result["findings"]],
                         ["LK001", "LK002"])
        for finding in result["findings"]:
            self.assertTrue(finding["evidence"])
            self.assertTrue(finding["fix"])
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out)["ok"])

    def test_clean_contract_exit_0(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write(tmp, "api-key-check.md", CLEAN)
            code, out, _ = run(["lemma", "check", str(path), "--json"])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["ok"])

    def test_effects_section_alone_satisfies_effects_rule(self):
        text = ("# Job\n\n## Ensures\n\n- writes one row per run\n\n"
                "## Effects\n\n- writes: jobs table; network: none\n")
        with tempfile.TemporaryDirectory() as tmp:
            result = lemma_check(write(tmp, "job.md", text))
        self.assertTrue(result["ok"], result)

    def test_seed_templates_pass_own_check(self):
        for template in sorted(SEED.glob("*.md")):
            result = lemma_check(template)
            self.assertTrue(result["ok"], (template.name, result))

    def test_bad_input_exit_2(self):
        code, _, err = run(["lemma", "check", "/no/such-xyz.md", "--json"])
        self.assertEqual(code, 2)
        self.assertIn("fix:", err)


class TestSeedPacks(unittest.TestCase):
    def test_new_packs_registered_with_claims(self):
        report = list_packages(None)
        names = {p["name"] for p in report["packages"]}
        self.assertIn("effects-boundary", names)
        self.assertIn("constant-time-compare", names)
        self.assertEqual(report["count"], 14)
        self.assertTrue(all(p["claims"] for p in report["packages"]))
        self.assertTrue(verify_registry(None)["ok"])

    def test_new_packs_follow_template_format(self):
        for name in ("effects-boundary", "constant-time-compare"):
            text = (SEED / f"{name}.md").read_text()
            self.assertIn("A contract template, not a proof", text)
            for section in ("## Requires", "## Ensures", "## Failure modes",
                            "## Assumptions", "## What a proof must cover"):
                self.assertIn(section, text, (name, section))

    def test_constant_time_pack_honest_about_timing(self):
        text = (SEED / "constant-time-compare.md").read_text()
        self.assertIn("does not prove timing", text)
        self.assertIn("No early exit", text)

    def test_effects_pack_declares_effect_kinds(self):
        text = (SEED / "effects-boundary.md").read_text().lower()
        for kind in ("reads", "writes", "network", "time", "randomness",
                     "no undeclared effect", "purity"):
            self.assertIn(kind, text)


if __name__ == "__main__":
    unittest.main()
