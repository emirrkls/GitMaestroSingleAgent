#!/usr/bin/env python3
"""Summarize reject runs: tool flow, edits, tests, harness, exit reason."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

SOLO_ROOT = Path(__file__).resolve().parents[1]

RUNS = [
    ("pylint-dev__pylint-6506", "flash", "20260604-232806-22ce523d"),
    ("pylint-dev__pylint-6506", "pro", "20260605-095832-410f677e"),
    ("pytest-dev__pytest-11148", "flash", "20260604-234451-93bd63b8"),
    ("pytest-dev__pytest-11148", "pro", "20260605-101734-9a323cbd"),
    ("scikit-learn__scikit-learn-10508", "flash", "20260605-000232-eca08b6e"),
    ("scikit-learn__scikit-learn-10508", "pro", "20260605-103022-757efcaf"),
    ("sphinx-doc__sphinx-10325", "flash", "20260605-004907-67ee2dfa"),
    ("sphinx-doc__sphinx-10451", "flash", "20260605-010116-812e9c65"),
    ("sphinx-doc__sphinx-10451", "pro", "20260605-110902-c57bbb8a"),
    ("sympy__sympy-11870", "flash", "20260605-010632-44d9864e"),
    ("sympy__sympy-11870", "pro", "20260605-111619-eead6732"),
    ("sympy__sympy-11897", "flash", "20260605-010957-6b5f359e"),
    ("sympy__sympy-11897", "pro", "20260605-113839-be3268a7"),
]


def _harness_from_stdout(stdout: str) -> bool | None:
    if '"resolved": true' in stdout:
        return True
    if '"resolved": false' in stdout:
        return False
    return None


def analyze(task_id: str) -> dict:
    run_dir = SOLO_ROOT / "runs" / task_id
    events_path = run_dir / "events.jsonl"
    meta = json.loads((run_dir / "run_meta.json").read_text(encoding="utf-8"))

    tools: list[str] = []
    edits_ok = 0
    edits_fail = 0
    edit_errors: list[str] = []
    tests: list[dict] = []
    harness_events: list[dict] = []
    finish_tool = False
    final_decision = None
    iterations = None
    rationale = ""
    trace: list[str] = []

    for line in events_path.read_text(encoding="utf-8").splitlines():
        ev = json.loads(line)
        etype = ev.get("type")
        content = ev.get("content") or {}
        if etype == "action":
            tool = content.get("tool") or content.get("action")
            if tool:
                tools.append(str(tool))
        elif etype == "observation":
            turn = content.get("turn")
            if content.get("finish"):
                finish_tool = True
            err = content.get("error") or ""
            if "snippet" in str(err).lower() or "not_found" in str(err).lower():
                edits_fail += 1
                edit_errors.append(str(err)[:120])
            if content.get("ok") and content.get("applied"):
                edits_ok += 1
            stdout = str(content.get("stdout") or "")
            analysis = content.get("analysis")
            if content.get("command"):
                resolved = _harness_from_stdout(stdout)
                if resolved is None and isinstance(analysis, dict):
                    resolved = analysis.get("resolved")
                is_harness = (
                    "swebench" in stdout
                    or (isinstance(analysis, dict) and analysis.get("backend") == "swebench")
                )
                entry = {
                    "turn": turn,
                    "passed": content.get("passed"),
                    "resolved": resolved,
                    "harness": is_harness,
                    "cmd": str(content.get("command", ""))[:100],
                }
                tests.append(entry)
                if is_harness:
                    harness_events.append(entry)
        elif etype == "decision":
            final_decision = content.get("final_decision")
            iterations = content.get("iterations")
            rationale = str(content.get("rationale") or "")

    trace_path = run_dir / "decision_trace.md"
    if trace_path.is_file():
        trace = [
            ln.strip()
            for ln in trace_path.read_text(encoding="utf-8").splitlines()
            if ln.strip()
        ][-8:]

    last_harness = harness_events[-1] if harness_events else None
    any_harness_pass = any(h.get("resolved") for h in harness_events)

    # Classify reject reason
    if finish_tool:
        reason = "agent_finish_reject"
    elif rationale and "max_iterations" in rationale:
        reason = "budget_exhausted"
    elif any_harness_pass:
        reason = "budget_exhausted_after_harness_pass"
    else:
        reason = "budget_exhausted_no_harness_pass"

    return {
        "task_id": task_id,
        "model": meta.get("model", ""),
        "max_iterations": meta.get("max_iterations"),
        "final_decision": final_decision,
        "iterations": iterations,
        "reject_reason": reason,
        "tool_counts": dict(Counter(tools)),
        "tool_tail": tools[-15:],
        "edits_ok": edits_ok,
        "edits_fail": edits_fail,
        "edit_errors_sample": edit_errors[:3],
        "test_runs": len(tests),
        "harness_runs": len(harness_events),
        "last_harness": last_harness,
        "any_harness_pass": any_harness_pass,
        "trace_tail": trace,
    }


def main() -> None:
    rows = []
    for inst, cohort, tid in RUNS:
        a = analyze(tid)
        a["instance"] = inst
        a["cohort"] = cohort
        rows.append(a)
        print(f"\n=== {inst} ({cohort}) {tid} ===")
        print(f"  model={a['model']} iters={a['iterations']}/{a['max_iterations']}")
        print(f"  reject_reason={a['reject_reason']} harness_pass={a['any_harness_pass']}")
        print(f"  tools={a['tool_counts']}")
        print(f"  edits ok/fail={a['edits_ok']}/{a['edits_fail']}")
        print(f"  harness_runs={a['harness_runs']} last_harness={a['last_harness']}")
        print(f"  tail={a['tool_tail']}")
        if a["trace_tail"]:
            print("  trace:", " | ".join(a["trace_tail"][-4:]))

    out = SOLO_ROOT / "runs" / "reject_run_analysis.json"
    out.write_text(json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nWrote {out}")


if __name__ == "__main__":
    main()
