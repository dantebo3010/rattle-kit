import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from rattle_kit.cli import main
from rattle_kit.conformance import (DEFAULT_CORPUS, ConformanceError,
                                    run_conformance)
from rattle_kit.lsp import LspServer, read_message, serve, write_message

ROOT = Path(__file__).resolve().parent.parent
URI = "file:///tmp/contracts/auth.md"
WEAK = "# Auth\n\n## Ensures\n\n- result is not None\n\nTODO fix\n"
STRONG = """# Contract: parser

## Requires

- Input is attacker-controlled bytes, length at most `max_len`.

## Ensures

- Output length is at most `max_len`; invalid input is rejected
  with no partial state mutated.

## Failure modes

- Oversized input is rejected before allocation.

## Assumptions

- The allocator honours stated limits.
"""
MESSY = "### Ensures\n* Output is bounded by `max_len`; invalid input is rejected.\n\n# Requires\n+ Input is bytes, length at most `max_len`.\n"


def rpc(server, method, params=None, req_id=None):
    message = {"jsonrpc": "2.0", "method": method, "params": params or {}}
    if req_id is not None:
        message["id"] = req_id
    return server.handle(message)


def open_doc(server, text=WEAK, uri=URI):
    return rpc(server, "textDocument/didOpen",
               {"textDocument": {"uri": uri, "languageId": "markdown",
                                 "version": 1, "text": text}})


class TestLsp(unittest.TestCase):
    def test_initialize_capabilities(self):
        server = LspServer()
        (resp,) = rpc(server, "initialize", {"capabilities": {}}, req_id=1)
        self.assertEqual(resp["id"], 1)
        caps = resp["result"]["capabilities"]
        self.assertEqual(caps["textDocumentSync"], 1)
        self.assertTrue(caps["documentSymbolProvider"])
        self.assertTrue(caps["hoverProvider"])
        self.assertTrue(caps["documentFormattingProvider"])
        self.assertEqual(resp["result"]["serverInfo"]["name"], "rattle-kit-lsp")
        self.assertEqual(rpc(server, "initialized", {}), [])

    def test_weak_contract_gets_diagnostics_with_codes_and_fixes(self):
        server = LspServer()
        (note,) = open_doc(server)
        self.assertEqual(note["method"], "textDocument/publishDiagnostics")
        diags = note["params"]["diagnostics"]
        codes = {d["code"] for d in diags}
        self.assertIn("RK001", codes)   # missing requires
        self.assertIn("RK011", codes)   # sensitive, no precondition
        self.assertTrue({"RK006", "RK007"} & codes)  # trivial ensures
        for d in diags:
            self.assertEqual(d["source"], "rattle-kit")
            self.assertIn(d["severity"], (1, 2, 3))
            self.assertIn("fix:", d["message"])
            self.assertTrue(d["data"]["fix"])
            self.assertGreaterEqual(d["range"]["start"]["line"], 0)

    def test_did_change_to_strong_clears_diagnostics(self):
        server = LspServer()
        open_doc(server)
        (note,) = rpc(server, "textDocument/didChange", {
            "textDocument": {"uri": URI, "version": 2},
            "contentChanges": [{"text": STRONG}],
        })
        self.assertEqual(note["params"]["diagnostics"], [])
        (note,) = rpc(server, "textDocument/didClose",
                      {"textDocument": {"uri": URI}})
        self.assertEqual(note["params"]["diagnostics"], [])

    def test_document_symbols_for_sections(self):
        server = LspServer()
        open_doc(server, STRONG)
        (resp,) = rpc(server, "textDocument/documentSymbol",
                      {"textDocument": {"uri": URI}}, req_id=2)
        names = [s["name"] for s in resp["result"]]
        self.assertEqual(names, ["Requires", "Ensures",
                                 "Failure modes", "Assumptions"])
        for symbol in resp["result"]:
            self.assertTrue(symbol["detail"])
            self.assertLessEqual(symbol["range"]["start"]["line"],
                                 symbol["range"]["end"]["line"])

    def test_hover_explains_section(self):
        server = LspServer()
        open_doc(server, STRONG)
        ensures_line = STRONG.splitlines().index("## Ensures")
        (resp,) = rpc(server, "textDocument/hover", {
            "textDocument": {"uri": URI},
            "position": {"line": ensures_line + 2, "character": 3},
        }, req_id=3)
        self.assertIn("Ensures", resp["result"]["contents"]["value"])
        self.assertIn("rejected", resp["result"]["contents"]["value"])
        (resp,) = rpc(server, "textDocument/hover", {
            "textDocument": {"uri": URI},
            "position": {"line": 0, "character": 2},
        }, req_id=4)
        self.assertIsNone(resp["result"])

    def test_formatting_idempotent(self):
        server = LspServer()
        open_doc(server, MESSY)
        (resp,) = rpc(server, "textDocument/formatting",
                      {"textDocument": {"uri": URI},
                       "options": {"tabSize": 2, "insertSpaces": True}},
                      req_id=5)
        edits = resp["result"]
        self.assertEqual(len(edits), 1)
        formatted = edits[0]["newText"]
        self.assertLess(formatted.index("## Requires"),
                        formatted.index("## Ensures"))
        # Apply the edit, format again: no further edits.
        rpc(server, "textDocument/didChange", {
            "textDocument": {"uri": URI, "version": 2},
            "contentChanges": [{"text": formatted}],
        })
        (resp,) = rpc(server, "textDocument/formatting",
                      {"textDocument": {"uri": URI}, "options": {}}, req_id=6)
        self.assertEqual(resp["result"], [])

    def test_unknown_method_and_unopened_document(self):
        server = LspServer()
        (resp,) = rpc(server, "textDocument/definition", {}, req_id=7)
        self.assertEqual(resp["error"]["code"], -32601)
        self.assertEqual(rpc(server, "workspace/didChangeConfiguration", {}), [])
        (resp,) = rpc(server, "textDocument/hover",
                      {"textDocument": {"uri": URI},
                       "position": {"line": 0, "character": 0}}, req_id=8)
        self.assertEqual(resp["error"]["code"], -32602)

    def test_framed_stdio_round_trip_and_exit_codes(self):
        requests = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "textDocument/didOpen",
             "params": {"textDocument": {"uri": URI, "text": WEAK}}},
            {"jsonrpc": "2.0", "id": 2, "method": "shutdown", "params": {}},
            {"jsonrpc": "2.0", "method": "exit"},
        ]
        stdin = io.BytesIO()
        for req in requests:
            write_message(stdin, req)
        stdin.seek(0)
        stdout = io.BytesIO()
        self.assertEqual(serve(stdin, stdout), 0)
        stdout.seek(0)
        messages = []
        while True:
            msg = read_message(stdout)
            if msg is None:
                break
            messages.append(msg)
        self.assertEqual(messages[0]["result"]["serverInfo"]["name"],
                         "rattle-kit-lsp")
        self.assertEqual(messages[1]["method"],
                         "textDocument/publishDiagnostics")
        self.assertTrue(messages[1]["params"]["diagnostics"])
        self.assertIsNone(messages[2]["result"])
        # exit without shutdown is exit code 1, per LSP.
        stdin = io.BytesIO()
        write_message(stdin, {"jsonrpc": "2.0", "method": "exit"})
        stdin.seek(0)
        self.assertEqual(serve(stdin, io.BytesIO()), 1)

    def test_cli_json_info(self):
        proc = subprocess.run(
            [sys.executable, "-m", "rattle_kit", "lsp", "--json"],
            capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout)["server"]["name"],
                         "rattle-kit-lsp")


