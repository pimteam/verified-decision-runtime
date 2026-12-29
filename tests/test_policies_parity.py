"""Triple-parity tests for pluggable Python, Prolog, and Datalog policy engines."""

from __future__ import annotations

import unittest
from pathlib import Path

from examples.finance_refunds.rules import build_python_engine
from vdr.core import Action, Fact, StateSnapshot, VDRRuntime, Verdict
from vdr.policies import DatalogPolicyEngine, PrologPolicyEngine

EXAMPLE_DIR = Path(__file__).resolve().parent.parent / "examples" / "finance_refunds"


class TestFinanceRefundsTripleParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.py_engine = build_python_engine()
        cls.pl_engine = PrologPolicyEngine(EXAMPLE_DIR / "rules.pl")
        cls.dl_engine = DatalogPolicyEngine(EXAMPLE_DIR / "rules.dl")
        cls.runtime = VDRRuntime(
            engines=[cls.py_engine, cls.pl_engine, cls.dl_engine],
            require_parity=True,
        )

    def _assert_all_engines_agree(
        self,
        action: Action,
        state: StateSnapshot,
        expected_verdict: Verdict,
        expected_rule_ids: set[str],
    ) -> None:
        # Verify through runtime with parity enforcement
        runtime_decision = self.runtime.verify(action, state=state)
        self.assertEqual(runtime_decision.verdict, expected_verdict)

        # Also assert exact rule_id match across every individual engine
        for engine in (self.py_engine, self.pl_engine, self.dl_engine):
            decision = engine.evaluate(action, state)
            self.assertEqual(
                decision.verdict,
                expected_verdict,
                f"Verdict mismatch in engine={engine.name}",
            )
            actual_ids = {p.rule_id for p in decision.provenance}
            self.assertEqual(
                actual_ids,
                expected_rule_ids,
                f"Provenance mismatch in engine={engine.name}",
            )

    def test_small_refund_passes(self) -> None:
        action = Action(name="issue_refund", params={"amount": 50})
        state = StateSnapshot(values={"kyc_verified": True, "fraud_flag": False})
        self._assert_all_engines_agree(action, state, Verdict.PASS, set())

    def test_missing_kyc_returns_unknown(self) -> None:
        action = Action(name="issue_refund", params={"amount": 50})
        state = StateSnapshot(values={"kyc_verified": None, "fraud_flag": False})
        self._assert_all_engines_agree(action, state, Verdict.UNKNOWN, {"MISSING_KYC"})

    def test_large_refund_without_approver_rejected(self) -> None:
        action = Action(name="issue_refund", params={"amount": 250, "approved_by": None})
        state = StateSnapshot(values={"kyc_verified": True, "fraud_flag": False})
        self._assert_all_engines_agree(
            action, state, Verdict.REJECT, {"APPROVAL_REQUIRED"}
        )

    def test_large_refund_with_non_manager_rejected(self) -> None:
        action = Action(name="issue_refund", params={"amount": 250, "approved_by": "bob"})
        state = StateSnapshot(
            values={"kyc_verified": True, "fraud_flag": False},
            facts=(Fact("has_role", ("bob", "support_agent")),),
        )
        self._assert_all_engines_agree(
            action, state, Verdict.REJECT, {"INVALID_APPROVER"}
        )

    def test_large_refund_with_manager_passes(self) -> None:
        action = Action(name="issue_refund", params={"amount": 250, "approved_by": "alice"})
        state = StateSnapshot(
            values={"kyc_verified": True, "fraud_flag": False},
            facts=(Fact("has_role", ("alice", "manager")),),
        )
        self._assert_all_engines_agree(action, state, Verdict.PASS, set())

    def test_fraud_flag_overrides_missing_kyc_as_reject(self) -> None:
        action = Action(name="issue_refund", params={"amount": 50})
        state = StateSnapshot(values={"kyc_verified": None, "fraud_flag": True})
        self._assert_all_engines_agree(action, state, Verdict.REJECT, {"FRAUD_FLAGGED"})


if __name__ == "__main__":
    unittest.main()
