"""Dependency-free MCP server over stdio (JSON-RPC 2.0, newline-delimited).

Implements initialize, ping, tools/list and tools/call by hand.
No SDK, standard library only.
"""

import json
import sys

from . import __version__
from .checker import check_contract
from .family import BRIEF, FAMILY
from .templates import TEMPLATES, get_template

PROTOCOL_VERSION = "2024-11-05"

TOOLS = [
    {
        "name": "get_contract_template",
        "description": "Get a plain-English requires/ensures contract template "
                       "for a security boundary: parser, auth, money, or sandbox.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string",
                         "enum": sorted(TEMPLATES),
                         "description": "Which boundary template to return."},
            },
            "required": ["name"],
        },
    },
    {
        "name": "check_contract",
        "description": "Validate a markdown contract: Requires, Ensures and "
                       "Assumptions sections present and non-empty, and no "
                       "trivially-true ensures clauses.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "markdown": {"type": "string",
                             "description": "The contract markdown to check."},
            },
            "required": ["markdown"],
        },
    },
    {
        "name": "brief_agent",
        "description": "Return the contract-first brief for using Rattle "
                       "correctly (for Claude, Codex, or any coding agent).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "list_family",
        "description": "List the rattle-* tools with URLs and descriptions.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _text_result(text, is_error=False):
    return {"content": [{"type": "text", "text": text}], "isError": is_error}


def call_tool(name, arguments):
    arguments = arguments or {}
    if name == "get_contract_template":
        template = get_template(str(arguments.get("name", "")).strip().lower())
        if template is None:
            return _text_result(
                "Unknown template. Choose one of: " + ", ".join(sorted(TEMPLATES)),
                is_error=True)
        return _text_result(template)
    if name == "check_contract":
        result = check_contract(arguments.get("markdown", ""))
        return _text_result(json.dumps(result, indent=2))
    if name == "brief_agent":
        return _text_result(BRIEF)
    if name == "list_family":
        return _text_result(json.dumps(FAMILY, indent=2))
    return None  # unknown tool -> JSON-RPC error


def handle(request):
    """Handle one JSON-RPC request dict; return response dict or None
    for notifications (no id)."""
    method = request.get("method")
    req_id = request.get("id")
    params = request.get("params") or {}

    def result(value):
        return {"jsonrpc": "2.0", "id": req_id, "result": value}

    def error(code, message):
        return {"jsonrpc": "2.0", "id": req_id,
                "error": {"code": code, "message": message}}

    if req_id is None:
        return None  # notification, e.g. notifications/initialized
    if method == "initialize":
        return result({
            "protocolVersion": params.get("protocolVersion", PROTOCOL_VERSION),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "rattle-mcp", "version": __version__},
        })
    if method == "ping":
        return result({})
    if method == "tools/list":
        return result({"tools": TOOLS})
    if method == "tools/call":
        outcome = call_tool(params.get("name"), params.get("arguments"))
        if outcome is None:
            return error(-32602, f"Unknown tool: {params.get('name')}")
        return result(outcome)
    return error(-32601, f"Method not found: {method}")


def serve(stdin=None, stdout=None):
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            stdout.write(json.dumps({
                "jsonrpc": "2.0", "id": None,
                "error": {"code": -32700, "message": "Parse error"}}) + "\n")
            stdout.flush()
            continue
        response = handle(request)
        if response is not None:
            stdout.write(json.dumps(response) + "\n")
            stdout.flush()


def main():
    serve()


if __name__ == "__main__":
    main()
