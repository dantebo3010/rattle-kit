"""v0.18.0: MCP async swarm tasks, C11 backend slice, registry prep."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rattle_kit.abi import generate, load_spec, render_c  # noqa: E402
from rattle_kit.mcp.server import TOOLS, call_tool, handle  # noqa: E402
from rattle_kit.swarm import Ledger  # noqa: E402

META = {"_meta": {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientCapabilities": {}}}


def tool_json(name, args):
    result = call_tool(name, args)
    assert result is not None, name
    return result["isError"], json.loads(result["content"][0]["text"])


class McpSwarmTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = str(Path(self.tmp.name) / ".rattle-swarm")
        self.ledger = Ledger(self.dir)
        self.ledger.init()
        contract = Path(self.tmp.name) / "contract.md"
        contract.write_text("# Contract\n\n## Requires\n\n- x > 0\n")
        added = self.ledger.add("Do the thing", contract=str(contract),
                                evidence_required=["receipt"])
        self.task_id = added["task"]["id"]

    def tearDown(self):
        self.tmp.cleanup()

    def lease(self, scope, task=True):
        issued = self.ledger.lease_issue(
            [scope], subject="worker-1",
            task_id=self.task_id if task else None)
        return issued["token"]

    def test_tools_listed_both_protocols(self):
        names = {t["name"] for t in TOOLS}
        self.assertTrue({"swarm_list", "swarm_claim",
                         "swarm_complete"} <= names)
        listed = handle({"jsonrpc": "2.0", "id": 1,
                         "method": "tools/list",
                         "params": dict(META)})["result"]["tools"]
        self.assertIn("swarm_claim", {t["name"] for t in listed})
        legacy = handle({"jsonrpc": "2.0", "id": 2,
                         "method": "tools/list",
                         "params": {}})["result"]["tools"]
        self.assertIn("swarm_complete", {t["name"] for t in legacy})

    def test_list_poll_open_tasks(self):
        err, payload = tool_json("swarm_list",
                                 {"ledger": self.dir,
                                  "status": "open"})
        self.assertFalse(err)
        self.assertEqual([t["id"] for t in payload["tasks"]],
                         [self.task_id])

    def test_claim_requires_lease(self):
        err, payload = tool_json("swarm_claim", {
            "ledger": self.dir, "task_id": self.task_id,
            "agent": "worker-1"})
        self.assertTrue(err)
        self.assertIn("lease", payload["error"])
        err, payload = tool_json("swarm_claim", {
            "ledger": self.dir, "task_id": self.task_id,
            "agent": "worker-1", "lease_token": "bogus"})
        self.assertTrue(err)
        self.assertIn("lease check failed", payload["error"])

    def test_claim_wrong_scope_and_revoked_denied(self):
        wrong = self.lease("swarm:complete")
        err, payload = tool_json("swarm_claim", {
            "ledger": self.dir, "task_id": self.task_id,
            "agent": "worker-1", "lease_token": wrong})
        self.assertTrue(err)
        self.assertIn("swarm:claim", payload["error"])
        issued = self.ledger.lease_issue(["swarm:claim"],
                                         subject="worker-1",
                                         task_id=self.task_id)
        self.ledger.lease_revoke(issued["lease"]["id"])
        err, payload = tool_json("swarm_claim", {
            "ledger": self.dir, "task_id": self.task_id,
            "agent": "worker-1", "lease_token": issued["token"]})
        self.assertTrue(err)
        self.assertIn("revoked", payload["error"])

    def test_claim_complete_flow_with_evidence(self):
        err, payload = tool_json("swarm_claim", {
            "ledger": self.dir, "task_id": self.task_id,
            "agent": "worker-1", "model": "test-model",
            "lease_token": self.lease("swarm:claim")})
        self.assertFalse(err, payload)
        self.assertEqual(payload["task"]["status"], "claimed")
        # Empty evidence refused: task declares evidence_required.
        err, payload = tool_json("swarm_complete", {
            "ledger": self.dir, "task_id": self.task_id,
            "lease_token": self.lease("swarm:complete")})
        self.assertTrue(err)
        self.assertIn("evidence", payload["error"])
        evidence = Path(self.tmp.name) / "receipt.json"
        evidence.write_text('{"ok": true}\n')
        err, payload = tool_json("swarm_complete", {
            "ledger": self.dir, "task_id": self.task_id,
            "evidence": [str(evidence)], "spend_tokens": 123,
            "lease_token": self.lease("swarm:complete")})
        self.assertFalse(err, payload)
        self.assertEqual(payload["task"]["status"], "completed")
        self.assertEqual(payload["task"]["spend"]["tokens"], 123)
        err, payload = tool_json("swarm_list",
                                 {"ledger": self.dir,
                                  "status": "completed"})
        self.assertEqual(len(payload["tasks"]), 1)

    def test_lease_bound_to_other_task_denied(self):
        other = self.ledger.add("Other")["task"]["id"]
        token = self.ledger.lease_issue(
            ["swarm:claim"], subject="worker-1",
            task_id=other)["token"]
        err, payload = tool_json("swarm_claim", {
            "ledger": self.dir, "task_id": self.task_id,
            "agent": "worker-1", "lease_token": token})
        self.assertTrue(err)
        self.assertIn("bound to task", payload["error"])


SPEC = {
    "name": "demo_codec",
    "functions": [
        {"name": "demo_decode", "return": "i32",
         "params": [{"name": "buf", "type": "bytes"},
                    {"name": "len", "type": "usize"},
                    {"name": "cap", "type": "usize"}],
         "preconditions": ["buf is not None", "len <= cap"],
         "ensures": ["returns bytes consumed or a negative error"]},
        {"name": "demo_encoded_len", "return": "usize",
         "params": [{"name": "value", "type": "u64"}],
         "preconditions": []},
        {"name": "demo_reset", "return": "void",
         "params": [{"name": "state", "type": "mut_bytes"}],
         "preconditions": ["state is not None"]},
        {"name": "demo_name", "return": "cstr",
         "params": [], "preconditions": []},
    ],
}


class C11BackendTests(unittest.TestCase):
    def test_render_c_guards_and_sentinels(self):
        c = render_c(SPEC)
        self.assertIn("demo_decode_preconditions_hold(buf, len, cap)", c)
        self.assertIn("DEMO_CODEC_ERR_PRECONDITION", c)
        self.assertIn("DEMO_CODEC_ERR_NOT_IMPLEMENTED", c)
        self.assertIn("return -1;", c)       # signed sentinel
        self.assertIn("return 0;", c)        # unsigned sentinel
        self.assertIn("return NULL;", c)     # pointer sentinel
        self.assertIn("_Thread_local", c)
        self.assertEqual(c, render_c(SPEC))  # deterministic

    def test_generate_emits_c_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            written = generate(SPEC, Path(tmp))
            names = {p.name for p in written}
            self.assertIn("demo_codec.c", names)
            self.assertIn("demo_codec.h", names)

    @unittest.skipUnless(shutil.which("cc"), "cc not available")
    def test_compiles_and_error_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            generate(SPEC, out)
            main = out / "main.c"
            main.write_text(
                '#include "demo_codec.h"\n'
                "#include <stdio.h>\n"
                "int main(void) {\n"
                "    uint8_t buf[4] = {1, 2, 3, 4};\n"
                "    if (demo_decode(0, 4, 4) != -1) return 1;\n"
                "    if (demo_codec_last_error() != "
                "DEMO_CODEC_ERR_PRECONDITION) return 2;\n"
                "    if (demo_decode(buf, 9, 4) != -1) return 3;\n"
                "    if (demo_codec_last_error() != "
                "DEMO_CODEC_ERR_PRECONDITION) return 4;\n"
                "    if (demo_decode(buf, 4, 4) != -1) return 5;\n"
                "    if (demo_codec_last_error() != "
                "DEMO_CODEC_ERR_NOT_IMPLEMENTED) return 6;\n"
                "    if (demo_encoded_len(7) != 0) return 7;\n"
                "    if (demo_name() != 0) return 8;\n"
                "    demo_reset(0);\n"
                "    if (demo_codec_last_error() != "
                "DEMO_CODEC_ERR_PRECONDITION) return 9;\n"
                '    puts("c11-ok");\n'
                "    return 0;\n"
                "}\n")
            exe = out / "t"
            build = subprocess.run(
                ["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                 str(main), str(out / "demo_codec.c"), "-o", str(exe)],
                capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            run = subprocess.run([str(exe)], capture_output=True,
                                 text=True)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn("c11-ok", run.stdout)

    @unittest.skipUnless(shutil.which("cc"), "cc not available")
    def test_example_spec_compiles(self):
        spec = load_spec(ROOT / "examples" / "abi" / "spec.json")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            generate(spec, out)
            build = subprocess.run(
                ["cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                 "-c", str(out / "rattle_varint.c"),
                 "-o", str(out / "x.o")],
                capture_output=True, text=True)
            self.assertEqual(build.returncode, 0, build.stderr)


class RegistryPrepTests(unittest.TestCase):
    def test_pyproject_metadata(self):
        text = (ROOT / "pyproject.toml").read_text()
        for needle in ('name = "rattle-kit"', 'version = "0.19.0"',
                       "authors", "classifiers", "[project.urls]",
                       "Repository", "Issues",
                       'rattle-kit = "rattle_kit.cli:main"'):
            self.assertIn(needle, text)

    def test_manifest_and_version_agree(self):
        manifest = (ROOT / "MANIFEST.in").read_text()
        for needle in ("README.md", "LICENSE", "rattle_kit/data",
                       "examples"):
            self.assertIn(needle, manifest)
        init = (ROOT / "rattle_kit" / "__init__.py").read_text()
        self.assertIn('__version__ = "0.19.0"', init)


if __name__ == "__main__":
    unittest.main()
