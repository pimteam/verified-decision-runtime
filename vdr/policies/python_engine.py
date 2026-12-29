"""Domain-agnostic Python policy engine."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from vdr.core.types import Action, Decision, Provenance, StateSnapshot, Verdict

RuleFn = Callable[[Action, StateSnapshot], Provenance | Sequence[Provenance] | None]


def _normalize_results(
    result: Provenance | Sequence[Provenance] | None,
) -> list[Provenance]:
    if result is None:
        return []
    if isinstance(result, Provenance):
        return [result]
    return list(result)


class PythonPolicyEngine:
    """Evaluates an Action against Python violation and unknown-state rules."""

    name = "python"

    def __init__(
        self,
        violation_rules: Sequence[RuleFn] = (),
        unknown_rules: Sequence[RuleFn] = (),
    ) -> None:
        self._violation_rules: list[RuleFn] = list(violation_rules)
        self._unknown_rules: list[RuleFn] = list(unknown_rules)

    def violation_rule(self, fn: RuleFn) -> RuleFn:
        """Decorator to register a REJECT rule."""
        self._violation_rules.append(fn)
        return fn

    def unknown_rule(self, fn: RuleFn) -> RuleFn:
        """Decorator to register an UNKNOWN rule."""
        self._unknown_rules.append(fn)
        return fn

    def evaluate(self, action: Action, state: StateSnapshot) -> Decision:
        violations: list[Provenance] = []
        for rule in self._violation_rules:
            violations.extend(_normalize_results(rule(action, state)))

        if violations:
            return Decision(
                verdict=Verdict.REJECT,
                provenance=tuple(violations),
                engine=self.name,
            )

        unknowns: list[Provenance] = []
        for rule in self._unknown_rules:
            unknowns.extend(_normalize_results(rule(action, state)))

        if unknowns:
            return Decision(
                verdict=Verdict.UNKNOWN,
                provenance=tuple(unknowns),
                engine=self.name,
            )

        return Decision(verdict=Verdict.PASS, engine=self.name)
