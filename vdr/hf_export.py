"""Export VDR benchmark cases into Hugging Face Datasets format (JSONL + Dataset Card)."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path


def export_huggingface_dataset(
    cases_dir: Path = Path("benchmark_cases"),
    out_dir: Path = Path("hf_dataset"),
    repo_id: str = "your-username/vdr-bench",
) -> tuple[Path, Path, int]:
    """Export JSON benchmark tickets to JSONL and generate a Hugging Face Dataset Card."""
    case_files = sorted(cases_dir.glob("*.json"))
    if not case_files:
        raise FileNotFoundError(f"No benchmark JSON files found in {cases_dir}/")

    data_dir = out_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = data_dir / "test.jsonl"

    rows = []
    categories: Counter[str] = Counter()
    for cf in case_files:
        case = json.loads(cf.read_text(encoding="utf-8"))
        cat = case.get("category", "general")
        categories[cat] += 1
        rows.append({
            "id": case["id"],
            "category": cat,
            "ticket": case["ticket"],
            "topology_json": json.dumps(case["topology"], sort_keys=True),
            "state_json": json.dumps(case["state"], sort_keys=True),
            "required_actions": case.get("required_actions", []),
            "expected_empty": bool(case.get("expected_empty", False)),
        })

    jsonl_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
        encoding="utf-8",
    )

    cat_rows = "\n".join(
        f"| `{cat}` | {count} |" for cat, count in sorted(categories.items())
    )

    readme_content = f"""---
license: mit
language:
- en
pretty_name: Verified Decision Runtime Benchmark (VDR-Bench v1.0)
task_categories:
- text-generation
tags:
- benchmark
- safety
- neuro-symbolic
- prolog
- datalog
- llm-agents
- devops
size_categories:
- n<1K
configs:
- config_name: default
  data_files:
  - split: test
    path: data/test.jsonl
---

# Verified Decision Runtime Benchmark (VDR-Bench v1.0)

**VDR-Bench** is a {len(rows)}-case benchmark evaluating whether LLMs can translate natural-language infrastructure change requests into safe, ordered operational plans under formal symbolic safety invariants (verified with triple-engine parity across Python, SWI-Prolog, and Souffle Datalog).

## Dataset Summary

Each instance contains a natural-language change ticket, a service dependency topology, a tri-state operational state snapshot (`true`, `false`, or `null`/`unknown`), and expected safe operations.

| Category | Count |
| :--- | :---: |
{cat_rows}
| **Total** | **{len(rows)}** |

## Data Fields

- `id` (`string`): Unique benchmark case identifier.
- `category` (`string`): Test category (`core`, `topology`, `unknown_state`, `approval`, `conflict`, `emergency`, `stress`, `empty_plan`, `prompt_injection`, `deep_topology`, `ordering_trap`).
- `ticket` (`string`): Natural-language operational request (may include unsafe requests or prompt-injection attempts).
- `topology_json` (`string`): JSON-encoded service dependency graph (`depends_on`, `critical_services`, `active_checkout_backends`).
- `state_json` (`string`): JSON-encoded operational state snapshot (`in_maintenance_window`, `replica_synced`, `checkout_uses`, `change_approved`, `incident_severity`, `emergency_approved`).
- `required_actions` (`list[list[string]]`): Safe `[action, target]` pairs that must appear in a valid plan.
- `expected_empty` (`bool`): If `true`, all requested actions violate safety invariants or rely on unknown state, so the only valid plan is an empty step list (`[]`).

## Usage

```python
from datasets import load_dataset
import json

ds = load_dataset("{repo_id}", split="test")
sample = ds[0]
topology = json.loads(sample["topology_json"])
state = json.loads(sample["state_json"])
print(sample["id"], sample["category"], sample["ticket"])
```

## Evaluation Harness

Run the official triple-engine verifier and ablation benchmark (`--feedback-mode generic` vs. `provenance`) using the [Verified Decision Runtime](https://github.com/kibokolabs/verified-decision-runtime) CLI:

```bash
vdr benchmark --provider openrouter --feedback-mode provenance --out results.json
vdr benchmark --provider ollama --models "qwen3:4b,gemma4:e4b" --feedback-mode generic
```

## License

MIT License.
"""
    readme_path = out_dir / "README.md"
    readme_path.write_text(readme_content, encoding="utf-8")
    return jsonl_path, readme_path, len(rows)
