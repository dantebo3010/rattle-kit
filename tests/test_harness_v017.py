"""Harness next items (v0.17.0): signed receipts, FailurePacket,
capability leases, lemma query-by-goal."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from rattle_kit.failure import (packet_envelope, packet_id,
                                packets_from_equiv, packets_from_fuzz,
                                packets_from_gate, packets_from_oracle,
                                validate_packet)
from rattle_kit.keyring import Vault, crypto_backend
from rattle_kit.lemma import lemma_query
from rattle_kit.receipt import (build_receipt, sign_receipt,
                                vault_signing_key,
                                verify_signed_receipt)
from rattle_kit.swarm import Ledger, SwarmError

ROOT = Path(__file__).resolve().parents[1]


def run_cli(*argv, cwd=None, env=None):
    full_env = dict(os.environ)
    full_env["PYTHONPATH"] = str(ROOT)
    if env:
        full_env.update(env)
    return subprocess.run(
        [sys.executable, "-m", "rattle_kit", *argv],
        capture_output=True, text=True, cwd=cwd or ROOT, env=full_env)


class TestFailurePacket(unittest.TestCase):
    def assert_packets_valid(self, packets):
        self.assertTrue(packets)
        for packet in packets:
            self.assertEqual(validate_packet(packet), [])
            self.assertEqual(packet["schema"], "rattle-failure-packet/1")
            self.assertTrue(packet["repair_hint"])
            self.assertEqual(len(packet_id(packet)), 64)

    def test_oracle_packet(self):
        report = {
            "ok": False, "contract": "c.md",
            "probe": {"ok": False, "target": "mod:fn", "cases_run": 3,
                      "counterexample": {
                          "inputs": {"b": "0"},
                          "error": "ZeroDivisionError: division by zero",
                          "minimal": True}},
            "lint": {"diagnostics": []}, "fuzz": None}
        packets = packets_from_oracle(report)
        self.assert_packets_valid(packets)
        self.assertEqual(packets[0]["tool"], "oracle")
        self.assertEqual(packets[0]["witness"]["inputs"], {"b": "0"})

    def test_fuzz_packet(self):
        result = {"ok": False, "name": "spec", "target": "mod:fn",
                  "seed": 42, "cases_run": 5,
                  "failures": [{"case_index": 2,
                                "inputs": {"x": -1},
                                "inputs_repr": {"x": "-1"},
                                "invariant": "non_negative",
                                "message": "invariant failed"}]}
        packets = packets_from_fuzz(result)
        self.assert_packets_valid(packets)
        self.assertEqual(packets[0]["clause"], "non_negative")
        self.assertEqual(packets[0]["context"]["seed"], 42)

    def test_equiv_packet_and_pass(self):
        report = {"equivalent_on_tested_inputs": False,
                  "old": "old:fn", "new": "new:fn", "seed": 42,
                  "cases_run": 9, "spec_sha256": None,
                  "counterexample": {"args": [-1],
                                     "old": {"kind": "ok", "value": 1},
                                     "new": {"kind": "ok", "value": -1}}}
        packets = packets_from_equiv(report)
        self.assert_packets_valid(packets)
        self.assertEqual(packets[0]["witness"]["args"], [-1])
        self.assertEqual(packets_from_equiv(
            {"equivalent_on_tested_inputs": True}), [])

    def test_gate_packet_and_pass(self):
        report = {"passed": False, "changed_count": 1, "evidence": [],
                  "sensitive": [{"path": "src/auth.py",
                                 "categories": ["auth"]}],
                  "message": "FAIL"}
        packets = packets_from_gate(report)
        self.assert_packets_valid(packets)
        self.assertEqual(packets[0]["kind"], "missing-evidence")
        self.assertEqual(packets_from_gate({"passed": True}), [])

    def test_envelope_shape_shared(self):
        envelope = packet_envelope("gate", True, [])
        self.assertEqual(envelope["packet_schema"],
                         "rattle-failure-packet/1")
        self.assertEqual(envelope["failure_packets"], [])

    def test_gate_cli_packet(self):
        proc = run_cli("gate", "src/auth.py", "--packet")
        self.assertEqual(proc.returncode, 1)
        doc = json.loads(proc.stdout)
        self.assertEqual(doc["failure_packets"][0]["tool"], "gate")

    def test_equiv_cli_packet(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "impls.py").write_text(
                "def old(x: int):\n    return abs(x)\n"
                "def new(x: int):\n    return x\n")
            proc = run_cli("equiv", "--old", "impls:old",
                           "--new", "impls:new", "--packet",
                           "--rounds", "5", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            doc = json.loads(proc.stdout)
            self.assertEqual(
                doc["failure_packets"][0]["witness"]["args"], [-1])

    def test_oracle_cli_packet(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "contract.md").write_text(
                "# C\n\n## Requires\n\n- b is an integer\n\n"
                "## Ensures\n\n- invalid input is rejected\n\n"
                "## Failure modes\n\n- rejected cleanly\n\n"
                "## Assumptions\n\n- none\n")
            Path(tmp, "impls.py").write_text(
                "def div(a: int, b: int):\n    return a // b\n")
            proc = run_cli("oracle", "contract.md", "--target",
                           "impls:div", "--packet", cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            doc = json.loads(proc.stdout)
            kinds = [p["kind"] for p in doc["failure_packets"]]
            self.assertIn("counterexample", kinds)

    def test_fuzz_cli_packet(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "impls.py").write_text(
                "def ident(x):\n    return x\n")
            spec = {
                "name": "nonneg", "target": "impls:ident", "seed": 1,
                "cases": 20,
                "args": [{"name": "x", "type": "int",
                          "min": -5, "max": 5}],
                "invariants": [{"name": "non_negative",
                                "expr": "result >= 0"}],
            }
            Path(tmp, "spec.json").write_text(json.dumps(spec))
            proc = run_cli("fuzz", "run", "spec.json", "--packet",
                           cwd=tmp)
            self.assertEqual(proc.returncode, 1, proc.stderr)
            doc = json.loads(proc.stdout)
            self.assertEqual(doc["failure_packets"][0]["tool"], "fuzz")
            self.assertEqual(
                doc["failure_packets"][0]["clause"], "non_negative")


@unittest.skipUnless(crypto_backend(), "no AES-GCM backend")
class TestSignedReceipt(unittest.TestCase):
    def test_sign_verify_tamper_wrong_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "contracts").mkdir()
            (root / "contracts" / "c.md").write_text(
                "# C\n\n## Requires\n\n- x\n\n## Ensures\n\n- y\n\n"
                "## Assumptions\n\n- z\n")
            report = build_receipt(root)
            vault = Vault.create(root / "vault.json", "test-passphrase")
            key, key_id = vault_signing_key(vault)
            self.assertEqual(len(key), 32)
            # second fetch returns the same vault-held key
            key2, _ = vault_signing_key(vault, create=False)
            self.assertEqual(key, key2)
            signed = sign_receipt(report, key, key_id)
            self.assertEqual(signed["signature"]["alg"], "HMAC-SHA256")
            self.assertTrue(verify_signed_receipt(signed, key)["ok"])
            tampered = json.loads(json.dumps(signed))
            tampered["receipt"]["contract_count"] = 999
            verdict = verify_signed_receipt(tampered, key)
            self.assertFalse(verdict["ok"])
            self.assertFalse(
                verify_signed_receipt(signed, b"\0" * 32)["ok"])
            # key never appears in the signed document
            self.assertNotIn(key.hex(), json.dumps(signed))

    def test_cli_sign_and_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "contracts").mkdir()
            (root / "contracts" / "c.md").write_text(
                "# C\n\n## Requires\n\n- x\n\n## Ensures\n\n- y\n\n"
                "## Assumptions\n\n- z\n")
            env = {"RATTLE_KEYRING_PASSPHRASE": "test-passphrase"}
            proc = run_cli("keyring", "init", "--vault", "vault.json",
                           cwd=tmp, env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            proc = run_cli("receipt", ".", "--sign", "--vault",
                           "vault.json", "--signed-output",
                           "signed.json", "--json", cwd=tmp, env=env)
            signed = json.loads(proc.stdout)
            self.assertEqual(signed["schema"],
                             "rattle-signed-receipt/1")
            proc = run_cli("receipt", "--verify-signed", "signed.json",
                           "--vault", "vault.json", "--json",
                           cwd=tmp, env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(json.loads(proc.stdout)["ok"])
            doc = json.loads((root / "signed.json").read_text())
            doc["receipt"]["missing"] = []
            (root / "signed.json").write_text(json.dumps(doc))
            proc = run_cli("receipt", "--verify-signed", "signed.json",
                           "--vault", "vault.json", "--json",
                           cwd=tmp, env=env)
            self.assertEqual(proc.returncode, 1)
            self.assertFalse(json.loads(proc.stdout)["ok"])


class TestCapabilityLease(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Ledger(Path(self.tmp.name) / ".rattle-swarm")
        self.ledger.init()

    def tearDown(self):
        self.tmp.cleanup()

    def test_issue_check_scope_revoke(self):
        task = self.ledger.add("Fix parser")["task"]
        issued = self.ledger.lease_issue(
            ["fs:read:contracts/*", "tool:gate"], subject="worker-1",
            task_id=task["id"], ttl_seconds=600)
        token = issued["token"]
        self.assertTrue(token.startswith("rkl_"))
        # token itself is never stored in the ledger files
        state_text = (self.ledger.tasks_path.read_text()
                      + self.ledger.events_path.read_text())
        self.assertNotIn(token, state_text)
        ok = self.ledger.lease_check(
            token, required_scope="fs:read:contracts/auth.md",
            task_id=task["id"])
        self.assertTrue(ok["ok"], ok)
        denied = self.ledger.lease_check(
            token, required_scope="fs:write:src/auth.py")
        self.assertFalse(denied["ok"])
        wrong_task = self.ledger.lease_check(token, task_id="other")
        self.assertFalse(wrong_task["ok"])
        self.assertFalse(self.ledger.lease_check("rkl_bogus")["ok"])
        self.ledger.lease_revoke(issued["lease"]["id"])
        revoked = self.ledger.lease_check(token)
        self.assertFalse(revoked["ok"])
        self.assertIn("revoked", revoked["problems"][0])
        listed = self.ledger.lease_list()
        self.assertEqual(listed["count"], 1)
        self.assertNotIn("token", json.dumps(listed))
        self.assertTrue(self.ledger.verify()["ok"])

    def test_expiry_and_validation(self):
        issued = self.ledger.lease_issue(
            ["tool:gate"], subject="w", ttl_seconds=1)
        # backdate expiry in state to simulate passage of time
        state = json.loads(self.ledger.tasks_path.read_text())
        lease = state["leases"][issued["lease"]["id"]]
        lease["expires_at_unix"] = time.time() - 1
        self.ledger.tasks_path.write_text(json.dumps(state))
        verdict = self.ledger.lease_check(issued["token"])
        self.assertFalse(verdict["ok"])
        self.assertIn("expired", verdict["problems"][0])
        with self.assertRaises(SwarmError):
            self.ledger.lease_issue([], subject="w")
        with self.assertRaises(SwarmError):
            self.ledger.lease_issue(["tool:gate"], subject="w",
                                    ttl_seconds=0)
        with self.assertRaises(SwarmError):
            self.ledger.lease_revoke("lease-nope")

    def test_cli_lease_flow(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = run_cli("swarm", "init", "--json", cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            proc = run_cli("swarm", "lease", "issue", "--scope",
                           "tool:gate", "--subject", "w1", "--json",
                           cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            issued = json.loads(proc.stdout)
            env = {"RATTLE_LEASE_TOKEN": issued["token"]}
            proc = run_cli("swarm", "lease", "check", "--scope",
                           "tool:gate", "--json", cwd=tmp, env=env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(json.loads(proc.stdout)["ok"])
            proc = run_cli("swarm", "lease", "check", "--scope",
                           "net:fetch", "--json", cwd=tmp, env=env)
            self.assertEqual(proc.returncode, 1)
            proc = run_cli("swarm", "lease", "revoke",
                           issued["lease"]["id"], "--json", cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            proc = run_cli("swarm", "lease", "check", "--json",
                           cwd=tmp, env=env)
            self.assertEqual(proc.returncode, 1)


class TestLemmaQuery(unittest.TestCase):
    def test_query_by_goal_ranks_and_closes(self):
        result = lemma_query(
            "compare webhook signature secret without timing leak")
        names = [m["name"] for m in result["matches"]]
        self.assertIn("constant-time-compare", names[:2])
        self.assertIn("webhook-signature", names[:2])
        top = result["matches"][0]
        self.assertTrue(top["reasons"])
        self.assertTrue(top["add"].startswith("- lemma:"))
        closure = result["dependency_closure"]
        self.assertLess(closure.index("effects-boundary"),
                        closure.index("constant-time-compare"))

    def test_query_other_goals(self):
        self.assertEqual(
            lemma_query("parse untrusted archive safely")
            ["matches"][0]["name"], "untrusted-parser")
        self.assertEqual(
            lemma_query("split money with rounding conservation")
            ["matches"][0]["name"], "money-arithmetic")

    def test_cli_query(self):
        proc = run_cli("lemma", "query", "agent", "sandbox",
                       "permission", "for", "tool", "calls", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertEqual(doc["kind"], "lemma-query")
        self.assertEqual(doc["matches"][0]["name"],
                         "sandbox-permission")


if __name__ == "__main__":
    unittest.main()
