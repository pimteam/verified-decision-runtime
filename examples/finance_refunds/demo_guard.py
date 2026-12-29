"""Runnable demo showing @runtime.guard with triple-engine parity and self-correction."""

from __future__ import annotations

from pathlib import Path

from examples.finance_refunds.rules import build_python_engine
from vdr.core import Action, Fact, StateSnapshot, VDRRuntime
from vdr.policies import DatalogPolicyEngine, PrologPolicyEngine

EXAMPLE_DIR = Path(__file__).resolve().parent


def load_crm_state(_action: Action) -> StateSnapshot:
    """Simulated CRM state provider."""
    return StateSnapshot(
        values={"kyc_verified": True, "fraud_flag": False},
        facts=(
            Fact("has_role", ("alice", "manager")),
            Fact("has_role", ("bob", "support_agent")),
        ),
    )


runtime = VDRRuntime(
    engines=[
        build_python_engine(),
        PrologPolicyEngine(EXAMPLE_DIR / "rules.pl"),
        DatalogPolicyEngine(EXAMPLE_DIR / "rules.dl"),
    ],
    state_provider=load_crm_state,
    require_parity=True,
)


@runtime.guard(action_name="issue_refund", on_block="feedback")
def issue_refund(order_id: str, amount: float, approved_by: str | None = None) -> str:
    """Protected payment gateway tool."""
    return f"SUCCESS: Refunded ${amount:.2f} for order {order_id} (approved_by={approved_by})."


def main() -> None:
    attempts = [
        ("Attempt 1 (no approver)", {"order_id": "ORD-1001", "amount": 250.0}),
        (
            "Attempt 2 (support agent approver)",
            {"order_id": "ORD-1001", "amount": 250.0, "approved_by": "bob"},
        ),
        (
            "Attempt 3 (manager approver)",
            {"order_id": "ORD-1001", "amount": 250.0, "approved_by": "alice"},
        ),
    ]

    for label, kwargs in attempts:
        print(f"=== {label} ===")
        print(issue_refund(**kwargs))
        print()


if __name__ == "__main__":
    main()
