from __future__ import annotations

import shlex
from typing import Any


def benchmark_target_commands(context: dict[str, object]) -> list[str]:
    """Build locked pytest/unittest commands from benchmark scenario targets."""
    scenario = context.get("benchmark_scenario")
    if not isinstance(scenario, dict):
        return []
    raw = scenario.get("test_targets")
    if not isinstance(raw, list):
        return []
    targets = [str(x).strip() for x in raw if str(x).strip()]
    if not targets:
        return []
    runner = str(scenario.get("test_runner", "")).strip().lower()
    use_pytest = runner == "pytest" or any("::" in t for t in targets)
    if use_pytest:
        quoted = " ".join(shlex.quote(t) for t in targets[:8])
        return [f"python -m pytest -x {quoted}"]
    return ["python -m unittest " + " ".join(targets[:8])]
