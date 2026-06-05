from __future__ import annotations

import argparse
import sys
from pathlib import Path

from solo.config.settings import load_config
from solo.core.orchestrator import SoloOrchestrator
from solo.policies.benchmark_instance import resolve_instance


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="solo",
        description="GitMaestro Single-Agent: one autonomous fixer with tool loop",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="Run single-agent fix loop for one issue")
    run.add_argument("--repo", help="GitHub repo in owner/name format (optional if manifest has repo)")
    run.add_argument("--issue", help="Issue id or URL (not needed with --benchmark-instance)")
    run.add_argument("--config", default="config.yaml", help="Config file path")
    run.add_argument("--env-file", default=".env", help="Optional .env path")
    run.add_argument(
        "--benchmark-manifest",
        help="JSONL manifest of SWE-bench Lite instances",
    )
    run.add_argument(
        "--benchmark-instance",
        help="instance_id to run from --benchmark-manifest",
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.command != "run":
        return 1

    repo_root = Path.cwd()
    benchmark_instance = None
    if args.benchmark_instance or args.benchmark_manifest:
        if not args.benchmark_manifest or not args.benchmark_instance:
            print(
                "[solo] --benchmark-manifest and --benchmark-instance must be used together.",
                file=sys.stderr,
            )
            return 2
        manifest_path = repo_root / args.benchmark_manifest
        if not manifest_path.is_file():
            print(f"[solo] Manifest not found: {manifest_path}", file=sys.stderr)
            return 2
        benchmark_instance = resolve_instance(manifest_path, args.benchmark_instance)
        if benchmark_instance is None:
            print(f"[solo] Unknown instance_id: {args.benchmark_instance}", file=sys.stderr)
            return 2

    repo_ref = (args.repo or "").strip() or (
        benchmark_instance.repo if benchmark_instance else ""
    )
    if not repo_ref:
        print("[solo] --repo is required (or set repo in the manifest).", file=sys.stderr)
        return 2

    if benchmark_instance is None and not args.issue:
        print("[solo] --issue is required for GitHub issue runs.", file=sys.stderr)
        return 2

    issue_ref = (args.issue or "").strip() or (
        benchmark_instance.instance_id if benchmark_instance else ""
    )

    config = load_config(config_path=repo_root / args.config, env_path=repo_root / args.env_file)
    orchestrator = SoloOrchestrator(repo_path=repo_root, config=config)
    state = orchestrator.run(
        repo_ref=repo_ref,
        issue_ref=issue_ref,
        benchmark_instance=benchmark_instance,
    )
    print(f"[solo] task_id={state.task_id}")
    print(f"[solo] run_dir={state.run_dir}")
    print(f"[solo] complexity={state.complexity}")
    print(f"[solo] final_decision={state.final_decision}")
    print(f"[solo] iterations={state.iteration_count}")
    print(f"[solo] model={config.models.default}")
    print(f"[solo] llm.provider={state.context.get('llm_provider', 'unknown')}")
    if benchmark_instance is not None:
        print(f"[solo] benchmark_instance={benchmark_instance.instance_id}")
    return 0
