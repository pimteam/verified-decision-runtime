"""Public exports for vdr.core."""

from vdr.core.protocols import CallableStateProvider, PolicyEngine, StateProvider
from vdr.core.runtime import VDRRuntime
from vdr.core.serializer import to_datalog_tables, to_prolog_facts
from vdr.core.types import Action, Decision, Fact, Provenance, StateSnapshot, Verdict

__all__ = [
    "Action",
    "CallableStateProvider",
    "Decision",
    "Fact",
    "PolicyEngine",
    "Provenance",
    "StateProvider",
    "StateSnapshot",
    "VDRRuntime",
    "Verdict",
    "to_datalog_tables",
    "to_prolog_facts",
]