class TestConformance(unittest.TestCase):
    def test_shipped_corpus_passes(self):
        report = run_conformance()
        self.assertTrue(report["ok"], report["cases"])
        self.assertEqual(report["passed"], len(report["cases"]))
        self.assertGreaterEqual(report["passed"], 10)
        kinds = {c["kind"] for c in report["cases"]}
        self.assertEqual(kinds, {"lint", "scan", "fmt", "certify"})
        ids = {c["id"] for c in report["cases"]}
        self.assertIn("tampered-certificate-rejected", ids)

    def test_cli_json_and_exit_codes(self):
        out = io.StringIO()
        import contextlib
        with contextlib.redirect_stdout(out):
            code = main(["conformance", "--json"])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out.getvalue())["ok"])
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["conformance", "/no/such-corpus-xyz"]), 2)

    def test_mismatch_fails_with_problems(self):
        with tempfile.TemporaryDirectory() as tmp:
            corpus = Path(tmp) / "corpus"
            shutil.copytree(DEFAULT_CORPUS, corpus)
            # Weaken the strong fixture: expectation must now fail.
            strong = corpus / "fixtures/contracts/strong-parser.md"
            strong.write_text("# Contract: parser\n\n## Ensures\n\n"
                              "- result is not None\n")
            report = run_conformance(corpus)
            self.assertFalse(report["ok"])
            failed = [c for c in report["cases"] if not c["pass"]]
            self.assertTrue(failed)
            self.assertTrue(all(c["problems"] for c in failed))
            out = io.StringIO()
            import contextlib
            with contextlib.redirect_stdout(out):
                self.assertEqual(main(["conformance", str(corpus)]), 1)

    def test_bad_manifest_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "manifest.json").write_text('{"schema": "nope"}')
            with self.assertRaises(ConformanceError):
                run_conformance(Path(tmp))


if __name__ == "__main__":
    unittest.main()
