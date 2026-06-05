#!/usr/bin/env python3
from __future__ import annotations

import json
from pathlib import Path

SOLO_ROOT = Path(__file__).resolve().parents[1]
MULTI_ROOT = SOLO_ROOT.parent / "GitMaestro"

BATCH = [
    ("pylint-dev__pylint-5859", "20260604-231759-a7344b03", "20260604-201519-9910244f"),
    ("pylint-dev__pylint-6506", "20260604-232806-22ce523d", "20260604-202434-34223497"),
    ("pytest-dev__pytest-11148", "20260604-234451-93bd63b8", "20260604-204315-71943e0e"),
    ("scikit-learn__scikit-learn-10297", "20260604-235111-feef33a3", "20260604-210236-1df010d6"),
    ("scikit-learn__scikit-learn-10508", "20260605-000232-eca08b6e", "20260604-212909-fab84f4f"),
    ("sphinx-doc__sphinx-10325", "20260605-004907-67ee2dfa", "20260604-220335-ef3e65a8"),
    ("sphinx-doc__sphinx-10451", "20260605-010116-812e9c65", "20260604-221057-253202c8"),
    ("sympy__sympy-11870", "20260605-010632-44d9864e", None),
    ("sympy__sympy-11897", "20260605-010957-6b5f359e", None),
]


def harness_from_run(root: Path, task_id: str | None, inst: str) -> bool | None:
    if not task_id:
        return None
    reports = sorted(
        (root / "logs" / "run_evaluation").glob(f"*{task_id}*/*/{inst}/report.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for rp in reports:
        try:
            entry = json.loads(rp.read_text(encoding="utf-8")).get(inst, {})
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(entry, dict) and "resolved" in entry:
            return bool(entry["resolved"])
    ev = root / "runs" / task_id / "events.jsonl"
    if ev.is_file():
        for line in ev.read_text(encoding="utf-8").splitlines():
            if '"backend": "swebench"' not in line:
                continue
            if '"resolved": true' in line:
                return True
            if '"resolved": false' in line:
                return False
    return None


def iterations(root: Path, task_id: str) -> int:
    ev = root / "runs" / task_id / "events.jsonl"
    if not ev.is_file():
        return 0
    for line in reversed(ev.read_text(encoding="utf-8").splitlines()):
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        content = e.get("content")
        if e.get("type") == "decision" and isinstance(content, dict) and "iterations" in content:
            return int(content["iterations"])
    return 0


def final_decision(root: Path, task_id: str) -> str:
    ev = root / "runs" / task_id / "events.jsonl"
    if not ev.is_file():
        return "unknown"
    for line in reversed(ev.read_text(encoding="utf-8").splitlines()):
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        content = e.get("content")
        if e.get("type") == "decision" and isinstance(content, dict) and "final_decision" in content:
            return str(content["final_decision"])
    return "unknown"


def main() -> None:
    rows = []
    multi_res = solo_res = 0
    for inst, solo_tid, multi_tid in BATCH:
        mr = harness_from_run(MULTI_ROOT, multi_tid, inst) if multi_tid else None
        sr = harness_from_run(SOLO_ROOT, solo_tid, inst)
        if mr:
            multi_res += 1
        if sr:
            solo_res += 1
        rows.append(
            {
                "instance": inst,
                "multi_harness": mr,
                "solo_harness": sr,
                "multi_iters": iterations(MULTI_ROOT, multi_tid) if multi_tid else 0,
                "solo_iters": iterations(SOLO_ROOT, solo_tid),
                "multi_decision": "human_escalation" if multi_tid else "not_run",
                "solo_decision": final_decision(SOLO_ROOT, solo_tid),
            }
        )
    print(json.dumps({"multi_resolved": multi_res, "solo_resolved": solo_res, "rows": rows}, indent=2))


if __name__ == "__main__":
    main()
