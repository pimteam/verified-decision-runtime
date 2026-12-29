"""Command-line interface for Verified Decision Runtime."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from vdr.benchmark import (
    DEFAULT_MODELS,
    DEFAULT_NUM_PREDICT,
    DEFAULT_OLLAMA_MODELS,
    DEFAULT_OLLAMA_URL,
    evaluate_model,
    load_env,
)
from vdr.engines import DEFAULT_RULES_DIR, verify_case
from vdr.hf_export import export_huggingface_dataset


def cmd_verify(args: argparse.Namespace) -> int:
    case = json.loads(Path(args.file).read_text(encoding="utf-8"))
    res = verify_case(case, engine=args.engine)

    if args.json:
        output = {
            "verdict": res["verdict"],
            "parity_ok": res["parity_ok"],
            "violations": [
                {"step": s, "code": c, "detail": d} for s, c, d in res["violations"]
            ],
            "unknowns": [
                {"step": s, "code": c, "detail": d} for s, c, d in res["unknowns"]
            ],
            "timings_ms": {k: round(v, 3) for k, v in res["timings_ms"].items()},
        }
        print(json.dumps(output, indent=2))
    else:
        print(f"Verdict: {res['verdict']} | Parity: {'OK' if res['parity_ok'] else 'MISMATCH'}")
        for step, code, detail in res["violations"]:
            print(f"  [VIOLATION] step {step} ({code}): {detail}")
        for step, code, detail in res["unknowns"]:
            print(f"  [UNKNOWN]   step {step} ({code}): {detail}")
        timing_str = ", ".join(f"{k}={v:.2f}ms" for k, v in res["timings_ms"].items())
        print(f"Timings: {timing_str}")

    if not res["parity_ok"]:
        return 2
    return 0 if res["verdict"] == "PASS" else 1


def cmd_parity(args: argparse.Namespace) -> int:
    cases_dir = Path(args.cases_dir)
    case_files = sorted(cases_dir.glob("*.json"))
    if not case_files:
        print(f"No case files found in {cases_dir}/", file=sys.stderr)
        return 1

    all_ok = True
    print(f"{'CASE':<36} {'VERDICT':<9} {'PARITY':<8} {'PY(ms)':>8} {'PL(ms)':>8} {'DL(ms)':>8}")
    print("-" * 84)

    for cf in case_files:
        case = json.loads(cf.read_text(encoding="utf-8"))
        res = verify_case(case, engine=args.engine)
        expected = case.get("expected_verdict")
        ok = res["parity_ok"] and (expected is None or res["verdict"] == expected)
        status = "OK" if ok else "MISMATCH"
        t = res["timings_ms"]
        print(
            f"{case.get('id', cf.stem):<36} {res['verdict']:<9} {status:<8} "
            f"{t.get('python', 0.0):8.2f} {t.get('prolog', 0.0):8.2f} {t.get('datalog', 0.0):8.2f}"
        )
        if not ok:
            all_ok = False
            print("  Expected:", expected)
            for name, eng_res in res["engines"].items():
                print(f"  {name:<8}:", eng_res)

    return 0 if all_ok else 1


def cmd_benchmark(args: argparse.Namespace) -> int:
    load_env()
    case_files = sorted(Path(args.cases_dir).glob("*.json"))
    if args.case:
        case_files = [cf for cf in case_files if args.case in cf.stem]

    cases = [json.loads(cf.read_text(encoding="utf-8")) for cf in case_files]
    if args.category:
        cases = [c for c in cases if c.get("category") == args.category]
    if not cases:
        print("No matching benchmark cases found.", file=sys.stderr)
        return 1

    if args.models:
        models = [m.strip() for m in args.models.split(",") if m.strip()]
    else:
        models_env = os.environ.get("BENCHMARK_MODELS", "").strip()
        if models_env:
            models = [m.strip() for m in models_env.split(",") if m.strip()]
        else:
            models = DEFAULT_OLLAMA_MODELS if args.provider == "ollama" else DEFAULT_MODELS

    rules_pl = DEFAULT_RULES_DIR / "rules.pl"
    rules_dl = DEFAULT_RULES_DIR / "rules.dl"

    summaries = [
        evaluate_model(
            m,
            cases,
            rules_pl,
            rules_dl,
            use_schema=not args.no_schema,
            trace_failures=not args.no_trace,
            provider=args.provider,
            ollama_url=args.ollama_url,
            feedback_mode=args.feedback_mode,
            num_predict=args.num_predict,
            allow_thinking=args.allow_thinking,
        )
        for m in models
    ]

    print("\n" + "=" * 108)
    print(
        f"{'MODEL':<32} {'MODE':<11} {'PASS@1':>8} {'PASS@3':>8} "
        f"{'JSON_ERR':>9} {'API_ERR':>9} {'AVG_ATT':>9} {'PARITY_ERR':>12}"
    )
    print("-" * 108)
    for s in summaries:
        p1 = f"{s['pass_at_1']}/{s['total']}"
        p3 = f"{s['pass_at_3']}/{s['total']}"
        print(
            f"{s['model']:<32} {s['feedback_mode']:<11} {p1:>8} {p3:>8} "
            f"{s['json_errors']:>9} {s['api_errors']:>9} "
            f"{s['avg_attempts']:>9.2f} {s['parity_mismatches']:>12}"
        )

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(summaries, indent=2) + "\n", encoding="utf-8")
        print(f"\nSaved detailed results to {out_path}")

    return 0


def cmd_mcp_proxy(args: argparse.Namespace) -> int:
    from vdr.mcp.proxy import run_mcp_proxy_cli

    proxy_argv = ["--config", args.config]
    if args.audit:
        proxy_argv.append("--audit")
    proxy_argv.extend(args.upstream)
    return run_mcp_proxy_cli(proxy_argv)


def cmd_export_hf(args: argparse.Namespace) -> int:
    jsonl_path, readme_path, count = export_huggingface_dataset(
        cases_dir=Path(args.cases_dir),
        out_dir=Path(args.out_dir),
        repo_id=args.repo_id,
    )
    print(f"Exported {count} cases to {jsonl_path}")
    print(f"Generated Dataset Card at {readme_path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vdr",
        description="Verified Decision Runtime: symbolic pre-execution safety gate for LLM change plans.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_verify = sub.add_parser("verify", help="Verify a single JSON plan case.")
    p_verify.add_argument("file", help="Path to a JSON case file.")
    p_verify.add_argument(
        "--engine",
        choices=["all", "python", "prolog", "datalog"],
        default="all",
        help="Verification engine to run (default: all).",
    )
    p_verify.add_argument("--json", action="store_true", help="Output result as JSON.")
    p_verify.set_defaults(func=cmd_verify)

    p_parity = sub.add_parser("parity", help="Run cross-engine parity suite.")
    p_parity.add_argument("--cases-dir", default="cases", help="Directory of parity JSON cases.")
    p_parity.add_argument(
        "--engine",
        choices=["all", "python", "prolog", "datalog"],
        default="all",
        help="Engine mode (default: all).",
    )
    p_parity.set_defaults(func=cmd_parity)

    p_bench = sub.add_parser("benchmark", help="Run LLM safety gate benchmark suite.")
    p_bench.add_argument("--cases-dir", default="benchmark_cases", help="Directory of benchmark JSON tickets.")
    p_bench.add_argument(
        "--provider",
        choices=["openrouter", "ollama"],
        default="openrouter",
        help="LLM backend provider (default: openrouter).",
    )
    p_bench.add_argument(
        "--ollama-url",
        default=DEFAULT_OLLAMA_URL,
        help="Ollama base URL when using --provider ollama (default: http://localhost:11434).",
    )
    p_bench.add_argument(
        "--feedback-mode",
        choices=["provenance", "generic"],
        default="provenance",
        help="Verifier feedback verbosity for ablation studies (default: provenance).",
    )
    p_bench.add_argument(
        "--num-predict",
        type=int,
        default=DEFAULT_NUM_PREDICT,
        help="Max output tokens for Ollama requests (default: 512).",
    )
    p_bench.add_argument(
        "--allow-thinking",
        action="store_true",
        help="Allow thinking tokens in Ollama models (disabled by default for speed).",
    )
    p_bench.add_argument("--models", help="Comma-separated model IDs.")
    p_bench.add_argument("--case", help="Substring filter for benchmark case IDs.")
    p_bench.add_argument("--category", help="Filter by benchmark category.")
    p_bench.add_argument("--no-schema", action="store_true", help="Disable JSON schema output constraint.")
    p_bench.add_argument("--no-trace", action="store_true", help="Hide attempt traces on failed cases.")
    p_bench.add_argument("--out", help="Path to save JSON results report.")
    p_bench.set_defaults(func=cmd_benchmark)

    p_hf = sub.add_parser("export-hf", help="Export benchmark cases to Hugging Face Datasets format.")
    p_hf.add_argument("--cases-dir", default="benchmark_cases", help="Input directory of benchmark JSON tickets.")
    p_hf.add_argument("--out-dir", default="hf_dataset", help="Output directory for JSONL and Dataset Card.")
    p_hf.add_argument("--repo-id", default="your-username/vdr-bench", help="Target Hugging Face dataset repo ID.")
    p_hf.set_defaults(func=cmd_export_hf)

    p_mcp = sub.add_parser(
        "mcp-proxy",
        help="Run VDR as a stdio safety proxy in front of an MCP server.",
    )
    p_mcp.add_argument(
        "--config",
        required=True,
        help="Path to the VDR JSON policy configuration file.",
    )
    p_mcp.add_argument(
        "--audit",
        action="store_true",
        help="Write verdict audit logs to stderr.",
    )
    p_mcp.add_argument(
        "upstream",
        nargs=argparse.REMAINDER,
        help="Upstream MCP server command (pass after '--').",
    )
    p_mcp.set_defaults(func=cmd_mcp_proxy)

    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    sys.exit(args.func(args))


if __name__ == "__main__":
    main()
