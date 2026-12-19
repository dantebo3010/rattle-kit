"""Swarm ledger: harness state plane (v0.16.0)."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rattle_kit.swarm import Ledger, SwarmError  # noqa: E402

CONTRACT = """# Contract: token parser

## Preconditions
- input is bytes, length <= 4096

## Postconditions
- never raises; malformed input is rejected with an error value

## Rejection
- oversized or malformed input returns Err, never a partial token
"""


class SwarmTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.contract = self.dir / "token.contract.md"
        self.contract.write_text(CONTRACT)
        self.led = Ledger(self.dir / ".rattle-swarm")
        self.led.init()

    def tearDown(self):
        self.tmp.cleanup()

    def add_parser(self, **kw):
        return self.led.add("Implement token parser",
                            contract=str(self.contract), **kw)

    def test_add_pins_contract_hash(self):
        result = self.add_parser(budget_tokens=20000, budget_seconds=600,
                                 evidence_required=["gate-json"])
        task = result["task"]
        self.assertEqual(task["status"], "open")
        self.assertEqual(task["contract_hash"], hashlib.sha256(
            self.contract.read_bytes()).hexdigest())
        self.assertEqual(result["event"]["kind"], "task.added")

    def test_claim_complete_flow_with_evidence(self):
        self.add_parser(budget_tokens=20000,
                        evidence_required=["gate-json"])
        self.led.claim("implement-token-parser", agent="worker-1",
                       model="small-model")
        evidence = self.dir / "gate.json"
        evidence.write_text('{"verdict": "pass"}')
        result = self.led.complete("implement-token-parser",
                                   evidence=[str(evidence)],
                                   spend_tokens=9000, spend_seconds=120)
        task = result["task"]
        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["evidence"][0]["sha256"], hashlib.sha256(
            evidence.read_bytes()).hexdigest())
        self.assertEqual(task["spend"]["tokens"], 9000)
        self.assertEqual(result["over_budget"], [])

    def test_complete_without_required_evidence_refused(self):
        self.add_parser(evidence_required=["gate-json"])
        self.led.claim("implement-token-parser", agent="w", model="m")
        with self.assertRaisesRegex(SwarmError, "requires evidence"):
            self.led.complete("implement-token-parser")

    def test_contract_weakening_blocks_claim(self):
        self.add_parser()
        self.contract.write_text(CONTRACT.replace("never raises",
                                                  "may raise"))
        with self.assertRaisesRegex(SwarmError, "contract changed"):
            self.led.claim("implement-token-parser", agent="w")

    def test_fail_keeps_counterexample_and_allows_reclaim(self):
        self.add_parser()
        self.led.claim("implement-token-parser", agent="w1", model="small")
        self.led.fail("implement-token-parser",
                      reason="crashes on empty input",
                      counterexample="b'' -> IndexError",
                      spend_tokens=5000)
        result = self.led.claim("implement-token-parser", agent="w2",
                                model="frontier")
        self.assertEqual(result["task"]["attempts"], 2)
        self.assertEqual(result["task"]["failures"][0]["counterexample"],
                         "b'' -> IndexError")

    def test_completed_is_terminal(self):
        self.led.add("T", contract=str(self.contract))
        self.led.claim("t", agent="w")
        self.led.complete("t", evidence=["a" * 64])
        with self.assertRaisesRegex(SwarmError, "cannot move"):
            self.led.claim("t", agent="w2")

    def test_over_budget_flagged(self):
        self.led.add("T", contract=str(self.contract), budget_tokens=100)
        self.led.claim("t", agent="w")
        result = self.led.complete("t", evidence=["b" * 64],
                                   spend_tokens=250)
        self.assertTrue(result["over_budget"])
        self.assertIn("tokens", result["over_budget"][0])

    def test_events_since_and_verify_chain(self):
        self.led.add("T", contract=str(self.contract))
        self.led.claim("t", agent="w", model="m")
        events = self.led.events(since=1)
        self.assertEqual([e["kind"] for e in events["events"]],
                         ["task.added", "task.claimed"])
        self.assertTrue(self.led.verify()["ok"])
        lines = self.led.events_path.read_text().splitlines()
        edited = json.loads(lines[1])
        edited["payload"]["title"] = "forged"
        lines[1] = json.dumps(edited, sort_keys=True)
        self.led.events_path.write_text("\n".join(lines) + "\n")
        verdict = self.led.verify()
        self.assertFalse(verdict["ok"])
        self.assertTrue(verdict["problems"])

    def test_route_tiers_and_logging(self):
        cheap = self.led.route(
            description="format and lint the contract files")
        self.assertEqual(cheap["tier"], "local-tool")
        self.assertEqual(cheap["budget_estimate"]["tokens"], 0)
        hard = self.led.route(
            description="architect the proof strategy and security "
                        "audit for the parser")
        self.assertEqual(hard["tier"], "frontier")
        human = self.led.route(
            description="deploy to production and charge customers")
        self.assertEqual(human["tier"], "human")
        self.led.add("Draft the readme summary",
                     contract=str(self.contract))
        first = self.led.route(task_id="draft-the-readme-summary")
        self.assertEqual(first["event"]["kind"], "task.routed")

    def test_handoff_brief_is_self_contained(self):
        self.add_parser(budget_tokens=20000,
                        permissions=["fs:write src/parser.py"],
                        acceptance=["rattle-kit gate --json passes"],
                        evidence_required=["gate-json"])
        self.led.claim("implement-token-parser", agent="w1", model="small")
        self.led.fail("implement-token-parser",
                      reason="crashes on empty input",
                      counterexample="b'' -> IndexError")
        brief = self.led.handoff("implement-token-parser")["brief"]
        for needle in ("Implement token parser", "pinned sha256",
                       "fs:write src/parser.py", "gate --json passes",
                       "gate-json", "Prior failures", "IndexError",
                       "never raises", "swarm complete"):
            self.assertIn(needle, brief)

    def test_cli_end_to_end(self):
        root = Path(__file__).resolve().parents[1]
        env = dict(os.environ, PYTHONPATH=str(root))

        def run(*argv):
            return subprocess.run(
                [sys.executable, "-m", "rattle_kit", *argv],
                cwd=self.dir, capture_output=True, text=True, env=env)

        self.assertEqual(run("swarm", "init", "--json").returncode, 1)
        # init again without --force refuses; fresh ledger via --ledger
        fresh = run("swarm", "init", "--ledger", "led2", "--json")
        self.assertEqual(fresh.returncode, 0, fresh.stderr)
        added = run("swarm", "add", "Implement token parser",
                    "--contract", str(self.contract),
                    "--budget-tokens", "20000",
                    "--evidence-required", "gate-json", "--json")
        self.assertEqual(added.returncode, 0, added.stderr)
        task_id = json.loads(added.stdout)["task"]["id"]
        self.assertEqual(run("swarm", "claim", task_id, "--agent", "w1",
                             "--model", "small", "--json").returncode, 0)
        brief = run("handoff", task_id)
        self.assertEqual(brief.returncode, 0)
        self.assertIn("Handoff", brief.stdout)
        refused = run("swarm", "complete", task_id, "--json")
        self.assertEqual(refused.returncode, 1)
        self.assertFalse(json.loads(refused.stdout)["ok"])
        done = run("swarm", "complete", task_id, "--evidence", "c" * 64,
                   "--spend-tokens", "9000", "--json")
        self.assertEqual(done.returncode, 0, done.stderr)
        events = run("swarm", "events", "--since", "2", "--json")
        kinds = [e["kind"] for e in json.loads(events.stdout)["events"]]
        self.assertIn("task.completed", kinds)
        self.assertEqual(run("swarm", "verify", "--json").returncode, 0)
        route = run("swarm", "route", "--description",
                    "run tests and lint", "--json")
        self.assertEqual(json.loads(route.stdout)["tier"], "local-tool")


if __name__ == "__main__":
    unittest.main()
