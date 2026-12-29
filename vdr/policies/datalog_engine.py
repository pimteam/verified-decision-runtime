"""Domain-agnostic Souffle Datalog policy engine."""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from vdr.core.serializer import to_datalog_tables
from vdr.core.types import Action, Decision, Provenance, StateSnapshot, Verdict

_INPUT_DECL_RE = re.compile(r"^\s*\.input\s+([a-z][a-z0-9_]*)", re.MULTILINE)


def _parse_chain(raw: str) -> tuple[str, ...]:
    if not raw.strip():
        return ()
    return tuple(part.strip() for part in raw.split("->") if part.strip())


class DatalogPolicyEngine:
    """Evaluates an Action using Souffle Datalog and a user-supplied .dl policy file."""

    name = "datalog"

    def __init__(
        self,
        rules_path: str | Path,
        souffle_bin: str = "souffle",
        timeout_seconds: float = 15.0,
    ) -> None:
        self.rules_path = Path(rules_path).resolve()
        if not self.rules_path.is_file():
            raise FileNotFoundError(f"Datalog policy file not found: {self.rules_path}")
        self.souffle_bin = souffle_bin
        self.timeout_seconds = timeout_seconds

        rules_text = self.rules_path.read_text(encoding="utf-8")
        self._declared_inputs = set(_INPUT_DECL_RE.findall(rules_text))

    def evaluate(self, action: Action, state: StateSnapshot) -> Decision:
        if shutil.which(self.souffle_bin) is None:
            raise RuntimeError(f"Souffle binary not found in PATH: {self.souffle_bin}")

        tables = to_datalog_tables(action, state)
        for rel in self._declared_inputs:
            tables.setdefault(rel, [])

        with tempfile.TemporaryDirectory(prefix="vdr_dl_") as tmp_dir:
            fact_dir = Path(tmp_dir) / "facts"
            out_dir = Path(tmp_dir) / "out"
            fact_dir.mkdir()
            out_dir.mkdir()

            for rel_name, rows in tables.items():
                content = "\n".join("\t".join(row) for row in rows)
                if content:
                    content += "\n"
                (fact_dir / f"{rel_name}.facts").write_text(content, encoding="utf-8")

            cmd = [
                self.souffle_bin,
                "-F",
                str(fact_dir),
                "-D",
                str(out_dir),
                str(self.rules_path),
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
                    f"Souffle evaluation failed (exit {proc.returncode}): {proc.stderr.strip()}"
                )

            violations = self._read_violations(out_dir / "violation.csv")
            unknowns = self._read_unknowns(out_dir / "unknown_reason.csv")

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

    @staticmethod
    def _read_violations(csv_path: Path) -> list[Provenance]:
        if not csv_path.is_file():
            return []
        results: list[Provenance] = []
        for line in csv_path.read_text(encoding="utf-8").splitlines():
            if not line:
                continue
            parts = line.rstrip("\r\n").split("\t")
            if len(parts) == 4:
                rule_id, reason, chain_raw, hint = parts
                results.append(
                    Provenance(
                        rule_id=rule_id,
                        reason=reason,
                        chain=_parse_chain(chain_raw),
                        fix_hint=hint or None,
                    )
                )
        return sorted(results, key=lambda p: (p.rule_id, p.reason))

    @staticmethod
    def _read_unknowns(csv_path: Path) -> list[Provenance]:
        if not csv_path.is_file():
            return []
        results: list[Provenance] = []
        for line in csv_path.read_text(encoding="utf-8").splitlines():
            if not line:
                continue
            parts = line.rstrip("\r\n").split("\t")
            if len(parts) == 3:
                rule_id, reason, hint = parts
                results.append(
                    Provenance(
                        rule_id=rule_id,
                        reason=reason,
                        fix_hint=hint or None,
                    )
                )
        return sorted(results, key=lambda p: (p.rule_id, p.reason))
