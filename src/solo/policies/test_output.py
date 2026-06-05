from __future__ import annotations

import re
from typing import Any

from solo.policies.swebench_harness import (
    fail_to_pass_still_failing,
    parse_swebench_summary,
    pass_to_pass_regressions,
)


def summarize_test_observation(result: dict[str, Any]) -> dict[str, Any]:
    """Turn raw test runner output into structured feedback for the agent."""
    stdout = str(result.get("stdout") or "")
    stderr = str(result.get("stderr") or "")
    merged = f"{stdout}\n{stderr}"

    summary = parse_swebench_summary(stdout)
    if summary is not None:
        return {
            "backend": "swebench",
            "resolved": bool(summary.get("resolved")),
            "fail_to_pass_still_failing": fail_to_pass_still_failing(summary),
            "pass_to_pass_regressions": pass_to_pass_regressions(summary),
            "patch_successfully_applied": summary.get("patch_successfully_applied"),
            "report_path": summary.get("report_path"),
            "human_summary": _harness_human_summary(summary),
        }

    pytest_failures = _extract_pytest_failures(merged)
    assertion_errors = _extract_assertion_errors(merged)
    unittest_failures = _extract_unittest_failures(merged)
    return {
        "backend": "local",
        "passed": bool(result.get("passed")),
        "exit_code": result.get("exit_code"),
        "pytest_failures": pytest_failures,
        "assertion_errors": assertion_errors,
        "unittest_failures": unittest_failures,
        "human_summary": _local_human_summary(result, pytest_failures, assertion_errors),
    }


def _harness_human_summary(summary: dict[str, Any]) -> str:
    if summary.get("resolved"):
        return "SWE-bench harness: instance RESOLVED."
    f2p = fail_to_pass_still_failing(summary)
    p2p = pass_to_pass_regressions(summary)
    parts = ["SWE-bench harness: instance NOT resolved."]
    if f2p:
        parts.append(f"FAIL_TO_PASS still failing ({len(f2p)}): " + "; ".join(f2p[:6]))
    if p2p:
        parts.append(f"PASS_TO_PASS regressions ({len(p2p)}): " + "; ".join(p2p[:4]))
    return " ".join(parts)


def _local_human_summary(
    result: dict[str, Any],
    pytest_failures: list[str],
    assertion_errors: list[str],
) -> str:
    if bool(result.get("passed")):
        return "Local tests passed."
    if assertion_errors:
        return "Assertion failures: " + " | ".join(assertion_errors[:3])
    if pytest_failures:
        return "Pytest failures: " + "; ".join(pytest_failures[:6])
    return "Local tests failed (see stderr)."


def _extract_pytest_failures(text: str) -> list[str]:
    failures: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("FAILED "):
            failures.append(stripped.removeprefix("FAILED ").split(" - ", 1)[0].strip())
        m = re.match(r"^=+\s*FAILURES\s*=+", stripped)
        if m:
            continue
    return failures[:24]


def _extract_assertion_errors(text: str) -> list[str]:
    errors: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("AssertionError:") or stripped.startswith("E   AssertionError:"):
            errors.append(stripped.removeprefix("E   ").strip()[:300])
        if "assert " in stripped.lower() and ("==" in stripped or "!=" in stripped):
            if len(stripped) < 320:
                errors.append(stripped)
    return errors[:12]


def _extract_unittest_failures(text: str) -> list[str]:
    labels: list[str] = []
    for line in text.splitlines():
        m = re.match(r"^(FAIL|ERROR):\s*(.+)$", line.strip())
        if m:
            labels.append(m.group(2).strip())
    return labels[:24]
