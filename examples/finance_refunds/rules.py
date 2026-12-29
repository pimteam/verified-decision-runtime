"""Python policy rules for the finance refunds example domain."""

from __future__ import annotations

from vdr.core import Action, Provenance, StateSnapshot
from vdr.policies import PythonPolicyEngine


def build_python_engine() -> PythonPolicyEngine:
    """Create a PythonPolicyEngine with the finance refund rules."""
    engine = PythonPolicyEngine()

    @engine.unknown_rule
    def check_kyc_known(action: Action, state: StateSnapshot) -> Provenance | None:
        if action.name != "issue_refund":
            return None
        if state.values.get("kyc_verified") is None:
            return Provenance(
                rule_id="MISSING_KYC",
                reason="Customer KYC verification status is unknown.",
                fix_hint="Fetch customer KYC status before retrying.",
            )
        return None

    @engine.violation_rule
    def check_fraud_flag(action: Action, state: StateSnapshot) -> Provenance | None:
        if action.name != "issue_refund":
            return None
        fraud_val = state.values.get("fraud_flag")
        if fraud_val is True or str(fraud_val).lower() == "true":
            return Provenance(
                rule_id="FRAUD_FLAGGED",
                reason="Customer account is flagged for fraud.",
                chain=("issue_refund", "fraud_flag=true", "block"),
                fix_hint="Escalate to fraud team; do not issue refund.",
            )
        return None

    @engine.violation_rule
    def check_manager_approval(action: Action, state: StateSnapshot) -> Provenance | None:
        if action.name != "issue_refund":
            return None
        amount = action.params.get("amount")
        if not isinstance(amount, (int, float)) or amount <= 100:
            return None

        approver = action.params.get("approved_by")
        if not approver:
            return Provenance(
                rule_id="APPROVAL_REQUIRED",
                reason="Refunds over 100 require manager approval.",
                chain=("issue_refund", "amount>100", "no_approver"),
                fix_hint="Obtain manager approval and pass approved_by.",
            )

        is_manager = any(
            fact.predicate == "has_role" and fact.args == (approver, "manager")
            for fact in state.facts
        )
        if not is_manager:
            return Provenance(
                rule_id="INVALID_APPROVER",
                reason="Approver does not hold the manager role.",
                chain=("issue_refund", "approver", "not_manager"),
                fix_hint="Use an approver with the manager role.",
            )
        return None

    return engine

