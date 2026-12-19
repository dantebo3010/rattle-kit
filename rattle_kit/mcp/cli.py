"""CLI wrapper so `rattle-kit mcp` serves, and --help/--json do not."""

from __future__ import annotations

import argparse
import json

from . import __version__
from .server import SUPPORTED_PROTOCOL_VERSIONS, TOOLS, serve


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="rattle-kit mcp",
        description=(
            "MCP server over stdio (JSON-RPC 2.0): contract templates, "
            "contract checking, and the contract-first brief for coding "
            "agents. Point your MCP client at `rattle-kit mcp`."
        ),
    )
    parser.add_argument(
        "--json", action="store_true",
        help="print server info as JSON and exit instead of serving",
    )
    args = parser.parse_args(argv)
    if args.json:
        print(json.dumps({
            "name": "rattle-mcp",
            "version": __version__,
            "transport": "stdio",
            "protocol": "JSON-RPC 2.0",
            "protocolVersions": SUPPORTED_PROTOCOL_VERSIONS,
            "tools": [tool["name"] for tool in TOOLS],
        }, indent=2))
        return 0
    serve()
    return 0
