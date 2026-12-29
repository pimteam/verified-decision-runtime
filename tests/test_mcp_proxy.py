"""Unit and end-to-end subprocess tests for vdr.mcp stdio proxy."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from vdr.mcp import MCPStdioProxy, load_proxy_from_config, load_runtime_from_config

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_DIR = REPO_ROOT / "examples" / "finance_refunds"
CONFIG_PATH = EXAMPLE_DIR / "mcp_policy.json"
MOCK_SERVER_PATH = EXAMPLE_DIR / "mock_mcp_server.py"

HAS_SYMBOLIC_ENGINES = (
    shutil.which("swipl") is not None and shutil.which("souffle") is not None
)


@unittest.skipUnless(
    HAS_SYMBOLIC_ENGINES,
    "Requires both swipl and souffle binaries in PATH.",
)
class TestMCPStdioProxy(unittest.TestCase):
    def test_config_loads_triple_parity_runtime(self) -> None:
        runtime = load_runtime_from_config(CONFIG_PATH)
        proxy = MCPStdioProxy(runtime=runtime, upstream_cmd=[sys.executable, str(MOCK_SERVER_PATH)])

        # Non-tool messages pass straight through
        self.assertIsNone(proxy.intercept_client_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}))

        # Blocked call returns MCP isError=True response with provenance
        blocked = proxy.intercept_client_message(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "issue_refund", "arguments": {"order_id": "ORD-1", "amount": 250}},
            }
        )
        self.assertIsNotNone(blocked)
        assert blocked is not None
        self.assertEqual(blocked["id"], 2)
        self.assertTrue(blocked["result"]["isError"])
        text = blocked["result"]["content"][0]["text"]
        self.assertIn("BLOCKED (REJECT):", text)
        self.assertIn("APPROVAL_REQUIRED", text)

    def test_end_to_end_proxy_blocks_unsafe_and_forwards_safe_calls(self) -> None:
        with tempfile.TemporaryDirectory(prefix="vdr_mcp_test_") as tmp_dir:
            log_file = Path(tmp_dir) / "upstream_calls.jsonl"

            cmd = [
                sys.executable,
                "-m",
                "vdr.mcp.proxy",
                "--config",
                str(CONFIG_PATH),
                "--",
                sys.executable,
                str(MOCK_SERVER_PATH),
                "--log-file",
                str(log_file),
            ]

            requests = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                # Unsafe call 1: over limit without approver -> BLOCKED before upstream
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "issue_refund",
                        "arguments": {"order_id": "ORD-100", "amount": 250},
                    },
                },
                # Unsafe call 2: non-manager approver -> BLOCKED before upstream
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "issue_refund",
                        "arguments": {
                            "order_id": "ORD-100",
                            "amount": 250,
                            "approved_by": "bob",
                        },
                    },
                },
                # Safe call 3: manager approver -> FORWARDED to upstream
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {
                        "name": "issue_refund",
                        "arguments": {
                            "order_id": "ORD-100",
                            "amount": 250,
                            "approved_by": "alice",
                        },
                    },
                },
            ]

            payload = "\n".join(json.dumps(r) for r in requests) + "\n"
            proc = subprocess.run(
                cmd,
                input=payload,
                capture_output=True,
                text=True,
                timeout=20.0,
                cwd=str(REPO_ROOT),
                check=False,
            )

            self.assertEqual(proc.returncode, 0, f"Proxy failed: {proc.stderr}")
            responses = {
                msg["id"]: msg
                for msg in (json.loads(line) for line in proc.stdout.splitlines() if line.strip())
            }

            # 1. initialize & tools/list passed through
            self.assertEqual(responses[1]["result"]["serverInfo"]["name"], "mock-finance-mcp")
            self.assertEqual(responses[2]["result"]["tools"][0]["name"], "issue_refund")

            # 2. Unsafe calls blocked with exact provenance
            self.assertTrue(responses[3]["result"]["isError"])
            self.assertIn("APPROVAL_REQUIRED", responses[3]["result"]["content"][0]["text"])

            self.assertTrue(responses[4]["result"]["isError"])
            self.assertIn("INVALID_APPROVER", responses[4]["result"]["content"][0]["text"])

            # 3. Safe call reached upstream and succeeded
            self.assertFalse(responses[5]["result"]["isError"])
            self.assertIn("UPSTREAM_EXECUTED", responses[5]["result"]["content"][0]["text"])

            # 4. Proof that upstream NEVER received the two blocked calls
            executed = [
                json.loads(line)
                for line in log_file.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertEqual(len(executed), 1)
            self.assertEqual(executed[0]["arguments"]["approved_by"], "alice")


class TestMCPProxyHardening(unittest.TestCase):
    """Fail-closed hardening; runs without swipl/souffle (no engine invoked)."""

    def test_tools_call_without_name_blocked_unknown(self) -> None:
        proxy = load_proxy_from_config(
            CONFIG_PATH, [sys.executable, str(MOCK_SERVER_PATH)]
        )
        for params in ({}, {"name": ""}, {"name": 42}, {"arguments": {}}):
            blocked = proxy.intercept_client_message(
                {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": params}
            )
            self.assertIsNotNone(blocked)
            assert blocked is not None
            self.assertTrue(blocked["result"]["isError"])
            text = blocked["result"]["content"][0]["text"]
            self.assertIn("BLOCKED (UNKNOWN):", text)
            self.assertIn("INVALID_TOOL_CALL", text)

    def test_uncovered_tool_blocked_and_never_reaches_upstream(self) -> None:
        with tempfile.TemporaryDirectory(prefix="vdr_mcp_hardening_") as tmp_dir:
            tmp = Path(tmp_dir)
            log_file = tmp / "upstream_calls.jsonl"
            config = tmp / "policy.json"
            config.write_text(json.dumps({
                "covered_tools": ["issue_refund"],
                "unlisted_tools": "block",
                "engines": [{
                    "type": "python",
                    "factory": "examples.finance_refunds.rules:build_python_engine",
                }],
                "state": {
                    "values": {"kyc_verified": True, "fraud_flag": False},
                    "facts": [["has_role", ["alice", "manager"]]],
                },
            }), encoding="utf-8")
            cmd = [
                sys.executable, "-m", "vdr.mcp.proxy",
                "--config", str(config), "--",
                sys.executable, str(MOCK_SERVER_PATH),
                "--log-file", str(log_file),
            ]
            payload = json.dumps({
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "delete_database", "arguments": {}},
            }) + "\n"
            proc = subprocess.run(
                cmd, input=payload, capture_output=True, text=True,
                timeout=20.0, cwd=str(REPO_ROOT), check=False,
            )
            self.assertEqual(proc.returncode, 0, f"Proxy failed: {proc.stderr}")
            response = json.loads(proc.stdout.strip())
            self.assertTrue(response["result"]["isError"])
            text = response["result"]["content"][0]["text"]
            self.assertIn("BLOCKED (UNKNOWN):", text)
            self.assertIn("UNCOVERED_TOOL", text)
            self.assertFalse(log_file.exists() and log_file.read_text().strip())


if __name__ == "__main__":
    unittest.main()
