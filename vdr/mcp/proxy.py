"""Stdio JSON-RPC 2.0 proxy that enforces VDR policies on MCP tools/call requests."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import threading
from collections.abc import Sequence
from typing import Any, TextIO

from vdr.core import Action, Decision, Provenance, VDRRuntime, Verdict
from vdr.mcp.config import load_proxy_from_config


def build_blocked_response(request_id: Any, decision: Decision) -> dict[str, Any]:
    """Build a valid MCP tool-call error response containing VDR provenance."""
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "result": {
            "content": [
                {
                    "type": "text",
                    "text": decision.to_agent_feedback(),
                }
            ],
            "isError": True,
        },
    }


class MCPStdioProxy:
    """Transparent stdio proxy sitting between an MCP client and an upstream MCP server."""

    def __init__(
        self,
        runtime: VDRRuntime,
        upstream_cmd: Sequence[str],
        *,
        audit_stream: TextIO | None = None,
        covered_tools: set[str] | None = None,
        unlisted_tools: str = "block",
    ) -> None:
        if not upstream_cmd:
            raise ValueError("upstream_cmd must contain at least the server executable.")
        if unlisted_tools not in ("block", "allow"):
            raise ValueError(
                f"Unsupported unlisted_tools mode {unlisted_tools!r}. Use 'block' or 'allow'."
            )
        self.runtime = runtime
        self.upstream_cmd = list(upstream_cmd)
        self.audit_stream = audit_stream
        self.covered_tools = covered_tools
        self.unlisted_tools = unlisted_tools

    def _audit(self, message: str) -> None:
        if self.audit_stream is not None:
            self.audit_stream.write(f"[vdr-mcp] {message}\n")
            self.audit_stream.flush()

    def _blocked(self, message: dict[str, Any], decision: Decision) -> dict[str, Any]:
        # Notifications have no id and expect no JSON-RPC response.
        if "id" not in message:
            return {}
        return build_blocked_response(message["id"], decision)

    def intercept_client_message(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """Verify `tools/call` requests before forwarding to upstream.

        Returns a JSON-RPC response dict if the call is blocked, or None if the
        message is allowed to pass through to the upstream MCP server.
        """
        if message.get("method") != "tools/call":
            return None

        params = message.get("params") or {}
        if not isinstance(params, dict):
            params = {}
        tool_name = params.get("name")
        arguments = params.get("arguments") or {}

        if not isinstance(tool_name, str) or not tool_name.strip():
            decision = Decision(
                verdict=Verdict.UNKNOWN,
                provenance=(
                    Provenance(
                        rule_id="INVALID_TOOL_CALL",
                        reason="MCP tools/call is missing a valid tool name.",
                        fix_hint="Provide a non-empty string for params.name.",
                    ),
                ),
                engine="mcp-proxy",
            )
            self._audit(f"tool=<invalid> verdict={decision.verdict.value} engine={decision.engine}")
            return self._blocked(message, decision)
        if not isinstance(arguments, dict):
            arguments = {}

        if self.covered_tools is not None and tool_name not in self.covered_tools:
            if self.unlisted_tools == "allow":
                return None
            decision = Decision(
                verdict=Verdict.UNKNOWN,
                provenance=(
                    Provenance(
                        rule_id="UNCOVERED_TOOL",
                        reason=f"Tool {tool_name!r} is not covered by the VDR policy config.",
                        fix_hint=(
                            "Add policy rules for this tool or explicitly allow it "
                            "in the MCP config."
                        ),
                    ),
                ),
                engine="mcp-proxy",
            )
            self._audit(
                f"tool={tool_name} verdict={decision.verdict.value} engine={decision.engine}"
            )
            return self._blocked(message, decision)

        action = Action(
            name=tool_name,
            params=arguments,
            context={"transport": "mcp", "request_id": message.get("id")},
        )
        decision = self.runtime.verify(action)
        self._audit(
            f"tool={tool_name} verdict={decision.verdict.value} engine={decision.engine}"
        )

        if decision.is_allowed:
            return None
        return self._blocked(message, decision)

    def run(
        self,
        client_in: TextIO = sys.stdin,
        client_out: TextIO = sys.stdout,
    ) -> int:
        """Start the upstream server and relay JSON-RPC messages until EOF."""
        proc = subprocess.Popen(
            self.upstream_cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=sys.stderr,
            text=True,
            bufsize=1,
        )
        assert proc.stdin is not None
        assert proc.stdout is not None

        write_lock = threading.Lock()

        def write_to_client(line: str) -> None:
            with write_lock:
                client_out.write(line)
                if not line.endswith("\n"):
                    client_out.write("\n")
                client_out.flush()

        def relay_upstream_to_client() -> None:
            assert proc.stdout is not None
            for line in proc.stdout:
                write_to_client(line)

        reader_thread = threading.Thread(
            target=relay_upstream_to_client,
            name="vdr-mcp-upstream-reader",
            daemon=True,
        )
        reader_thread.start()

        try:
            for raw_line in client_in:
                stripped = raw_line.strip()
                if not stripped:
                    continue

                try:
                    message = json.loads(stripped)
                except json.JSONDecodeError:
                    # Forward unparseable lines unchanged so upstream can report protocol errors.
                    proc.stdin.write(raw_line)
                    proc.stdin.flush()
                    continue

                if isinstance(message, dict):
                    blocked = self.intercept_client_message(message)
                    if blocked is not None:
                        if blocked:
                            write_to_client(json.dumps(blocked))
                        continue

                proc.stdin.write(raw_line)
                proc.stdin.flush()
        finally:
            try:
                proc.stdin.close()
            except OSError:
                pass
            reader_thread.join(timeout=5.0)
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5.0)
                except subprocess.TimeoutExpired:
                    proc.kill()

        return proc.returncode if proc.returncode is not None else 0


def run_mcp_proxy_cli(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for `vdr mcp-proxy` and `python -m vdr.mcp.proxy`."""
    parser = argparse.ArgumentParser(
        prog="vdr mcp-proxy",
        description="Run VDR as a pre-execution safety proxy in front of an MCP stdio server.",
    )
    parser.add_argument(
        "--config",
        required=True,
        help="Path to the VDR JSON policy configuration file.",
    )
    parser.add_argument(
        "--audit",
        action="store_true",
        help="Write verdict audit logs to stderr.",
    )
    parser.add_argument(
        "upstream",
        nargs=argparse.REMAINDER,
        help="Upstream MCP server command (pass after '--').",
    )
    args = parser.parse_args(argv)

    upstream_cmd = list(args.upstream)
    if upstream_cmd and upstream_cmd[0] == "--":
        upstream_cmd = upstream_cmd[1:]
    if not upstream_cmd:
        parser.error("Missing upstream MCP server command. Pass it after '--'.")

    proxy = load_proxy_from_config(
        args.config,
        upstream_cmd,
        audit_stream=sys.stderr if args.audit else None,
    )
    return proxy.run()


if __name__ == "__main__":
    raise SystemExit(run_mcp_proxy_cli())
