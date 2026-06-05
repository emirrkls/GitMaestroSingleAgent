#!/usr/bin/env python3
"""Merge solo run artifacts into SWE-bench-style predictions JSONL."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_SRC = _REPO_ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs-dir", type=Path, default=Path("runs"))
    parser.add_argument("--output", type=Path, default=Path("runs/swe_lite_solo_predictions.jsonl"))
    parser.add_argument("--model-name", default="gitmaestro-solo")
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--summary-tsv", type=Path, default=None)
    args = parser.parse_args()

    from solo.policies.benchmark_instance import load_manifest_jsonl

    allowed_ids: set[str] | None = None
    if args.manifest is not None:
        allowed_ids = {inst.instance_id for inst in load_manifest_jsonl(args.manifest)}

    allowed_task_ids = _task_ids_from_summary(args.summary_tsv) if args.summary_tsv else None
    records = collect_prediction_records(
        runs_dir=args.runs_dir,
        model_name=args.model_name,
        allowed_ids=allowed_ids,
        allowed_task_ids=allowed_task_ids,
    )
    lines = [json.dumps(record, ensure_ascii=False) for record in records]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    print(f"Wrote {len(lines)} prediction(s) to {args.output}")
    return 0


def _task_ids_from_summary(path: Path) -> set[str]:
    task_ids: set[str] = set()
    if not path.is_file():
        return task_ids
    for line in path.read_text(encoding="utf-8").splitlines()[1:]:
        parts = line.split("\t")
        if len(parts) >= 2 and parts[1].strip():
            task_ids.add(parts[1].strip())
    return task_ids


def collect_prediction_records(
    *,
    runs_dir: Path,
    model_name: str,
    allowed_ids: set[str] | None,
    allowed_task_ids: set[str] | None,
) -> list[dict[str, object]]:
    records: list[dict[str, object]] = []
    if not runs_dir.is_dir():
        return records
    for run_dir in sorted(runs_dir.iterdir(), key=lambda p: p.name):
        if not run_dir.is_dir():
            continue
        if allowed_task_ids is not None and run_dir.name not in allowed_task_ids:
            continue
        meta_path = run_dir / "benchmark_instance.json"
        patch_path = run_dir / "patch.diff"
        if not meta_path.is_file() or not patch_path.is_file():
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        instance_id = str(meta.get("instance_id", "")).strip()
        if not instance_id:
            continue
        if allowed_ids is not None and instance_id not in allowed_ids:
            continue
        patch = patch_path.read_text(encoding="utf-8")
        if patch.startswith("# No patch"):
            patch = ""
        records.append(
            {
                "instance_id": instance_id,
                "model_name_or_path": model_name,
                "model_patch": patch,
            }
        )
    return records


if __name__ == "__main__":
    raise SystemExit(main())
