import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from rattle_kit.abi import AbiError, generate, load_spec, render_header  # noqa: E402
from rattle_kit.certify import (  # noqa: E402
    CertifyError, issue_certificate, verify_certificate,
)
from rattle_kit.cli import main  # noqa: E402
from rattle_kit.mcp.checker import check_contract  # noqa: E402
from rattle_kit.mcp.server import handle  # noqa: E402
from rattle_kit.mcp.templates import TEMPLATES  # noqa: E402

SPEC = {
    "name": "rattle_varint",
    "functions": [{
        "name": "rattle_varint_decode",
        "doc": "Decode one varint",
        "return": "i32",
        "params": [
            {"name": "buf", "type": "bytes"},
            {"name": "len", "type": "usize"},
            {"name": "cap", "type": "usize"},
        ],
        "preconditions": ["buf is not None", "len <= cap"],
        "ensures": ["reads at most len bytes"],
    }],
}


class CertifyCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "contract.md").write_text("## Requires\n- len <= cap\n")
        (self.dir / "tests.json").write_text('{"passed": 12}')
        (self.dir / "fuzz.json").write_text('{"runs": 100000, "crashes": 0}')

    def tearDown(self):
        self.tmp.cleanup()

    def _issue(self, claims=None, evidence=None):
        return issue_certificate(
            self.dir / "contract.md", "contract.md",
            evidence or [("tested", self.dir / "tests.json", "tests.json"),
                         ("fuzzed", self.dir / "fuzz.json", "fuzz.json")],
            claims or [("tested", "rejects truncated input"),
                       ("fuzzed", "no crash in 100k inputs")],
            timestamp="2026-12-19T00:00:00+00:00",
        )

    def _write(self, cert):
        path = self.dir / "certificate.json"
        path.write_text(json.dumps(cert, indent=2))
        return path


class TestCertify(CertifyCase):
    def test_issue_and_verify_round_trip(self):
        cert = self._issue()
        self.assertEqual(cert["schema"], "rattle-kit/certificate")
        self.assertEqual([c["status"] for c in cert["claims"]],
                         ["tested", "fuzzed"])
        self.assertIn("not a cryptographic identity signature",
                      cert["signature"]["note"])
        report = verify_certificate(self._write(cert))
        self.assertTrue(report["ok"], report["findings"])

    def test_tampered_evidence_fails(self):
        path = self._write(self._issue())
        (self.dir / "tests.json").write_text('{"passed": 999}')
        report = verify_certificate(path)
        self.assertFalse(report["ok"])
        self.assertIn("hash-mismatch", [f["code"] for f in report["findings"]])

    def test_tampered_certificate_fails(self):
        cert = self._issue()
        cert["claims"][0]["status"] = "proved"
        report = verify_certificate(self._write(cert))
        self.assertFalse(report["ok"])
        codes = [f["code"] for f in report["findings"]]
        self.assertIn("digest-mismatch", codes)
        self.assertIn("unbacked-claim", codes)

    def test_missing_evidence_fails(self):
        path = self._write(self._issue())
        (self.dir / "fuzz.json").unlink()
        report = verify_certificate(path)
        self.assertFalse(report["ok"])
        self.assertIn("missing-file", [f["code"] for f in report["findings"]])

    def test_proved_refused_without_proof_check(self):
        with self.assertRaises(CertifyError):
            self._issue(
                claims=[("proved", "memory safe")],
                evidence=[("proved", self.dir / "tests.json", "tests.json")],
            )

    def test_proved_accepted_with_proof_check(self):
        (self.dir / "proof.json").write_text(
            '{"proof_checked": true, "checker": "antt"}')
        cert = self._issue(
            claims=[("proved", "memory safe")],
            evidence=[("proved", self.dir / "proof.json", "proof.json")],
        )
        self.assertEqual(cert["claims"][0]["status"], "proved")
        self.assertTrue(verify_certificate(self._write(cert))["ok"])

    def test_unbacked_claim_refused_at_issue(self):
        with self.assertRaises(CertifyError):
            self._issue(claims=[("benchmarked", "faster than C")])

    def test_cli_exit_codes(self):
        cwd = os.getcwd()
        os.chdir(self.dir)
        try:
            self.assertEqual(main([
                "certify", "issue", "contract.md",
                "--evidence", "tested=tests.json",
                "--claim", "tested=rejects truncated input",
                "--output", "certificate.json", "--json",
            ]), 0)
            self.assertEqual(
                main(["certify", "verify", "certificate.json", "--json"]), 0)
            (self.dir / "contract.md").write_text("weakened\n")
            self.assertEqual(
                main(["certify", "verify", "certificate.json"]), 1)
            self.assertEqual(
                main(["certify", "verify", "nope.json"]), 2)
        finally:
            os.chdir(cwd)


