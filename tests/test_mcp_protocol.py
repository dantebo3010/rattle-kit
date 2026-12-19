"""Dual MCP protocol: 2026-07-28 stateless + 2024-11-05 legacy."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rattle_kit.mcp.server import handle  # noqa: E402

META = {"_meta": {
    "io.modelcontextprotocol/protocolVersion": "2026-07-28",
    "io.modelcontextprotocol/clientCapabilities": {},
}}


def rpc(method, params=None, req_id=1):
    return handle({"jsonrpc": "2.0", "id": req_id, "method": method,
                   "params": params or {}})


class TestCurrentStateless(unittest.TestCase):
    def test_discover_without_handshake(self):
        resp = rpc("server/discover", META)
        result = resp["result"]
        self.assertEqual(result["resultType"], "complete")
        self.assertEqual(result["protocolVersion"], "2026-07-28")
        self.assertIn("2024-11-05", result["supportedVersions"])
        self.assertEqual(result["serverInfo"]["name"], "rattle-mcp")
        self.assertGreater(result["ttlMs"], 0)
        self.assertEqual(result["cacheScope"], "public")

    def test_list_and_call_without_initialize(self):
        listed = rpc("tools/list", META, 2)["result"]
        self.assertEqual(listed["resultType"], "complete")
        self.assertIn("ttlMs", listed)
        self.assertIn("cacheScope", listed)
        self.assertIn("serverInfo", listed)
        self.assertEqual({t["name"] for t in listed["tools"]},
                         {"get_contract_template", "check_contract",
                          "brief_agent", "list_family",
                          "slice_contract", "edit_contract",
                          "swarm_list", "swarm_claim",
                          "swarm_complete"})
        called = rpc("tools/call", {**META, "name": "brief_agent",
                                    "arguments": {}}, 3)["result"]
        self.assertEqual(called["resultType"], "complete")
        self.assertIn("serverInfo", called)
        self.assertIn("Never weaken a contract",
                      called["content"][0]["text"])

    def test_ping_removed_new_style(self):
        resp = rpc("ping", META)
        self.assertEqual(resp["error"]["code"], -32601)
        self.assertIn("server/discover", resp["error"]["message"])

    def test_version_mismatch_clear_error(self):
        bad = {"_meta": {
            "io.modelcontextprotocol/protocolVersion": "1999-01-01"}}
        resp = rpc("tools/list", bad)
        self.assertEqual(resp["error"]["code"], -32602)
        self.assertIn("1999-01-01", resp["error"]["message"])
        self.assertIn("2026-07-28", resp["error"]["message"])
        self.assertEqual(resp["error"]["data"]["supportedVersions"],
                         ["2026-07-28", "2024-11-05"])

    def test_stdio_new_style_no_handshake(self):
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "server/discover",
             "params": META},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list",
             "params": META},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {**META, "name": "list_family", "arguments": {}}},
        ]
        proc = subprocess.run(
            [sys.executable, "-m", "rattle_kit", "mcp"],
            input="\n".join(json.dumps(r) for r in requests) + "\n",
            capture_output=True, text=True, cwd=ROOT, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        responses = [json.loads(line) for line in proc.stdout.splitlines()]
        self.assertEqual([r["id"] for r in responses], [1, 2, 3])
        for resp in responses:
            self.assertEqual(resp["result"]["resultType"], "complete")


class TestLegacy(unittest.TestCase):
    def test_initialize_ping_list_call_unchanged(self):
        init = rpc("initialize", {"protocolVersion": "2024-11-05",
                                  "capabilities": {},
                                  "clientInfo": {"name": "test"}})["result"]
        self.assertEqual(init["protocolVersion"], "2024-11-05")
        self.assertEqual(init["serverInfo"]["name"], "rattle-mcp")
        self.assertNotIn("resultType", init)
        self.assertEqual(rpc("ping", {}, 2)["result"], {})
        listed = rpc("tools/list", {}, 3)["result"]
        self.assertEqual(len(listed["tools"]), 9)
        self.assertNotIn("resultType", listed)
        called = rpc("tools/call", {"name": "get_contract_template",
                                    "arguments": {"name": "auth"}}, 4)
        self.assertIn("## Requires",
                      called["result"]["content"][0]["text"])

    def test_initialize_unknown_version_error(self):
        resp = rpc("initialize", {"protocolVersion": "1999-01-01"})
        self.assertEqual(resp["error"]["code"], -32602)
        self.assertIn("server/discover", resp["error"]["message"])


if __name__ == "__main__":
    unittest.main()
