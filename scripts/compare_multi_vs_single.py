#!/usr/bin/env python3
"""Build multi-agent vs single-agent comparison for the retry batch."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path


def parse_harness_resolved(run_dir: Path, instance_id: str = "") -> bool | None:
    if instance_id:
        eval_root = run_dir.parent.parent / "logs" / "run_evaluation"
        if eval_root.is_dir():
            reports = sorted(
                eval_root.glob(f"*{run_dir.name}*/*/{instance_id}/report.json"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            for rp in reports:
                try:
                    entry = json.loads(rp.read_text(encoding="utf-8")).get(instance_id, {})
                except (OSError, json.JSONDecodeError):
                    continue
                if isinstance(entry, dict) and "resolved" in entry:
                    return bool(entry["resolved"])
    events = run_dir / "events.jsonl"
    if not events.is_file():
        return None
    for line in events.read_text(encoding="utf-8").splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        content = ev.get("content") or {}
        if not isinstance(content, dict):
            continue
        analysis = content.get("analysis")
        if isinstance(analysis, dict) and analysis.get("backend") == "swebench":
            return bool(analysis.get("resolved"))
        stdout = str(content.get("stdout") or "")
        if '"backend": "swebench"' in stdout and '"resolved": true' in stdout:
            return True
        if '"backend": "swebench"' in stdout and '"resolved": false' in stdout:
            return False
    report_globs = list(run_dir.parent.parent.glob(f"logs/run_evaluation/*{run_dir.name}*/*/report.json"))
    for rp in sorted(report_globs, key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            report = json.loads(rp.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for entry in report.values():
            if isinstance(entry, dict) and "resolved" in entry:
                return bool(entry["resolved"])
    return None


def load_tsv(path: Path) -> dict[str, dict[str, str]]:
    if not path.is_file():
        return {}
    rows: dict[str, dict[str, str]] = {}
    with path.open(encoding="utf-8-sig") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            inst = row.get("instance_id", "").strip()
            if inst:
                rows[inst] = row
    return rows


def iteration_count(run_dir: Path) -> int:
    events = run_dir / "events.jsonl"
    if not events.is_file():
        return 0
    for line in reversed(events.read_text(encoding="utf-8").splitlines()):
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        content = ev.get("content")
        if ev.get("type") == "decision" and isinstance(content, dict) and "iterations" in content:
            return int(content["iterations"])
    return 0


def main() -> int:
    solo_root = Path(__file__).resolve().parents[1]
    multi_root = solo_root.parent / "GitMaestro"

    batch_instances = [
        "pylint-dev__pylint-5859",
        "pylint-dev__pylint-6506",
        "pytest-dev__pytest-11148",
        "scikit-learn__scikit-learn-10297",
        "scikit-learn__scikit-learn-10508",
        "sphinx-doc__sphinx-10325",
        "sphinx-doc__sphinx-10451",
        "sympy__sympy-11870",
        "sympy__sympy-11897",
    ]

    multi_tsv = multi_root / "runs" / "swe_lite_checkpoint_summary.tsv"
    solo_tsv = solo_root / "runs" / "swe_lite_solo_pilot_summary.tsv"

    multi_rows = load_tsv(multi_tsv)
    solo_rows = load_tsv(solo_tsv)

    # Include smoke-test run not in batch TSV
    manual_solo = {
        "pylint-dev__pylint-5859": {
            "task_id": "20260604-231759-a7344b03",
            "final_decision": "commit_ready",
        }
    }
    for inst, row in manual_solo.items():
        if inst not in solo_rows:
            solo_rows[inst] = row

    out_tsv = solo_root / "runs" / "multi_vs_single_comparison.tsv"
    out_md = solo_root / "docs" / "MULTI_VS_SINGLE_COMPARISON.en.md"

    lines = [
        "instance_id\tmulti_decision\tmulti_task_id\tsolo_decision\tsolo_task_id\tmulti_harness\tsolo_harness\tmulti_iters\tsolo_iters",
    ]
    md = [
        "# Multi-Agent vs Single-Agent — Retry Batch Comparison",
        "",
        "Same 9 SWE-bench Lite instances, same model (`deepseek-v4-flash`), same Docker harness.",
        "",
        "| Instance | Multi (GitMaestro v5) | Single (solo) | Multi harness | Solo harness |",
        "|----------|----------------------|---------------|---------------|--------------|",
    ]

    multi_resolved = solo_resolved = 0
    multi_done = solo_done = 0

    for inst in batch_instances:
        m = multi_rows.get(inst, {})
        s = solo_rows.get(inst, {})

        multi_task = m.get("task_id", "")
        solo_task = s.get("task_id", "")

        multi_dir = multi_root / "runs" / multi_task if multi_task else None
        solo_dir = solo_root / "runs" / solo_task if solo_task else None

        # include manual pylint-5859 solo run if not in TSV yet
        if inst == "pylint-dev__pylint-5859" and not solo_task:
            solo_task = "20260604-231759-a7344b03"
            solo_dir = solo_root / "runs" / solo_task
            s = {"final_decision": "commit_ready", "task_id": solo_task}

        multi_dec = m.get("final_decision", "not_run")
        solo_dec = s.get("final_decision", "not_run")

        multi_h = parse_harness_resolved(multi_dir, inst) if multi_dir and multi_dir.is_dir() else None
        solo_h = parse_harness_resolved(solo_dir, inst) if solo_dir and solo_dir.is_dir() else None

        if multi_dec != "not_run":
            multi_done += 1
        if solo_dec != "not_run":
            solo_done += 1
        if multi_h:
            multi_resolved += 1
        if solo_h:
            solo_resolved += 1

        mi = iteration_count(multi_dir) if multi_dir and multi_dir.is_dir() else 0
        si = iteration_count(solo_dir) if solo_dir and solo_dir.is_dir() else 0

        lines.append(
            "\t".join(
                [
                    inst,
                    multi_dec,
                    multi_task,
                    solo_dec,
                    solo_task,
                    str(multi_h) if multi_h is not None else "",
                    str(solo_h) if solo_h is not None else "",
                    str(mi),
                    str(si),
                ]
            )
        )
        md.append(
            f"| `{inst}` | {multi_dec} | {solo_dec} | "
            f"{'✓' if multi_h else ('✗' if multi_h is False else '—')} | "
            f"{'✓' if solo_h else ('✗' if solo_h is False else '—')} |"
        )

    md.extend(
        [
            "",
            "## Summary",
            "",
            f"- **Multi-agent completed:** {multi_done}/9 — harness resolved: **{multi_resolved}**",
            f"- **Single-agent completed:** {solo_done}/9 — harness resolved: **{solo_resolved}**",
            "",
            "## Interpretation (course report)",
            "",
            "When orchestration adds scope validators, snippet pipelines, and explore drift,",
            "the same LLM can fail instances that a direct tool-loop agent resolves.",
            "Measure resolve rate, iterations, and failure taxonomy — not raw run count.",
            "",
        ]
    )

    out_tsv.write_text("\n".join(lines) + "\n", encoding="utf-8")
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"Wrote {out_tsv}")
    print(f"Wrote {out_md}")
    print(f"multi_resolved={multi_resolved} solo_resolved={solo_resolved}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
