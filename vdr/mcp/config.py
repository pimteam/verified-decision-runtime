"""Configuration loader for building a VDRRuntime from a JSON policy file."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Any

from vdr.core import Fact, PolicyEngine, StateSnapshot, VDRRuntime
from vdr.policies import DatalogPolicyEngine, PrologPolicyEngine


def _import_symbol(dotted_path: str) -> Any:
    """Import a callable or object from a 'module.path:attribute' string."""
    if ":" not in dotted_path:
        raise ValueError(
            f"Invalid import path {dotted_path!r}. Expected 'module.path:symbol'."
        )
    module_name, attr_name = dotted_path.split(":", 1)
    module = importlib.import_module(module_name)
    return getattr(module, attr_name)


def _resolve_rule_path(raw_path: str, config_dir: Path) -> Path:
    """Resolve a rule file path relative to the config directory or current working dir."""
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return candidate
    rel_to_config = (config_dir / candidate).resolve()
    if rel_to_config.is_file():
        return rel_to_config
    return candidate.resolve()


def _build_engine(spec: dict[str, Any], config_dir: Path) -> PolicyEngine:
    """Instantiate a PolicyEngine from a JSON engine specification."""
    engine_type = spec.get("type")
    if engine_type == "python":
        factory = _import_symbol(spec["factory"])
        return factory()
    if engine_type == "prolog":
        rules_path = _resolve_rule_path(spec["rules"], config_dir)
        return PrologPolicyEngine(rules_path)
    if engine_type == "datalog":
        rules_path = _resolve_rule_path(spec["rules"], config_dir)
        return DatalogPolicyEngine(rules_path)
    raise ValueError(
        f"Unsupported engine type {engine_type!r}. Use 'python', 'prolog', or 'datalog'."
    )


def _build_static_snapshot(state_cfg: dict[str, Any]) -> StateSnapshot:
    """Build a StateSnapshot from static JSON values and relational facts."""
    values = dict(state_cfg.get("values", {}))
    raw_facts = state_cfg.get("facts", [])
    facts = tuple(Fact(predicate=item[0], args=tuple(item[1])) for item in raw_facts)
    return StateSnapshot(values=values, facts=facts)


def load_runtime_from_config(config_path: str | Path) -> VDRRuntime:
    """Load a VDRRuntime instance from a JSON configuration file."""
    path = Path(config_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"VDR MCP config file not found: {path}")

    data = json.loads(path.read_text(encoding="utf-8"))
    config_dir = path.parent

    engine_specs = data.get("engines", [])
    if not engine_specs:
        raise ValueError("VDR MCP config must declare at least one engine in 'engines'.")

    engines = [_build_engine(spec, config_dir) for spec in engine_specs]
    require_parity = bool(data.get("require_parity", False))

    state_provider: Any = None
    if "state_provider" in data and data["state_provider"]:
        state_provider = _import_symbol(data["state_provider"])
    elif "state" in data and data["state"] is not None:
        snapshot = _build_static_snapshot(data["state"])
        state_provider = lambda _action, snap=snapshot: snap

    return VDRRuntime(
        engines=engines,
        state_provider=state_provider,
        require_parity=require_parity,
    )
