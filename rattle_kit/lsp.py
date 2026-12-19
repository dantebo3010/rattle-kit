"""Minimal Language Server Protocol server for contract markdown.

Hand-implemented JSON-RPC 2.0 with Content-Length framing over
stdio, dependency-free, like the MCP server. Scope is deliberately
small and honest: it serves the contract-markdown workflow, not
Rattle source code and not proofs.

- ``initialize`` / ``initialized`` / ``shutdown`` / ``exit``
- full-sync ``textDocument/didOpen`` / ``didChange`` / ``didClose``
  with ``publishDiagnostics`` from the contract linter: stable
  RK codes, severity, and the agent-applicable ``fix`` in the message
- ``textDocument/documentSymbol`` for contract sections
- ``textDocument/hover`` explaining what each section is for
- ``textDocument/formatting`` via the canonical ``fmt`` logic
  (idempotent: formatting a formatted document returns no edits)

Diagnostics are heuristic lint, exactly like ``rattle-kit lint``;
nothing here judges whether a contract is true or proved.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import __version__
from .contractfmt import CANONICAL, _canonical_key, format_contract
from .contractlint import lint_text

SERVER_INFO = {"name": "rattle-kit-lsp", "version": __version__}

CAPABILITIES = {
    "textDocumentSync": 1,  # Full
    "documentSymbolProvider": True,
    "hoverProvider": True,
    "documentFormattingProvider": True,
}

SECTION_PURPOSE = {
    "requires": (
        "**Requires** — preconditions on untrusted input at this trust "
        "boundary. Everything the implementation may assume, stated so "
        "a caller (or agent) can check it before calling."
    ),
    "ensures": (
        "**Ensures** — the guarantee, in checkable terms: what value, "
        "within what bound, and what happens to invalid input "
        "(rejected, default deny, no partial effects). This is the "
        "part a human reviews and a proof must establish."
    ),
    "failure_modes": (
        "**Failure modes** — how invalid input is rejected and what "
        "state survives rejection. Unstated rejection is how parsers "
        "and auth checks fail open."
    ),
    "assumptions": (
        "**Assumptions** — environment facts the proof rests on "
        "(keys, clocks, allocator, machine model). Proofs end at a "
        "formal model; assumptions are where reality can differ."
    ),
    "proof": (
        "**What a proof must cover** — the proof obligations: each "
        "Ensures clause, each failure mode, and the boundaries where "
        "assumptions are discharged or checked at run time."
    ),
}
_TITLES = dict(CANONICAL)
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_SEVERITY = {"error": 1, "warning": 2, "info": 3}  # LSP DiagnosticSeverity
_SYMBOL_KIND_STRUCT = 23


def server_info() -> dict:
    return {
        "server": SERVER_INFO,
        "capabilities": CAPABILITIES,
        "transport": "stdio, Content-Length framed JSON-RPC 2.0",
        "documents": "contract markdown (full sync)",
        "limits": "heuristic lint diagnostics; no Rattle source, no proofs",
    }


def _display_name(uri: str) -> str:
    """Path-ish name from a document URI, for naming heuristics."""
    parsed = urlparse(uri)
    if parsed.scheme == "file":
        return unquote(parsed.path) or "untitled.md"
    return Path(unquote(parsed.path)).name or "untitled.md"


def diagnostics_for(uri: str, text: str) -> list[dict]:
    lines = text.splitlines()
    out = []
    for d in lint_text(text, _display_name(uri))["diagnostics"]:
        line_no = max(0, d["line"] - 1)
        line_text = lines[line_no] if line_no < len(lines) else ""
        out.append({
            "range": {
                "start": {"line": line_no, "character": 0},
                "end": {"line": line_no, "character": len(line_text)},
            },
            "severity": _SEVERITY.get(d["severity"], 2),
            "code": d["code"],
            "source": "rattle-kit",
            "message": f"{d['message']}\nfix: {d['fix']}",
            "data": {"rule": d["rule"], "fix": d["fix"]},
        })
    return out


def _sections(text: str) -> list[dict]:
    """Contract sections with 0-based line spans, in document order."""
    lines = text.splitlines()
    found = []
    for i, raw in enumerate(lines):
        heading = _HEADING.match(raw)
        if not heading or len(heading.group(1)) > 3:
            continue
        key = _canonical_key(heading.group(2))
        if key is None:
            continue
        found.append({"key": key, "title": _TITLES[key],
                      "start": i, "heading": raw})
    for idx, section in enumerate(found):
        section["end"] = (found[idx + 1]["start"] - 1
                          if idx + 1 < len(found) else len(lines) - 1)
        section["end"] = max(section["end"], section["start"])
    return found


def document_symbols(text: str) -> list[dict]:
    lines = text.splitlines()
    symbols = []
    for section in _sections(text):
        end_line = section["end"]
        symbols.append({
            "name": section["title"],
            "detail": SECTION_PURPOSE[section["key"]].split(" — ")[1]
                      .split(".")[0] + ".",
            "kind": _SYMBOL_KIND_STRUCT,
            "range": {
                "start": {"line": section["start"], "character": 0},
                "end": {"line": end_line,
                        "character": len(lines[end_line]) if lines else 0},
            },
            "selectionRange": {
                "start": {"line": section["start"], "character": 0},
                "end": {"line": section["start"],
                        "character": len(section["heading"])},
            },
            "children": [],
        })
    return symbols


def hover(text: str, position: dict) -> dict | None:
    line_no = position.get("line", 0)
    lines = text.splitlines()
    if not (0 <= line_no < len(lines)):
        return None
    # On a section heading, or anywhere inside a section: explain it.
    for section in _sections(text):
        if section["start"] <= line_no <= section["end"]:
            return {
                "contents": {"kind": "markdown",
                             "value": SECTION_PURPOSE[section["key"]]},
                "range": {
                    "start": {"line": section["start"], "character": 0},
                    "end": {"line": section["start"],
                            "character": len(section["heading"])},
                },
            }
    # A bare section word in prose (e.g. the title) still explains.
    word_match = re.search(r"[A-Za-z]+", lines[line_no][position.get("character", 0):])
    if word_match:
        key = _canonical_key(word_match.group(0))
        if key:
            return {"contents": {"kind": "markdown",
                                 "value": SECTION_PURPOSE[key]}}
    return None


def formatting_edits(text: str) -> list[dict]:
    formatted = format_contract(text)
    if formatted == text:
        return []
    lines = text.splitlines()
    end = {"line": len(lines), "character": 0}
    if lines and not text.endswith("\n"):
        end = {"line": len(lines) - 1, "character": len(lines[-1])}
    return [{
        "range": {"start": {"line": 0, "character": 0}, "end": end},
        "newText": formatted,
    }]


class LspServer:
    """Stateful handler; ``handle`` returns a list of messages to send."""

    def __init__(self) -> None:
        self.documents: dict[str, str] = {}
        self.shutdown_requested = False
        self.exit_code: int | None = None

    def _publish(self, uri: str) -> dict:
        return {
            "jsonrpc": "2.0",
            "method": "textDocument/publishDiagnostics",
            "params": {"uri": uri,
                       "diagnostics": diagnostics_for(uri, self.documents[uri])},
        }

    def handle(self, message: dict) -> list[dict]:
        method = message.get("method")
        req_id = message.get("id")
        params = message.get("params") or {}
        if not isinstance(params, dict):
            params = {}

        def result(value):
            return [{"jsonrpc": "2.0", "id": req_id, "result": value}]

        def error(code, text):
            return [{"jsonrpc": "2.0", "id": req_id,
                     "error": {"code": code, "message": text}}]

        if method == "initialize":
            return result({"capabilities": CAPABILITIES,
                           "serverInfo": SERVER_INFO})
        if method == "initialized":
            return []
        if method == "shutdown":
            self.shutdown_requested = True
            return result(None)
        if method == "exit":
            self.exit_code = 0 if self.shutdown_requested else 1
            return []

        if method in ("textDocument/didOpen", "textDocument/didChange"):
            doc = params.get("textDocument") or {}
            uri = doc.get("uri", "")
            if method == "textDocument/didOpen":
                text = doc.get("text", "")
            else:
                changes = params.get("contentChanges") or []
                # Full sync: the last change carries the whole document.
                text = changes[-1].get("text", "") if changes else ""
            self.documents[uri] = text
            return [self._publish(uri)]
        if method == "textDocument/didClose":
            uri = (params.get("textDocument") or {}).get("uri", "")
            self.documents.pop(uri, None)
            return [{"jsonrpc": "2.0",
                     "method": "textDocument/publishDiagnostics",
                     "params": {"uri": uri, "diagnostics": []}}]
        if method == "textDocument/didSave":
            return []

        if method in ("textDocument/documentSymbol", "textDocument/hover",
                      "textDocument/formatting"):
            uri = (params.get("textDocument") or {}).get("uri", "")
            text = self.documents.get(uri)
            if text is None:
                return error(-32602,
                             f"document not open: {uri}; "
                             "fix: send textDocument/didOpen first")
            if method == "textDocument/documentSymbol":
                return result(document_symbols(text))
            if method == "textDocument/hover":
                return result(hover(text, params.get("position") or {}))
            return result(formatting_edits(text))

        if req_id is None:
            return []  # unknown notification: ignore, per LSP
        return error(-32601, f"method not supported: {method}; "
                             "fix: use initialize, documentSymbol, hover, "
                             "formatting, shutdown")


def read_message(stream) -> dict | None:
    """Read one Content-Length framed message; None at EOF."""
    headers = {}
    while True:
        line = stream.readline()
        if not line:
            return None
        line = line.strip()
        if not line:
            break
        if b":" in line:
            name, value = line.split(b":", 1)
            headers[name.strip().lower()] = value.strip()
    length = int(headers.get(b"content-length", b"0"))
    if length <= 0:
        return None
    body = stream.read(length)
    if len(body) < length:
        return None
    return json.loads(body.decode("utf-8"))


def write_message(stream, message: dict) -> None:
    body = json.dumps(message).encode("utf-8")
    stream.write(f"Content-Length: {len(body)}\r\n\r\n".encode("ascii"))
    stream.write(body)
    stream.flush()


def serve(stdin=None, stdout=None) -> int:
    stdin = stdin if stdin is not None else sys.stdin.buffer
    stdout = stdout if stdout is not None else sys.stdout.buffer
    server = LspServer()
    while server.exit_code is None:
        try:
            message = read_message(stdin)
        except (ValueError, UnicodeDecodeError):
            return 2
        if message is None:
            break
        for outgoing in server.handle(message):
            write_message(stdout, outgoing)
    return server.exit_code if server.exit_code is not None else 0
