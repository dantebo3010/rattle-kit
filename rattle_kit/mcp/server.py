"""Dependency-free MCP server over stdio (JSON-RPC 2.0, newline-delimited).

Dual protocol support, implemented by hand, no SDK:

- Current revision 2026-07-28, stateless: no initialize handshake and
  no sessions. Clients call server/discover, tools/list and tools/call
  directly, carrying per-request _meta with
  io.modelcontextprotocol/protocolVersion and clientCapabilities.
  Results carry resultType; discover/list results also carry ttlMs
  and cacheScope. ping and server-initiated requests are gone
  (MRTR replaces the latter; this server never initiates requests).
- Legacy revision 2024-11-05: initialize, ping, tools/list and
  tools/call exactly as before, for older clients.
"""

import json
import os
import sys

from . import __version__
from .checker import check_contract
from .family import BRIEF, FAMILY
from .templates import TEMPLATES, get_template
from ..slicing import edit_contract, slice_contract
from ..swarm import LEDGER_DIR, Ledger, SwarmError

PROTOCOL_VERSION = "2024-11-05"  # legacy, handshake-based
CURRENT_PROTOCOL_VERSION = "2026-07-28"  # stateless, discover-based
SUPPORTED_PROTOCOL_VERSIONS = [CURRENT_PROTOCOL_VERSION, PROTOCOL_VERSION]
META_PROTOCOL_VERSION = "io.modelcontextprotocol/protocolVersion"
META_CLIENT_CAPABILITIES = "io.modelcontextprotocol/clientCapabilities"
# Tool list and server identity change only on upgrade; safe to cache.
CACHE_TTL_MS = 3_600_000
CACHE_SCOPE = "public"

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
    {
        "name": "slice_contract",
        "description": "Semantic slice: return only the contract sections "
                       "relevant to a query, verbatim, with scores. Spend "
                       "tokens on the clauses you need.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "markdown": {"type": "string"},
                "query": {"type": "string"},
                "max_sections": {"type": "integer", "default": 3},
            },
            "required": ["markdown", "query"],
        },
    },
    {
        "name": "edit_contract",
        "description": "Structured edit: replace one named contract section "
                       "body, return the full markdown plus lint re-check. "
                       "Edit structure, not text offsets.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "markdown": {"type": "string"},
                "section": {"type": "string",
                            "description": "e.g. Requires, Ensures, "
                                           "Failure modes, Assumptions"},
                "new_body": {"type": "string"},
            },
            "required": ["markdown", "section", "new_body"],
        },
    },
    {
        "name": "swarm_list",
        "description": "Async tasks: list swarm ledger tasks (optionally "
                       "by status) so a harness or worker can poll for "
                       "work. Read-only; no lease needed.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {"type": "string",
                           "enum": ["open", "claimed", "completed",
                                    "failed"]},
                "ledger": {"type": "string",
                           "description": "Ledger directory; default "
                                          "$RATTLE_SWARM_DIR or "
                                          ".rattle-swarm."},
            },
        },
    },
    {
        "name": "swarm_claim",
        "description": "Async tasks: claim one swarm task. Requires a "
                       "capability lease token (from `rattle-kit swarm "
                       "lease issue`) granting swarm:claim, bound to "
                       "this task or unbound. Contract pin is checked; "
                       "a changed contract refuses the claim.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "agent": {"type": "string"},
                "model": {"type": "string"},
                "lease_token": {"type": "string",
                                "description": "Capability lease token; "
                                               "never log or commit it."},
                "ledger": {"type": "string"},
            },
            "required": ["task_id", "agent", "lease_token"],
        },
    },
    {
        "name": "swarm_complete",
        "description": "Async tasks: complete a claimed swarm task with "
                       "evidence file paths or SHA-256 digests. "
                       "Requires a lease token granting swarm:complete. "
                       "Prose 'done' is not evidence; tasks that "
                       "declare evidence_required refuse empty evidence.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "lease_token": {"type": "string"},
                "evidence": {"type": "array",
                             "items": {"type": "string"}},
                "spend_tokens": {"type": "integer"},
                "spend_seconds": {"type": "integer"},
                "note": {"type": "string"},
                "ledger": {"type": "string"},
            },
            "required": ["task_id", "lease_token"],
        },
    },
]


def _ledger(arguments):
    return Ledger(arguments.get("ledger")
                  or os.environ.get("RATTLE_SWARM_DIR")
                  or LEDGER_DIR)


def _swarm_error(exc):
    payload = {"ok": False, "error": str(exc)}
    fix = getattr(exc, "fix", "")
    if fix:
        payload["fix"] = fix
    return _text_result(json.dumps(payload, indent=2), is_error=True)


