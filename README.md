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

## Project Structure

```text
verified-decision-runtime/
├── vdr/
│   ├── __init__.py
│   ├── __main__.py
│   ├── engines.py        # Python, SWI-Prolog, and Souffle runners
│   ├── benchmark.py      # Multi-turn OpenRouter benchmark harness
│   └── cli.py            # CLI entrypoint (`vdr`)
├── rules/
│   ├── rules.pl          # SWI-Prolog policy specification
│   └── rules.dl          # Souffle Datalog policy specification
├── cases/                # 8 unit parity test cases
├── benchmark_cases/      # 30 natural-language operational tickets
├── scripts/              # Dataset generator scripts
├── Dockerfile
├── pyproject.toml
├── .env.example
└── LICENSE
```

## License

MIT License — see [LICENSE](LICENSE).
