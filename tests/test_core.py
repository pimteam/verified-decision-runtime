"""Unit tests for vdr.core types, serialization, and runtime orchestration."""

from __future__ import annotations

import unittest

from vdr.core import (
    Action,
    Decision,
    Fact,
    Provenance,
    StateSnapshot,
    VDRRuntime,
    Verdict,
    to_datalog_tables,
    to_prolog_facts,
)


class StubEngine:
    """Minimal PolicyEngine stub for unit tests."""

    def __init__(self, name: str, decision: Decision) -> None:
        self.name = name
        self._decision = decision

    def evaluate(self, action: Action, state: StateSnapshot) -> Decision:
        return self._decision


class TestCoreSerializer(unittest.TestCase):
    def test_prolog_serialization_preserves_missing_values(self) -> None:
        action = Action(
            name="issue_refund",
            params={"amount": 250, "approved_by": None},
        )
        state = StateSnapshot(
            values={"order_status": "paid", "kyc_verified": None},
            facts=(Fact("depends_on", ("nginx", "checkout_api")),),
        )

        prolog = to_prolog_facts(action, state)

        self.assertIn("action('issue_refund').", prolog)
        self.assertIn("action_param('amount', 250).", prolog)
        self.assertIn("missing_param('approved_by').", prolog)
        self.assertIn("state_fact('order_status', 'paid').", prolog)
        self.assertIn("missing_fact('kyc_verified').", prolog)
        self.assertIn("depends_on('nginx', 'checkout_api').", prolog)

    def test_datalog_serialization_tables(self) -> None:
        action = Action(name="delete_file", params={"path": "/etc/hosts", "force": True})
        state = StateSnapshot(
            values={"env": "prod", "backup_ok": None},
            facts=(Fact("protected_path", ("/etc/hosts",)),),
        )

        tables = to_datalog_tables(action, state)

        self.assertEqual(tables["action"], [("delete_file",)])
        self.assertIn(("force", "true"), tables["action_param"])
        self.assertEqual(tables["missing_fact"], [("backup_ok",)])
        self.assertEqual(tables["protected_path"], [("/etc/hosts",)])


class TestVDRRuntime(unittest.TestCase):
    def test_feedback_formatting_with_provenance(self) -> None:
        decision = Decision(
            verdict=Verdict.REJECT,
            provenance=(
                Provenance(
                    rule_id="REFUND_LIMIT",
                    reason="Refund exceeds manager approval threshold.",
                    chain=("order_123", "amount_500", "limit_100"),
                    fix_hint="Provide manager approval before retrying.",
                ),
            ),
            engine="python",
        )

        feedback = decision.to_agent_feedback()
        self.assertFalse(decision.is_allowed)
        self.assertIn("BLOCKED (REJECT):", feedback)
        self.assertIn("order_123 -> amount_500 -> limit_100", feedback)
        self.assertIn("Fix: Provide manager approval", feedback)

    def test_parity_mismatch_fails_closed_as_unknown(self) -> None:
        eng_a = StubEngine("python", Decision(verdict=Verdict.PASS, engine="python"))
        eng_b = StubEngine("prolog", Decision(verdict=Verdict.REJECT, engine="prolog"))

        runtime = VDRRuntime(
            engines=[eng_a, eng_b],
            state_provider=lambda _action: {"env": "prod"},
            require_parity=True,
        )
        decision = runtime.verify(Action(name="restart_service"))

        self.assertEqual(decision.verdict, Verdict.UNKNOWN)
        self.assertFalse(decision.is_allowed)
        self.assertEqual(decision.provenance[0].rule_id, "PARITY_MISMATCH")


if __name__ == "__main__":
    unittest.main()
