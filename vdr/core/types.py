"""Core domain-agnostic data types for Verified Decision Runtime (VDR)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class Verdict(str, Enum):
    """Three-valued verification verdict."""

    PASS = "PASS"
    REJECT = "REJECT"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True)
class Fact:
    """Relational fact used by symbolic engines (e.g., Fact('depends_on', ('a', 'b')))."""

    predicate: str
    args: tuple[Any, ...]


@dataclass(frozen=True)
class Action:
    """Domain-agnostic representation of a proposed tool call or plan step."""

    name: str
    params: dict[str, Any] = field(default_factory=dict)
    context: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class StateSnapshot:
    """Normalized point-in-time world state passed to policy engines.

    Supports both key-value state (`values`) and relational tuples (`facts`).
    Any `None` value in `values` is treated as explicitly unknown.
    """

    values: dict[str, Any] = field(default_factory=dict)
    facts: tuple[Fact, ...] = ()

    @classmethod
    def from_raw(cls, raw: StateSnapshot | dict[str, Any] | None) -> StateSnapshot:
        """Normalize a plain dict, StateSnapshot, or None into a StateSnapshot."""
        if raw is None:
            return cls()
        if isinstance(raw, cls):
            return raw
        if isinstance(raw, dict):
            return cls(values=dict(raw))
        raise TypeError(
            f"Unsupported state type: {type(raw).__name__}. "
            "Expected StateSnapshot, dict, or None."
        )


@dataclass(frozen=True)
class Provenance:
    """Exact logical trace explaining why an action was rejected or unknown."""

    rule_id: str
    reason: str
    chain: tuple[str, ...] = ()
    fix_hint: str | None = None


@dataclass(frozen=True)
class Decision:
    """Result returned by a policy engine or the VDR runtime."""

    verdict: Verdict
    provenance: tuple[Provenance, ...] = ()
    engine: str = "python"

    @property
    def is_allowed(self) -> bool:
        """Return True only on explicit PASS (fail-closed on REJECT and UNKNOWN)."""
        return self.verdict == Verdict.PASS

    def to_agent_feedback(self) -> str:
        """Render concise, actionable provenance for LLM self-correction."""
        if self.verdict == Verdict.PASS:
            return "ALLOWED"

        lines = [f"BLOCKED ({self.verdict.value}):"]
        if not self.provenance:
            lines.append("- [NO_PROVENANCE] Action blocked without additional details.")
            return "\n".join(lines)

        for item in self.provenance:
            chain_str = f" | Trace: {' -> '.join(item.chain)}" if item.chain else ""
            hint_str = f" | Fix: {item.fix_hint}" if item.fix_hint else ""
            lines.append(f"- [{item.rule_id}] {item.reason}{chain_str}{hint_str}")
        return "\n".join(lines)