class TestAbi(unittest.TestCase):
    def test_header_has_guard_and_declaration(self):
        header = render_header(SPEC)
        self.assertIn("int32_t rattle_varint_decode(const uint8_t *buf, "
                      "size_t len, size_t cap);", header)
        self.assertIn("rattle_varint_decode_preconditions_hold", header)
        self.assertIn("(buf != NULL) && (len <= cap)", header)
        self.assertIn("Requires: len <= cap", header)
        self.assertIn("Scaffold, not a compiled verified binary", header)

    def test_generate_deterministic_and_reference_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            out1, out2 = Path(tmp) / "a", Path(tmp) / "b"
            generate(SPEC, out1)
            generate(SPEC, out2)
            for name in ("rattle_varint.h", "rattle_varint_reference.py",
                         "README.md"):
                self.assertEqual((out1 / name).read_bytes(),
                                 (out2 / name).read_bytes(), name)
            self.assertIn("scaffold, not a compiled verified binary",
                          (out1 / "README.md").read_text().lower())
            spec_mod = importlib.util.spec_from_file_location(
                "ref", out1 / "rattle_varint_reference.py")
            module = importlib.util.module_from_spec(spec_mod)
            spec_mod.loader.exec_module(module)
            with self.assertRaises(ValueError):
                module.rattle_varint_decode(b"x", 5, 4)
            with self.assertRaises(ValueError):
                module.rattle_varint_decode(None, 0, 0)
            with self.assertRaises(NotImplementedError):
                module.rattle_varint_decode(b"x", 1, 4)
            with self.assertRaises(AbiError):
                generate(SPEC, out1)  # exists, no --force

    def test_bad_specs_refused(self):
        for bad in (
            {"name": "x", "functions": []},
            {"name": "9x", "functions": SPEC["functions"]},
            {"name": "x", "functions": [dict(SPEC["functions"][0],
                                             **{"return": "banana"})]},
            {"name": "x", "functions": [dict(
                SPEC["functions"][0],
                preconditions=["evil() > 0"])]},
            {"name": "x", "functions": [dict(
                SPEC["functions"][0],
                preconditions=["other <= cap"])]},
        ):
            with self.assertRaises(AbiError, msg=str(bad)):
                generate(bad, Path(tempfile.mkdtemp()))

    def test_example_spec_loads_and_cli(self):
        spec = load_spec(Path(ROOT) / "examples" / "abi" / "spec.json")
        self.assertEqual(spec["name"], "rattle_varint")
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(main([
                "abi", str(Path(ROOT) / "examples" / "abi" / "spec.json"),
                "--out", tmp, "--json",
            ]), 0)
            self.assertTrue((Path(tmp) / "rattle_varint.h").is_file())
            self.assertEqual(main(["abi", "/no/such/spec.json"]), 2)


class TestMcpVendored(unittest.TestCase):
    def test_templates_pass_own_checker(self):
        for name, template in TEMPLATES.items():
            result = check_contract(template)
            self.assertTrue(result["ok"], f"{name}: {result['findings']}")

    def test_unknown_tool_and_method(self):
        resp = handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": "nope", "arguments": {}}})
        self.assertEqual(resp["error"]["code"], -32602)
        resp = handle({"jsonrpc": "2.0", "id": 2, "method": "bogus"})
        self.assertEqual(resp["error"]["code"], -32601)
        self.assertIsNone(handle(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}))

    def test_stdio_round_trip_via_subcommand(self):
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2024-11-05",
                        "capabilities": {}, "clientInfo": {"name": "test"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "get_contract_template",
                        "arguments": {"name": "auth"}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
             "params": {"name": "check_contract",
                        "arguments": {"markdown": "## Ensures\n- true\n"}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
             "params": {"name": "brief_agent", "arguments": {}}},
            {"jsonrpc": "2.0", "id": 6, "method": "tools/call",
             "params": {"name": "list_family", "arguments": {}}},
        ]
        proc = subprocess.run(
            [sys.executable, "-m", "rattle_kit", "mcp"],
            input="\n".join(json.dumps(r) for r in requests) + "\n",
            capture_output=True, text=True, cwd=ROOT, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        responses = [json.loads(line) for line in proc.stdout.splitlines()]
        self.assertEqual([r["id"] for r in responses], [1, 2, 3, 4, 5, 6])
        self.assertEqual(responses[0]["result"]["serverInfo"]["name"],
                         "rattle-mcp")
        tools = responses[1]["result"]["tools"]
        self.assertEqual({t["name"] for t in tools},
                         {"get_contract_template", "check_contract",
                          "brief_agent", "list_family",
                          "slice_contract", "edit_contract",
                          "swarm_list", "swarm_claim",
                          "swarm_complete"})
        self.assertIn("## Requires",
                      responses[2]["result"]["content"][0]["text"])
        check = json.loads(responses[3]["result"]["content"][0]["text"])
        self.assertFalse(check["ok"])
        self.assertIn("Never weaken a contract",
                      responses[4]["result"]["content"][0]["text"])
        family = json.loads(responses[5]["result"]["content"][0]["text"])
        self.assertIn("rattle-kit", {e["name"] for e in family})

    def test_mcp_json_info_exits(self):
        self.assertEqual(main(["mcp", "--json"]), 0)


if __name__ == "__main__":
    unittest.main()
