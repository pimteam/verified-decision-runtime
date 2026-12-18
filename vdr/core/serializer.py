"""Domain-agnostic serialization of Action and StateSnapshot to Prolog and Datalog."""

from __future__ import annotations

import re
from typing import Any

from vdr.core.types import Action, StateSnapshot

_PREDICATE_RE = re.compile(r"^[a-z][a-z0-9_]*$")


def _validate_predicate(name: str) -> str:
    """Ensure predicate names are safe lowercase identifiers."""
    if not _PREDICATE_RE.match(name):
        raise ValueError(
            f"Invalid predicate name {name!r}. "
            "Use lowercase ASCII letters, digits, and underscores starting with a letter."
        )
    return name


def format_prolog_term(value: Any) -> str:
    """Format a Python scalar as a safe SWI-Prolog term."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    text = str(value).replace("\\", "\\\\").replace("'", "\\'")
    return f"'{text}'"


def to_prolog_facts(action: Action, state: StateSnapshot) -> str:
    """Render an Action and StateSnapshot as SWI-Prolog fact clauses.

    Null values are emitted as `missing_param/1` or `missing_fact/1` so rules
    can enforce three-valued UNKNOWN semantics without silent defaults.
    """
    lines: list[str] = [f"action({format_prolog_term(action.name)})."]

    for key in sorted(action.params):
        val = action.params[key]
        if val is None:
            lines.append(f"missing_param({format_prolog_term(key)}).")
        else:
            lines.append(
                f"action_param({format_prolog_term(key)}, {format_prolog_term(val)})."
            )

    for key in sorted(state.values):
        val = state.values[key]
        if val is None:
            lines.append(f"missing_fact({format_prolog_term(key)}).")
        else:
            lines.append(
                f"state_fact({format_prolog_term(key)}, {format_prolog_term(val)})."
            )

    for fact in state.facts:
        pred = _validate_predicate(fact.predicate)
        if any(arg is None for arg in fact.args):
            lines.append(f"missing_relation({format_prolog_term(pred)}).")
        else:
            args_str = ", ".join(format_prolog_term(arg) for arg in fact.args)
            lines.append(f"{pred}({args_str}).")

    return "\n".join(lines) + "\n"


def _format_tsv_cell(value: Any) -> str:
    """Format a scalar for Souffle Datalog TSV input files."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value).replace("\t", " ").replace("\n", " ")


def to_datalog_tables(action: Action, state: StateSnapshot) -> dict[str, list[tuple[str, ...]]]:
    """Render an Action and StateSnapshot as Souffle Datalog relation tables.

    Returns a mapping of `relation_name -> list of string tuples` ready to be
    written as `<relation_name>.facts` TSV files.
    """
    tables: dict[str, list[tuple[str, ...]]] = {
        "action": [(_format_tsv_cell(action.name),)],
        "action_param": [],
        "missing_param": [],
        "state_fact": [],
        "missing_fact": [],
        "missing_relation": [],
    }

    for key in sorted(action.params):
        val = action.params[key]
        if val is None:
            tables["missing_param"].append((_format_tsv_cell(key),))
        else:
            tables["action_param"].append((_format_tsv_cell(key), _format_tsv_cell(val)))

    for key in sorted(state.values):
        val = state.values[key]
        if val is None:
            tables["missing_fact"].append((_format_tsv_cell(key),))
        else:
            tables["state_fact"].append((_format_tsv_cell(key), _format_tsv_cell(val)))

    for fact in state.facts:
        pred = _validate_predicate(fact.predicate)
        if any(arg is None for arg in fact.args):
            tables["missing_relation"].append((pred,))
        else:
            row = tuple(_format_tsv_cell(arg) for arg in fact.args)
            tables.setdefault(pred, []).append(row)

    return tables
