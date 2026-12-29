"""Unit and integration tests for vdr.middleware.guard."""

from __future__ import annotations

import asyncio
import shutil
import unittest
from pathlib import Path

from examples.finance_refunds.rules import build_python_engine
from vdr.core import Action, Decision, Fact, StateSnapshot, VDRRuntime, Verdict
from vdr.middleware import GuardViolationError
from vdr.policies import DatalogPolicyEngine, PrologPolicyEngine

EXAMPLE_DIR = Path(__file__).resolve().parent.parent / "examples" / "finance_refunds"


def _finance_state_provider(_action: Action) -> StateSnapshot:
    return StateSnapshot(
        values={"kyc_verified": True, "fraud_flag": False},
        facts=(
            Fact("has_role", ("alice", "manager")),
            Fact("has_role", ("bob", "support_agent")),
        ),
    )


@unittest.skipUnless(
    shutil.which("swipl") and shutil.which("souffle"),
    "requires SWI-Prolog (swipl) and Souffle binaries for triple-engine parity",
)
class TestGuardMiddleware(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.runtime = VDRRuntime(
            engines=[
                build_python_engine(),
                PrologPolicyEngine(EXAMPLE_DIR / "rules.pl"),
                DatalogPolicyEngine(EXAMPLE_DIR / "rules.dl"),
            ],
            state_provider=_finance_state_provider,
            require_parity=True,
        )

    def test_sync_guard_allows_valid_call(self) -> None:
        executed: list[tuple[str, float]] = []

        @self.runtime.guard(action_name="issue_refund", on_block="raise")
        def issue_refund(order_id: str, amount: float, approved_by: str | None = None) -> str:
            executed.append((order_id, amount))
            return f"REFUNDED:{order_id}:{amount}"

        result = issue_refund("ord_1", 50)
        self.assertEqual(result, "REFUNDED:ord_1:50")
        self.assertEqual(executed, [("ord_1", 50)])

    def test_sync_guard_raises_and_blocks_execution(self) -> None:
        executed = False

        @self.runtime.guard(action_name="issue_refund", on_block="raise")
        def issue_refund(order_id: str, amount: float, approved_by: str | None = None) -> str:
            nonlocal executed
            executed = True
            return "SHOULD_NOT_RUN"

        with self.assertRaises(GuardViolationError) as ctx:
            issue_refund("ord_2", 250)

        self.assertFalse(executed)
        self.assertEqual(ctx.exception.decision.verdict, Verdict.REJECT)
        self.assertIn("APPROVAL_REQUIRED", str(ctx.exception))

    def test_sync_guard_feedback_mode_returns_provenance(self) -> None:
        executed = False

        @self.runtime.guard(action_name="issue_refund", on_block="feedback")
        def issue_refund(order_id: str, amount: float, approved_by: str | None = None) -> str:
            nonlocal executed
            executed = True
            return "SHOULD_NOT_RUN"

        feedback = issue_refund("ord_3", 250, approved_by="bob")
        self.assertFalse(executed)
        self.assertIn("BLOCKED (REJECT):", feedback)
        self.assertIn("INVALID_APPROVER", feedback)
        self.assertIn("Fix:", feedback)

    def test_async_guard_pass_and_block(self) -> None:
        calls: list[str] = []

        @self.runtime.guard(action_name="issue_refund", on_block="feedback")
        async def issue_refund_async(
            order_id: str, amount: float, approved_by: str | None = None
        ) -> str:
            calls.append(order_id)
            return f"ASYNC_REFUNDED:{order_id}"

        blocked = asyncio.run(issue_refund_async("ord_4", 300))
        self.assertIn("BLOCKED (REJECT):", blocked)
        self.assertEqual(calls, [])

        allowed = asyncio.run(issue_refund_async("ord_4", 300, approved_by="alice"))
        self.assertEqual(allowed, "ASYNC_REFUNDED:ord_4")
        self.assertEqual(calls, ["ord_4"])

    def test_audit_callback_receives_action_and_decision(self) -> None:
        audit_log: list[tuple[str, Verdict]] = []

        def record(action: Action, decision: Decision) -> None:
            audit_log.append((action.name, decision.verdict))

        @self.runtime.guard(
            action_name="issue_refund",
            on_block="feedback",
            on_decision=record,
        )
        def issue_refund(order_id: str, amount: float, approved_by: str | None = None) -> str:
            return "OK"

        issue_refund("ord_5", 250)
        issue_refund("ord_5", 250, approved_by="alice")

        self.assertEqual(
            audit_log,
            [
                ("issue_refund", Verdict.REJECT),
                ("issue_refund", Verdict.PASS),
            ],
        )


if __name__ == "__main__":
    unittest.main()
