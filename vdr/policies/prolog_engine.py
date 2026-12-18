"""Domain-agnostic SWI-Prolog policy engine."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from vdr.core.serializer import to_prolog_facts
from vdr.core.types import Action, Decision, Provenance, StateSnapshot, Verdict

_BUILTIN_DYNAMICS = (
    ":- dynamic action/1, action_param/2, missing_param/1, "
    "state_fact/2, missing_fact/1, missing_relation/1.\n"
)

_DRIVER_GOAL = (
    "(current_predicate(violation/4) -> "
    "findall(v(R,M,C,H), violation(R,M,C,H), Vs), sort(Vs, SVs), "
    "forall(member(v(R,M,C,H), SVs), format('VIOLATION\\t~w\\t~w\\t~w\\t~w~n', [R,M,C,H])) "
    "; true), "
    "(current_predicate(unknown_reason/3) -> "
    "findall(u(R,M,H), unknown_reason(R,M,H), Us), sort(Us, SUs), "
    "forall(member(u(R,M,H), SUs), format('UNKNOWN\\t~w\\t~w\\t~w~n', [R,M,H])) "
    "; true)"
)


def _parse_chain(raw: str) -> tuple[str, ...]:
    if not raw.strip():
        return ()
    return tuple(part.strip() for part in raw.split("->") if part.strip())


def _custom_dynamics(state: StateSnapshot) -> str:
    """Emit dynamic declarations for all relational predicates present in state.facts."""
    predicates = sorted({(fact.predicate, len(fact.args)) for fact in state.facts})
    if not predicates:
        return ""
    decls = ", ".join(f"{name}/{arity}" for name, arity in predicates)
    return f":- dynamic {decls}.\n"


class PrologPolicyEngine:
    """Evaluates an Action using SWI-Prolog and a user-supplied .pl policy file."""

    name = "prolog"

    def __init__(
        self,
        rules_path: str | Path,
        swipl_bin: str = "swipl",
        timeout_seconds: float = 10.0,
    ) -> None:
        self.rules_path = Path(rules_path).resolve()
        if not self.rules_path.is_file():
            raise FileNotFoundError(f"Prolog policy file not found: {self.rules_path}")
        self.swipl_bin = swipl_bin
        self.timeout_seconds = timeout_seconds

    def evaluate(self, action: Action, state: StateSnapshot) -> Decision:
        if shutil.which(self.swipl_bin) is None:
            raise RuntimeError(f"SWI-Prolog binary not found in PATH: {self.swipl_bin}")

        rules_text = self.rules_path.read_text(encoding="utf-8")
        session_text = (
            _BUILTIN_DYNAMICS
            + _custom_dynamics(state)
            + to_prolog_facts(action, state)
            + "\n"
            + rules_text
            + "\n"
        )

        with tempfile.TemporaryDirectory(prefix="vdr_pl_") as tmp_dir:
            session_file = Path(tmp_dir) / "session.pl"
            session_file.write_text(session_text, encoding="utf-8")

            cmd = [
                self.swipl_bin,
                "-q",
                "-s",
                str(session_file),
                "-g",
                _DRIVER_GOAL,
                "-t",
                "halt",
            ]
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
            )

        if proc.returncode != 0:
            raise RuntimeError(
                f"SWI-Prolog evaluation failed (exit {proc.returncode}): {proc.stderr.strip()}"
            )

        violations: list[Provenance] = []
        unknowns: list[Provenance] = []

        for line in proc.stdout.splitlines():
            parts = line.rstrip("\r\n").split("\t")
            if parts[0] == "VIOLATION" and len(parts) == 5:
                _, rule_id, reason, chain_raw, hint = parts
                violations.append(
                    Provenance(
                        rule_id=rule_id,
                        reason=reason,
                        chain=_parse_chain(chain_raw),
                        fix_hint=hint or None,
                    )
                )
            elif parts[0] == "UNKNOWN" and len(parts) == 4:
                _, rule_id, reason, hint = parts
                unknowns.append(
                    Provenance(
                        rule_id=rule_id,
                        reason=reason,
                        fix_hint=hint or None,
                    )
                )

        if violations:
            return Decision(
                verdict=Verdict.REJECT,
                provenance=tuple(violations),
                engine=self.name,
            )
        if unknowns:
            return Decision(
                verdict=Verdict.UNKNOWN,
                provenance=tuple(unknowns),
                engine=self.name,
            )
        return Decision(verdict=Verdict.PASS, engine=self.name)
