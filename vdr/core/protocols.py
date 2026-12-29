"""Protocol interfaces for pluggable VDR state providers and policy engines."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol, runtime_checkable

from vdr.core.types import Action, Decision, StateSnapshot


@runtime_checkable
class StateProvider(Protocol):
    """Fetches the current world state (facts) before policy evaluation."""

    def get_state(self, action: Action) -> StateSnapshot | dict[str, Any]:
        ...


@runtime_checkable
class PolicyEngine(Protocol):
    """Evaluates an Action against a normalized StateSnapshot."""

    name: str

    def evaluate(self, action: Action, state: StateSnapshot) -> Decision:
        ...


class CallableStateProvider:
    """Wraps a plain function `(Action) -> dict | StateSnapshot` as a StateProvider."""

    def __init__(self, fn: Callable[[Action], StateSnapshot | dict[str, Any]]) -> None:
        self._fn = fn

    def get_state(self, action: Action) -> StateSnapshot | dict[str, Any]:
        return self._fn(action)
