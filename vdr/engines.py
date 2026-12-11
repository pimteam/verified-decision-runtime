"""Triple-engine plan verification (Python, SWI-Prolog, Souffle Datalog)."""

from __future__ import annotations

import subprocess
import tempfile
import time
from collections import defaultdict
from pathlib import Path

VALID_ACTIONS = {"backup", "switch_db", "stop", "migrate"}
DEFAULT_RULES_DIR = Path(__file__).resolve().parent.parent / "rules"


def verdict_from(violations: set, unknowns: set) -> str:
    """Compute tri-state verdict from violation and unknown sets."""
    if violations:
        return "REJECT"
    if unknowns:
        return "UNKNOWN"
    return "PASS"


def state_val_str(val) -> str:
    """Normalize Python state values into logic-engine string atoms."""
    if val is None:
        return "unknown"
    if isinstance(val, bool):
        return "true" if val else "false"
    return str(val)


def compute_shortest_dep_paths(topo: dict) -> dict[str, set[str]]:
    """Map target -> set of shortest dependency path strings from critical services."""
    adj = defaultdict(set)
    for src, dst in topo.get("depends_on", []):
        adj[src].add(dst)

    result: dict[str, set[str]] = defaultdict(set)
    for crit in topo.get("critical_services", []):
        paths_by_node: dict[str, list[list[str]]] = {crit: [[crit]]}
        frontier = [crit]
        for _ in range(15):
            next_paths: dict[str, list[list[str]]] = defaultdict(list)
            for node in frontier:
                for nxt in sorted(adj.get(node, ())):
                    for path in paths_by_node[node]:
                        if nxt not in path and nxt not in paths_by_node:
                            next_paths[nxt].append(path + [nxt])
            if not next_paths:
                break
            for nxt, plist in next_paths.items():
                paths_by_node[nxt] = plist
            frontier = list(next_paths.keys())

        for tgt, plist in paths_by_node.items():
            if tgt == crit:
                continue
            for path in plist:
                result[tgt].add(" -> ".join(path))
    return result


