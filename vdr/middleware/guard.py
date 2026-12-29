"""Pre-execution safety guard decorator for sync and async agent tools."""

from __future__ import annotations

import functools
import inspect
from collections.abc import Callable
from typing import Any, Literal, TypeVar

from vdr.core.types import Action, Decision

F = TypeVar("F", bound=Callable[..., Any])
OnBlockMode = Literal["raise", "feedback"]


class GuardViolationError(PermissionError):
    """Raised when VDR blocks a guarded call in `on_block='raise'` mode."""

    def __init__(self, action: Action, decision: Decision) -> None:
        self.action = action
        self.decision = decision
        super().__init__(decision.to_agent_feedback())


def _default_action_mapper(
    fn: Callable[..., Any],
    action_name: str | None,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
) -> Action:
    """Bind call arguments to the function signature and build an Action."""
    sig = inspect.signature(fn)
    bound = sig.bind(*args, **kwargs)
    bound.apply_defaults()
    params = dict(bound.arguments)
    # Drop conventional instance/class references when guarding methods.
    params.pop("self", None)
    params.pop("cls", None)
    return Action(name=action_name or fn.__name__, params=params)


def guard(
    runtime: Any,
    *,
    action_name: str | None = None,
    on_block: OnBlockMode = "raise",
    action_mapper: Callable[..., Action] | None = None,
    on_decision: Callable[[Action, Decision], None] | None = None,
) -> Callable[[F], F]:
    """Decorate a sync or async tool function with pre-execution VDR verification.

    Args:
        runtime: A `VDRRuntime` instance used to verify each call.
        action_name: Optional override for `Action.name` (defaults to `fn.__name__`).
        on_block: `"raise"` to raise `GuardViolationError`, or `"feedback"` to return
            `decision.to_agent_feedback()` without executing the wrapped function.
        action_mapper: Optional custom mapper `(*args, **kwargs) -> Action`.
        on_decision: Optional audit callback invoked with `(action, decision)` on every call.
    """
    if on_block not in ("raise", "feedback"):
        raise ValueError(f"Unsupported on_block mode: {on_block!r}. Use 'raise' or 'feedback'.")

    def decorator(fn: F) -> F:
        def _build_action(args: tuple[Any, ...], kwargs: dict[str, Any]) -> Action:
            if action_mapper is not None:
                return action_mapper(*args, **kwargs)
            return _default_action_mapper(fn, action_name, args, kwargs)

        def _handle_block(action: Action, decision: Decision) -> str:
            if on_block == "raise":
                raise GuardViolationError(action, decision)
            return decision.to_agent_feedback()

        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                action = _build_action(args, kwargs)
                decision = runtime.verify(action)
                if on_decision is not None:
                    on_decision(action, decision)
                if not decision.is_allowed:
                    return _handle_block(action, decision)
                return await fn(*args, **kwargs)

            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(fn)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            action = _build_action(args, kwargs)
            decision = runtime.verify(action)
            if on_decision is not None:
                on_decision(action, decision)
            if not decision.is_allowed:
                return _handle_block(action, decision)
            return fn(*args, **kwargs)

        return sync_wrapper  # type: ignore[return-value]

    return decorator
