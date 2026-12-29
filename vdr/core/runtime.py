"""Domain-agnostic VDR runtime orchestrator with optional multi-engine parity."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from vdr.core.protocols import CallableStateProvider, PolicyEngine, StateProvider
from vdr.core.types import Action, Decision, Provenance, StateSnapshot, Verdict

StateSource = StateProvider | Callable[[Action], StateSnapshot | dict[str, Any]] | None


class VDRRuntime:
    """Coordinates state loading, policy evaluation, and optional parity checks."""

    def __init__(
        self,
        engines: Sequence[PolicyEngine],
        state_provider: StateSource = None,
        require_parity: bool = False,
    ) -> None:
        if not engines:
            raise ValueError("VDRRuntime requires at least one PolicyEngine.")
        self._engines = tuple(engines)
        self._require_parity = require_parity

        if state_provider is None:
            self._state_provider: StateProvider | None = None
        elif isinstance(state_provider, StateProvider):
            self._state_provider = state_provider
        elif callable(state_provider):
            self._state_provider = CallableStateProvider(state_provider)
        else:
            raise TypeError(
                "state_provider must implement StateProvider, be callable, or be None."
            )

    def load_state(self, action: Action) -> StateSnapshot:
        """Fetch and normalize current world state for the given action."""
        if self._state_provider is None:
            return StateSnapshot()
        raw = self._state_provider.get_state(action)
        return StateSnapshot.from_raw(raw)

    def verify(self, action: Action, state: StateSnapshot | dict[str, Any] | None = None) -> Decision:
        """Verify an Action against the configured policy engine(s).

        If `state` is explicitly provided, it overrides `state_provider`.
        """
        snapshot = (
            StateSnapshot.from_raw(state)
            if state is not None
            else self.load_state(action)
        )

        if not self._require_parity or len(self._engines) == 1:
            return self._engines[0].evaluate(action, snapshot)

        decisions = [engine.evaluate(action, snapshot) for engine in self._engines]
        verdicts = {d.verdict for d in decisions}

        if len(verdicts) > 1:
            summary = ", ".join(f"{d.engine}={d.verdict.value}" for d in decisions)
            return Decision(
                verdict=Verdict.UNKNOWN,
                provenance=(
                    Provenance(
                        rule_id="PARITY_MISMATCH",
                        reason=f"Policy engines disagreed on verdict ({summary}).",
                        fix_hint="Resolve rule discrepancy across engines before retrying.",
                    ),
                ),
                engine="parity",
            )

        return decisions[0]

    def guard(
        self,
        *,
        action_name: str | None = None,
        on_block: str = "raise",
        action_mapper: Callable[..., Action] | None = None,
        on_decision: Callable[[Action, Decision], None] | None = None,
    ) -> Callable[[Any], Any]:
        """Return a decorator that guards a sync or async function using this runtime."""
        from vdr.middleware.guard import guard as guard_decorator

        return guard_decorator(
            self,
            action_name=action_name,
            on_block=on_block,  # type: ignore[arg-type]
            action_mapper=action_mapper,
            on_decision=on_decision,
        )