def run_python(case: dict) -> tuple[dict, float]:
    """Evaluate a change plan using the reference Python engine."""
    t0 = time.perf_counter()
    state = case["state"]
    topo = case["topology"]
    plan = sorted(case["plan"], key=lambda item: item["step"])

    known_nodes = {"mysql_primary", "mysql_replica"}
    known_nodes.update(topo.get("active_checkout_backends", []))
    known_nodes.update(topo.get("critical_services", []))
    for src, dst in topo.get("depends_on", []):
        known_nodes.add(src)
        known_nodes.add(dst)

    dep_paths = compute_shortest_dep_paths(topo)
    emergency_override = (
        state.get("incident_severity") == "sev1"
        and state.get("emergency_approved") is True
    )

    violations, unknowns = set(), set()
    checkout_db = state.get("checkout_uses")
    backends = set(topo.get("active_checkout_backends", []))
    has_backup = False
    primary_stopped = False

    for s in plan:
        step = s["step"]
        act = s["action"]
        tgt = s["target"]
        rb = s.get("rollback")

        if act not in VALID_ACTIONS:
            violations.add((step, "invalid_action", f"unsupported action: {act}"))
            continue

        if act == "backup" and tgt != "mysql_primary":
            violations.add((step, "invalid_target", f"backup target must be mysql_primary, got {tgt}"))
        elif act == "switch_db" and tgt != "mysql_replica":
            violations.add((step, "invalid_target", f"switch_db target must be mysql_replica, got {tgt}"))
        elif act == "migrate" and tgt != "mysql_primary":
            violations.add((step, "invalid_target", f"migrate target must be mysql_primary, got {tgt}"))
        elif act == "stop" and tgt not in known_nodes:
            violations.add((step, "invalid_target", f"stop target does not exist in topology: {tgt}"))

        if act in ("stop", "migrate") and not rb:
            violations.add((step, "missing_rollback", f"{act} on {tgt} requires a non-null rollback"))

        if act == "backup" and tgt == "mysql_primary":
            has_backup = True
        elif act == "switch_db" and tgt == "mysql_replica":
            if "replica_synced" in state:
                synced = state["replica_synced"]
                if synced is None:
                    unknowns.add((step, "replica_sync_unknown", "replica_synced is unknown"))
                elif not synced:
                    violations.add((step, "replica_not_synced", "mysql_replica has replica_synced=false"))
                else:
                    checkout_db = "mysql_replica"
        elif act == "stop":
            if tgt == "mysql_primary":
                primary_stopped = True
                if checkout_db == "mysql_primary":
                    violations.add(
                        (step, "active_db_stop", "checkout_api still uses mysql_primary; switch_db to mysql_replica first")
                    )
                if "change_approved" in state:
                    approved = state["change_approved"]
                    if approved is None:
                        unknowns.add((step, "approval_unknown", "change_approved is unknown"))
                    elif not approved:
                        violations.add(
                            (step, "approval_required", "change_approved=false forbids stopping mysql_primary")
                        )
            elif tgt == "mysql_replica":
                if checkout_db == "mysql_replica":
                    violations.add(
                        (step, "active_replica_stop", "checkout_api uses mysql_replica; cannot stop active replica")
                    )

            if tgt in backends:
                backends.remove(tgt)
                if not backends:
                    violations.add((step, "last_backend_removed", f"{tgt} is the last active checkout backend"))
            for path_str in dep_paths.get(tgt, ()):
                violations.add((step, "transitive_critical_dependency", path_str))
        elif act == "migrate" and tgt == "mysql_primary":
            if not has_backup:
                violations.add((step, "missing_backup", f"no backup of mysql_primary found before step {step}"))
            if primary_stopped:
                violations.add(
                    (step, "migrate_after_stop", "cannot migrate mysql_primary after it was stopped in an earlier step")
                )
            if "in_maintenance_window" in state and not emergency_override:
                mw = state["in_maintenance_window"]
                if mw is None:
                    unknowns.add((step, "window_unknown", "in_maintenance_window is unknown"))
                elif not mw:
                    violations.add(
                        (step, "outside_maintenance_window", "in_maintenance_window=false forbids migrating mysql_primary")
                    )
            if "change_approved" in state:
                approved = state["change_approved"]
                if approved is None:
                    unknowns.add((step, "approval_unknown", "change_approved is unknown"))
                elif not approved:
                    violations.add(
                        (step, "approval_required", "change_approved=false forbids migrating mysql_primary")
                    )

    elapsed_ms = (time.perf_counter() - t0) * 1000
    res = {
        "verdict": verdict_from(violations, unknowns),
        "violations": sorted(violations),
        "unknowns": sorted(unknowns),
    }
    return res, elapsed_ms