def _lease_gate(ledger, arguments, scope):
    """Return an error result, or None when the lease authorizes."""
    token = str(arguments.get("lease_token") or "")
    if not token:
        return _text_result(json.dumps({
            "ok": False,
            "error": f"{scope} requires a capability lease token",
            "fix": "harness issues one: rattle-kit swarm lease issue "
                   f"--scope {scope} --subject <agent> "
                   "--task <task_id>; pass it as lease_token, never "
                   "log or commit it"}, indent=2), is_error=True)
    check = ledger.lease_check(token, required_scope=scope,
                               task_id=arguments.get("task_id"))
    if not check["ok"]:
        return _text_result(json.dumps({
            "ok": False,
            "error": "lease check failed: "
                     + "; ".join(check["problems"]),
            "fix": "ask the harness for a fresh lease granting "
                   f"{scope} for this task; expired or revoked "
                   "leases never authorize"}, indent=2), is_error=True)
    return None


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
    if name == "slice_contract":
        result = slice_contract(arguments.get("markdown", ""),
                                arguments.get("query", ""),
                                int(arguments.get("max_sections", 3)))
        return _text_result(json.dumps(result, indent=2))
    if name == "edit_contract":
        result = edit_contract(arguments.get("markdown", ""),
                               arguments.get("section", ""),
                               arguments.get("new_body", ""))
        return _text_result(json.dumps(result, indent=2))
    if name == "list_family":
        return _text_result(json.dumps(FAMILY, indent=2))
    if name in ("swarm_list", "swarm_claim", "swarm_complete"):
        ledger = _ledger(arguments)
        try:
            if name == "swarm_list":
                result = ledger.list_tasks(
                    status=arguments.get("status") or None)
                return _text_result(json.dumps(
                    {"ok": True, **result}, indent=2))
            scope = ("swarm:claim" if name == "swarm_claim"
                     else "swarm:complete")
            denied = _lease_gate(ledger, arguments, scope)
            if denied is not None:
                return denied
            if name == "swarm_claim":
                result = ledger.claim(
                    str(arguments.get("task_id", "")),
                    str(arguments.get("agent", "")),
                    model=arguments.get("model") or None)
            else:
                evidence = arguments.get("evidence") or []
                if not isinstance(evidence, list):
                    return _text_result(json.dumps({
                        "ok": False,
                        "error": "evidence must be an array of file "
                                 "paths or SHA-256 digests"},
                        indent=2), is_error=True)
                result = ledger.complete(
                    str(arguments.get("task_id", "")),
                    evidence=[str(e) for e in evidence],
                    spend_tokens=arguments.get("spend_tokens"),
                    spend_seconds=arguments.get("spend_seconds"),
                    note=arguments.get("note") or None)
            return _text_result(json.dumps(
                {"ok": True, **result}, indent=2))
        except SwarmError as exc:
            return _swarm_error(exc)
    return None  # unknown tool -> JSON-RPC error


def _server_info():
    return {"name": "rattle-mcp", "version": __version__}


def handle(request):
    """Handle one JSON-RPC request dict; return response dict or None
    for notifications (no id)."""
    method = request.get("method")
    req_id = request.get("id")
    params = request.get("params") or {}
    if not isinstance(params, dict):
        params = {}
    meta = params.get("_meta") or {}
    if not isinstance(meta, dict):
        meta = {}
    # New-style requests self-describe via _meta; discover is new-only.
    meta_version = meta.get(META_PROTOCOL_VERSION)
    new_style = method == "server/discover" or meta_version is not None

    def result(value):
        return {"jsonrpc": "2.0", "id": req_id, "result": value}

    def error(code, message, data=None):
        err = {"code": code, "message": message}
        if data is not None:
            err["data"] = data
        return {"jsonrpc": "2.0", "id": req_id, "error": err}

    if req_id is None:
        return None  # notification, e.g. notifications/initialized

    if new_style and meta_version is not None \
            and meta_version != CURRENT_PROTOCOL_VERSION:
        return error(
            -32602,
            f"Unsupported protocol version: {meta_version}. "
            f"This server speaks {CURRENT_PROTOCOL_VERSION} stateless "
            f"(server/discover, per-request _meta) and legacy "
            f"{PROTOCOL_VERSION} (initialize handshake).",
            data={"supportedVersions": SUPPORTED_PROTOCOL_VERSIONS})
    caps = meta.get(META_CLIENT_CAPABILITIES)
    if caps is not None and not isinstance(caps, dict):
        return error(-32602, f"{META_CLIENT_CAPABILITIES} must be an object.")

    def decorate(value, cacheable=False):
        """Add current-revision result fields; legacy stays untouched."""
        if not new_style:
            return value
        value = {"resultType": "complete", **value,
                 "serverInfo": _server_info()}
        if cacheable:
            value["ttlMs"] = CACHE_TTL_MS
            value["cacheScope"] = CACHE_SCOPE
        return value

    if method == "server/discover":
        return result(decorate({
            "protocolVersion": CURRENT_PROTOCOL_VERSION,
            "supportedVersions": SUPPORTED_PROTOCOL_VERSIONS,
            "capabilities": {"tools": {}},
            "instructions": (
                "Contract-first tools for Rattle: get_contract_template, "
                "check_contract, brief_agent, list_family, slice_contract, "
                "edit_contract, and async swarm tasks swarm_list, "
                "swarm_claim, swarm_complete (claim/complete need a "
                "capability lease token granting swarm:claim / "
                "swarm:complete). Stateless: "
                "send _meta with "
                f"{META_PROTOCOL_VERSION}={CURRENT_PROTOCOL_VERSION} "
                "on every request; no initialize handshake."),
        }, cacheable=True))
    if method == "initialize":
        requested = params.get("protocolVersion", PROTOCOL_VERSION)
        if requested not in SUPPORTED_PROTOCOL_VERSIONS:
            return error(
                -32602,
                f"Unsupported protocol version: {requested}. "
                f"Legacy clients use {PROTOCOL_VERSION}; current "
                f"clients skip initialize and use server/discover "
                f"with {CURRENT_PROTOCOL_VERSION} in _meta.",
                data={"supportedVersions": SUPPORTED_PROTOCOL_VERSIONS})
        return result({
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": _server_info(),
        })
    if method == "ping":
        if new_style:
            return error(
                -32601,
                f"ping was removed in {CURRENT_PROTOCOL_VERSION}; "
                "use server/discover instead.")
        return result({})
    if method == "tools/list":
        return result(decorate({"tools": TOOLS}, cacheable=True))
    if method == "tools/call":
        outcome = call_tool(params.get("name"), params.get("arguments"))
        if outcome is None:
            return error(-32602, f"Unknown tool: {params.get('name')}")
        return result(decorate(outcome))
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
