# Verified Decision Runtime (VDR)

A symbolic **Pre-Execution Safety Gate** and benchmark harness for LLM-generated infrastructure change plans.

VDR validates structured operational plans against formal safety invariants before execution, returning a tri-state verdict (`PASS`, `REJECT`, `UNKNOWN`) with exact violation provenance (such as shortest transitive dependency chains) so compact LLMs can self-correct reliably.

## Key Features

- **Triple-Engine Verification Parity:** Identical policy semantics implemented across **Python**, **SWI-Prolog** (`rules/rules.pl`), and **Souffle Datalog** (`rules/rules.dl`) with automated cross-engine parity checks.
- **Tri-State Safety Semantics:** Refuses to approve plans when required operational state is missing (`UNKNOWN`), instead of failing open.
- **Actionable Provenance:** Computes exact shortest transitive dependency paths (e.g., `nginx -> checkout_api -> session_store -> redis_primary`) and remediation hints for multi-turn LLM self-correction.
- **Zero External Python Dependencies:** Uses only the Python standard library; SWI-Prolog and Souffle are invoked cleanly via subprocess (or bundled in Docker).

## Policy Rules (v0.3)

| Category | Rules |
| :--- | :--- |
| **Schema & Targets** | `invalid_action`, `invalid_target`, `missing_rollback` |
| **Database Safety** | `active_db_stop`, `active_replica_stop`, `replica_not_synced`, `missing_backup`, `migrate_after_stop` |
| **Availability & Topology** | `last_backend_removed`, `transitive_critical_dependency` (with shortest-path provenance) |
| **Change Governance** | `outside_maintenance_window`, `approval_required`, `emergency_override` (`sev1` + `emergency_approved`) |
| **Unknown State Gates** | `replica_sync_unknown`, `window_unknown`, `approval_unknown` |

## Benchmark Results (v0.3 — 30 Cases)

Evaluated across 30 infrastructure change tickets spanning 7 categories (`core`, `topology`, `unknown_state`, `approval`, `conflict`, `emergency`, `stress`) with structured JSON schema output and multi-turn verifier feedback (`MAX_ATTEMPTS=3`):

| Model | `PASS@1` (No Gate) | `PASS@3` (With VDR Gate) | Improvement | `JSON_ERR` | `API_ERR` | `AVG_ATT` | `PARITY_ERR` |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `qwen/qwen4-35b-a3b` | 24 / 30 (80.0%) | **30 / 30 (100%)** | +20.0% | 0 | 0 | 1.20 | 0 |
| `google/gemma-4-26b-a4b-it` | 13 / 30 (43.3%) | **30 / 30 (100%)** | +56.7% | 0 | 0 | 1.60 | 0 |

*All 3 engines (Python, SWI-Prolog, Souffle Datalog) maintained 0 parity mismatches across the entire run.*

## Quickstart

### Local Installation (Ubuntu / Debian)

```bash
sudo apt-get update && sudo apt-get install -y swi-prolog souffle
pip install -e .
```

### 1. Run Triple-Engine Parity Suite (8 Cases)

```bash
vdr parity
# or without installing: python3 -m vdr parity
```

### 2. Verify a Single Plan File

```bash
vdr verify cases/case_05_transitive_dependency.json
vdr verify cases/case_06_emergency_override_pass.json --json
```

### 3. Run the 30-Case LLM Benchmark

```bash
cp .env.example .env
# Edit .env and add your OPENROUTER_API_KEY

vdr benchmark --out results_v03.json
vdr benchmark --category emergency --models "google/gemma-4-26b-a4b-it"
```

### Docker

```bash
docker build -t vdr .
docker run --rm vdr parity
docker run --rm --env-file .env vdr benchmark --category core
```

## v2.0.0: Domain-Agnostic Policy Engine, `@runtime.guard`, and MCP Proxy

VDR v2.0.0 generalizes the three-valued safety gate (`PASS` / `REJECT` / `UNKNOWN`) and exact provenance feedback beyond infrastructure plans so any AI agent can enforce custom symbolic policies with **zero external Python dependencies**.

