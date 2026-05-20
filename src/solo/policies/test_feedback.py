from __future__ import annotations

import re
from typing import Any, TypedDict


class TestComparisonResult(TypedDict):
    no_regression: bool
    baseline_failures: list[str]
    new_failures: list[str]
    fixed_by_patch: list[str]
    summary: str


def extract_unittest_failure_labels(stderr: str) -> list[str]:
    labels: list[str] = []
    for line in stderr.splitlines():
        m = re.match(r"^(FAIL|ERROR):\s*(.+)$", line.strip())
        if m:
            labels.append(m.group(2).strip())
    return labels[:24]


def compare_test_results(
    baseline: dict[str, Any] | None,
    post_patch: dict[str, Any],
) -> TestComparisonResult:
    post_passed = bool(post_patch.get("passed"))
    post_labels = set(extract_unittest_failure_labels(str(post_patch.get("stderr") or "")))

    if baseline is None or bool(baseline.get("passed")):
        no_regression = post_passed
        summary = (
            "Baseline clean; post-patch tests passed."
            if post_passed
            else "Baseline clean; post-patch tests failed."
        )
        return {
            "no_regression": no_regression,
            "baseline_failures": [],
            "new_failures": sorted(post_labels),
            "fixed_by_patch": [],
            "summary": summary,
        }

    baseline_labels = set(extract_unittest_failure_labels(str(baseline.get("stderr") or "")))
    new_failures = sorted(post_labels - baseline_labels)
    fixed_by_patch = sorted(baseline_labels - post_labels)
    no_regression = len(new_failures) == 0
    summary = (
        f"No regression vs baseline. Pre-existing failures={len(baseline_labels)}, "
        f"new_failures={len(new_failures)}, fixed_by_patch={len(fixed_by_patch)}."
        if no_regression
        else f"Regression detected: {len(new_failures)} new failure(s) vs baseline."
    )
    return {
        "no_regression": no_regression,
        "baseline_failures": sorted(baseline_labels),
        "new_failures": new_failures,
        "fixed_by_patch": fixed_by_patch,
        "summary": summary,
    }