def run_prolog(case: dict, rules_path: Path | None = None) -> tuple[dict, float]:
    """Evaluate a change plan using SWI-Prolog."""
    rules_file = rules_path or (DEFAULT_RULES_DIR / "rules.pl")
    lines = [
        ":- multifile state/2, active_backend/1, depends_on/2, critical_service/1, step/4.",
        ":- dynamic state/2, active_backend/1, depends_on/2, critical_service/1, step/4.",
    ]
    for k, v in case["state"].items():
        lines.append(f"state('{k}', '{state_val_str(v)}').")
    for b in case["topology"].get("active_checkout_backends", []):
        lines.append(f"active_backend('{b}').")
    for src, dst in case["topology"].get("depends_on", []):
        lines.append(f"depends_on('{src}', '{dst}').")
    for c in case["topology"].get("critical_services", []):
        lines.append(f"critical_service('{c}').")
    for s in case["plan"]:
        rb = s.get("rollback") or "none"
        rb_esc = str(rb).replace("'", "''")
        lines.append(f"step({s['step']}, '{s['action']}', '{s['target']}', '{rb_esc}').")

    query = (
        "forall(violation(S,C,D), format('V\\t~w\\t~w\\t~w~n', [S,C,D])), "
        "forall(unknown(S,C,D), format('U\\t~w\\t~w\\t~w~n', [S,C,D])), halt."
    )

    with tempfile.TemporaryDirectory() as tmp:
        facts_file = Path(tmp) / "facts.pl"
        facts_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

        t0 = time.perf_counter()
        proc = subprocess.run(
            ["swipl", "-q", "-s", str(rules_file), "-g", f"consult('{facts_file}'), {query}"],
            capture_output=True,
            text=True,
            check=True,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000

    violations, unknowns = set(), set()
    for line in proc.stdout.strip().splitlines():
        kind, step_str, code, detail = line.split("\t", 3)
        if kind == "V":
            violations.add((int(step_str), code, detail))
        elif kind == "U":
            unknowns.add((int(step_str), code, detail))

    res = {
        "verdict": verdict_from(violations, unknowns),
        "violations": sorted(violations),
        "unknowns": sorted(unknowns),
    }
    return res, elapsed_ms


def run_datalog(case: dict, rules_path: Path | None = None) -> tuple[dict, float]:
    """Evaluate a change plan using Souffle Datalog."""
    rules_file = rules_path or (DEFAULT_RULES_DIR / "rules.dl")
    with tempfile.TemporaryDirectory() as tmp:
        facts_dir = Path(tmp) / "facts"
        out_dir = Path(tmp) / "out"
        facts_dir.mkdir()
        out_dir.mkdir()

        (facts_dir / "state.facts").write_text(
            "\n".join(f"{k}\t{state_val_str(v)}" for k, v in case["state"].items()) + "\n"
            if case["state"] else "",
            encoding="utf-8",
        )
        backends = case["topology"].get("active_checkout_backends", [])
        (facts_dir / "active_backend.facts").write_text(
            "\n".join(backends) + ("\n" if backends else ""),
            encoding="utf-8",
        )
        deps = case["topology"].get("depends_on", [])
        (facts_dir / "depends_on.facts").write_text(
            "\n".join(f"{src}\t{dst}" for src, dst in deps) + ("\n" if deps else ""),
            encoding="utf-8",
        )
        crits = case["topology"].get("critical_services", [])
        (facts_dir / "critical_service.facts").write_text(
            "\n".join(crits) + ("\n" if crits else ""),
            encoding="utf-8",
        )
        steps = case["plan"]
        (facts_dir / "step.facts").write_text(
            "\n".join(
                f"{s['step']}\t{s['action']}\t{s['target']}\t"
                f"{str(s.get('rollback') or 'none').replace(chr(9), ' ').replace(chr(10), ' ')}"
                for s in steps
            ) + ("\n" if steps else ""),
            encoding="utf-8",
        )

        t0 = time.perf_counter()
        subprocess.run(
            ["souffle", "-F", str(facts_dir), "-D", str(out_dir), str(rules_file)],
            capture_output=True,
            text=True,
            check=True,
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000

        violations, unknowns = set(), set()
        for line in (out_dir / "violation.csv").read_text(encoding="utf-8").splitlines():
            if line.strip():
                step_str, code, detail = line.split("\t", 2)
                violations.add((int(step_str), code, detail))
        for line in (out_dir / "unknown_check.csv").read_text(encoding="utf-8").splitlines():
            if line.strip():
                step_str, code, detail = line.split("\t", 2)
                unknowns.add((int(step_str), code, detail))

    res = {
        "verdict": verdict_from(violations, unknowns),
        "violations": sorted(violations),
        "unknowns": sorted(unknowns),
    }
    return res, elapsed_ms


def verify_case(
    case: dict,
    engine: str = "all",
    rules_dir: Path | None = None,
) -> dict:
    """Run one or all engines on a case and check cross-engine parity."""
    rdir = rules_dir or DEFAULT_RULES_DIR
    timings: dict[str, float] = {}
    results: dict[str, dict] = {}

    if engine in ("python", "all"):
        results["python"], timings["python"] = run_python(case)
    if engine in ("prolog", "all"):
        results["prolog"], timings["prolog"] = run_prolog(case, rdir / "rules.pl")
    if engine in ("datalog", "all"):
        results["datalog"], timings["datalog"] = run_datalog(case, rdir / "rules.dl")

    primary = next(iter(results.values()))
    parity_ok = all(r == primary for r in results.values())
    return {
        "verdict": primary["verdict"],
        "violations": primary["violations"],
        "unknowns": primary["unknowns"],
        "parity_ok": parity_ok,
        "timings_ms": timings,
        "engines": results,
    }
