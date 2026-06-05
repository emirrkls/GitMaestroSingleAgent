from __future__ import annotations

import json
import re
from typing import Any


def parse_swebench_summary(stdout: str) -> dict[str, Any] | None:
    """Parse the JSON summary TestRunner embeds as the first line of stdout."""
    text = (stdout or "").strip()
    if not text:
        return None
    for candidate in (text.split("\n", 1)[0].strip(), text):
        if not candidate.startswith("{"):
            continue
        try:
            payload = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict) and payload.get("backend") == "swebench":
            return payload
    match = re.search(r'\{[^{}]*"backend"\s*:\s*"swebench"[^{}]*\}', text)
    if match:
        try:
            payload = json.loads(match.group(0))
            if isinstance(payload, dict):
                return payload
        except json.JSONDecodeError:
            return None
    return None


def tests_status_buckets(summary: dict[str, Any] | None) -> dict[str, dict[str, list[str]]]:
    empty = {"success": [], "failure": []}
    if not summary:
        return {k: dict(empty) for k in ("FAIL_TO_PASS", "PASS_TO_PASS", "FAIL_TO_FAIL", "PASS_TO_FAIL")}
    raw = summary.get("tests_status")
    if not isinstance(raw, dict):
        return {k: dict(empty) for k in ("FAIL_TO_PASS", "PASS_TO_PASS", "FAIL_TO_FAIL", "PASS_TO_FAIL")}
    out: dict[str, dict[str, list[str]]] = {}
    for bucket in ("FAIL_TO_PASS", "PASS_TO_PASS", "FAIL_TO_FAIL", "PASS_TO_FAIL"):
        entry = raw.get(bucket)
        if not isinstance(entry, dict):
            out[bucket] = dict(empty)
            continue
        success = [str(x).strip() for x in entry.get("success", []) if str(x).strip()]
        failure = [str(x).strip() for x in entry.get("failure", []) if str(x).strip()]
        out[bucket] = {"success": success, "failure": failure}
    return out


def pass_to_pass_regressions(summary: dict[str, Any] | None) -> list[str]:
    return sorted(tests_status_buckets(summary)["PASS_TO_PASS"]["failure"])


def fail_to_pass_still_failing(summary: dict[str, Any] | None) -> list[str]:
    return sorted(tests_status_buckets(summary)["FAIL_TO_PASS"]["failure"])
