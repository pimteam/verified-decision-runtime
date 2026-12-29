"""Configuration loader for building a VDRRuntime from a JSON policy file."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, TextIO

if TYPE_CHECKING:
    from vdr.mcp.proxy import MCPStdioProxy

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


def _load_config_data(config_path: str | Path) -> tuple[dict[str, Any], Path]:
    path = Path(config_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"VDR MCP config file not found: {path}")
    return json.loads(path.read_text(encoding="utf-8")), path.parent


def _build_runtime(data: dict[str, Any], config_dir: Path) -> VDRRuntime:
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


def load_runtime_from_config(config_path: str | Path) -> VDRRuntime:
    """Load a VDRRuntime instance from a JSON configuration file."""
    data, config_dir = _load_config_data(config_path)
    return _build_runtime(data, config_dir)


def load_proxy_from_config(
    config_path: str | Path,
    upstream_cmd: Sequence[str],
    *,
    audit_stream: TextIO | None = None,
) -> MCPStdioProxy:
    """Build an MCPStdioProxy, honouring covered_tools / unlisted_tools.

    Without ``covered_tools`` in the config, coverage stays the policy
    rules' responsibility (backward compatible). With it, unlisted tools
    are blocked as UNKNOWN unless ``unlisted_tools`` is ``"allow"``.
    """
    from vdr.mcp.proxy import MCPStdioProxy

    data, config_dir = _load_config_data(config_path)
    covered_tools: set[str] | None = None
    if data.get("covered_tools") is not None:
        raw = data["covered_tools"]
        if not isinstance(raw, list) or not all(isinstance(t, str) and t for t in raw):
            raise ValueError("'covered_tools' must be a list of non-empty tool names.")
        covered_tools = set(raw)
    unlisted_tools = data.get("unlisted_tools", "block")
    if unlisted_tools not in ("block", "allow"):
        raise ValueError(
            f"Unsupported unlisted_tools mode {unlisted_tools!r}. Use 'block' or 'allow'."
        )
    return MCPStdioProxy(
        runtime=_build_runtime(data, config_dir),
        upstream_cmd=upstream_cmd,
        audit_stream=audit_stream,
        covered_tools=covered_tools,
        unlisted_tools=unlisted_tools,
    )