### Key Additions
- **Domain-Agnostic Core (`vdr.core`)**: `Action`, `StateSnapshot`, `Fact`, `Provenance`, `Decision`, and `VDRRuntime` with optional multi-engine parity (`require_parity=True` fails closed as `UNKNOWN` on engine disagreement).
- **Pluggable Policy Engines (`vdr.policies`)**: Load custom rules in Python (`PythonPolicyEngine`), SWI-Prolog (`PrologPolicyEngine`), or Soufflé Datalog (`DatalogPolicyEngine`) using a unified `violation/4` + `unknown_reason/3` contract.
- **Python Middleware (`@runtime.guard`)**: Sync and async decorator supporting `on_block="raise"` (`GuardViolationError`) and `on_block="feedback"` (returns structured provenance directly to the agent for self-correction).
- **MCP Stdio Safety Proxy (`vdr mcp-proxy`)**: Transparent JSON-RPC 2.0 proxy for Claude Code, Cursor, and any MCP client. Intercepts `tools/call`, blocks unsafe or unknown-state actions before they reach the upstream server, and returns `isError: true` with provenance. Fail-closed by design: a `tools/call` without a valid tool name is blocked as `UNKNOWN`, and tools not listed in the config's `covered_tools` are blocked as `UNKNOWN` (`UNCOVERED_TOOL`) unless `unlisted_tools: "allow"` is set for gradual rollout.

### Quickstart: Guarding a Python Agent Tool

```python
from pathlib import Path
from examples.finance_refunds.rules import build_python_engine
from vdr.core import Action, Fact, StateSnapshot, VDRRuntime
from vdr.policies import DatalogPolicyEngine, PrologPolicyEngine

example_dir = Path("examples/finance_refunds")

runtime = VDRRuntime(
    engines=[
        build_python_engine(),
        PrologPolicyEngine(example_dir / "rules.pl"),
        DatalogPolicyEngine(example_dir / "rules.dl"),
    ],
    state_provider=lambda _action: StateSnapshot(
        values={"kyc_verified": True, "fraud_flag": False},
        facts=(Fact("has_role", ("alice", "manager")),),
    ),
    require_parity=True,
)

@runtime.guard(action_name="issue_refund", on_block="feedback")
def issue_refund(order_id: str, amount: float, approved_by: str | None = None) -> str:
    return f"Refunded ${amount:.2f} for {order_id}"
```

Run the self-correction demo:

```bash
python -m examples.finance_refunds.demo_guard
```

### Quickstart: Guarding an MCP Server (`vdr mcp-proxy`)

Wrap any stdio MCP server with a VDR policy config (e.g., in Claude Code `.mcp.json` or Cursor MCP settings):

```json
{
  "mcpServers": {
    "finance-guarded": {
      "command": "vdr",
      "args": [
        "mcp-proxy",
        "--config",
        "/path/to/examples/finance_refunds/mcp_policy.json",
        "--audit",
        "--",
        "python3",
        "/path/to/examples/finance_refunds/mock_mcp_server.py"
      ]
    }
  }
}
```

## Project Structure

```text
verified-decision-runtime/
├── vdr/
│   ├── __init__.py
│   ├── __main__.py
│   ├── core/             # Domain-agnostic Action/Decision/VDRRuntime
│   ├── policies/         # Python, SWI-Prolog, and Souffle policy engines
│   ├── middleware/       # @runtime.guard decorator
│   ├── mcp/              # MCP stdio safety proxy (vdr mcp-proxy)
│   ├── engines.py        # Python, SWI-Prolog, and Souffle runners
│   ├── benchmark.py      # Multi-turn OpenRouter benchmark harness
│   └── cli.py            # CLI entrypoint (`vdr`)
├── rules/
│   ├── rules.pl          # SWI-Prolog policy specification
│   └── rules.dl          # Souffle Datalog policy specification
├── cases/                # 8 unit parity test cases
├── benchmark_cases/      # 30 natural-language operational tickets
├── examples/             # finance_refunds: guard demo, MCP policy, mock server
├── tests/                # Unit and integration tests
├── scripts/              # Dataset generator scripts
├── Dockerfile
├── pyproject.toml
├── .env.example
└── LICENSE
```

## License

MIT License — see [LICENSE](LICENSE).
