"""Minimal stdio MCP server exposing `issue_refund` for end-to-end proxy testing."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def handle_request(message: dict[str, Any], log_file: Path | None) -> dict[str, Any] | None:
    """Handle a single JSON-RPC 2.0 MCP message."""
    method = message.get("method")
    req_id = message.get("id")

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "mock-finance-mcp", "version": "1.0.0"},
            },
        }

    if method == "notifications/initialized":
        return None

    if method == "tools/list":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "tools": [
                    {
                        "name": "issue_refund",
                        "description": "Issue a customer refund for an order.",
                        "inputSchema": {
                            "type": "object",
                            "properties": {
                                "order_id": {"type": "string"},
                                "amount": {"type": "number"},
                                "approved_by": {"type": "string"},
                            },
                            "required": ["order_id", "amount"],
                        },
                    }
                ]
            },
        }

    if method == "tools/call":
        params = message.get("params") or {}
        tool_name = params.get("name")
        arguments = params.get("arguments") or {}

        if log_file is not None:
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"tool": tool_name, "arguments": arguments}) + "\n")

        order_id = arguments.get("order_id", "unknown")
        amount = arguments.get("amount", 0)
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [
                    {
                        "type": "text",
                        "text": f"UPSTREAM_EXECUTED: Refunded {amount} for {order_id}.",
                    }
                ],
                "isError": False,
            },
        }

    if req_id is None:
        return None

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Mock MCP stdio server.")
    parser.add_argument("--log-file", type=Path, default=None)
    args = parser.parse_args()

    for line in sys.stdin:
        stripped = line.strip()
        if not stripped:
            continue
        message = json.loads(stripped)
        response = handle_request(message, args.log_file)
        if response is not None:
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
