from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class BenchmarkInstance:
    """External benchmark task (SWE-bench Lite, etc.)."""

    instance_id: str
    repo: str
    base_commit: str
    problem_statement: str
    fail_to_pass: tuple[str, ...]
    pass_to_pass: tuple[str, ...] = ()
    source: str = "external"
    category: str = "external"
    test_runner: str = "auto"

    def to_scenario(self) -> dict[str, Any]:
        targets = list(self.fail_to_pass)
        test_module = targets[0] if len(targets) == 1 else ""
        return {
            "id": self.instance_id,
            "issue_number": 0,
            "test_module": test_module,
            "test_targets": targets,
            "test_runner": self._resolved_runner(),
            "category": self.category,
            "issue_file": "",
            "source": self.source,
            "problem_statement": self.problem_statement,
        }

    def _resolved_runner(self) -> str:
        return infer_test_runner(self.fail_to_pass, configured=self.test_runner)


def infer_test_runner(fail_to_pass: tuple[str, ...], *, configured: str = "auto") -> str:
    if configured in {"pytest", "unittest"}:
        return configured
    for target in fail_to_pass:
        if "::" in target or target.endswith(".py"):
            return "pytest"
    return "unittest"


def load_manifest_jsonl(path: Path) -> list[BenchmarkInstance]:
    instances: list[BenchmarkInstance] = []
    for line_no, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        payload = json.loads(line)
        if not isinstance(payload, dict):
            raise ValueError(f"{path}:{line_no}: expected JSON object per line")
        instances.append(_parse_instance_payload(payload, path=path, line_no=line_no))
    return instances


def resolve_instance(manifest_path: Path, instance_id: str) -> BenchmarkInstance | None:
    needle = instance_id.strip()
    if not needle:
        return None
    for inst in load_manifest_jsonl(manifest_path):
        if inst.instance_id == needle:
            return inst
    return None


def _parse_instance_payload(payload: dict[str, Any], *, path: Path, line_no: int) -> BenchmarkInstance:
    instance_id = str(payload.get("instance_id", "")).strip()
    repo = str(payload.get("repo", "")).strip()
    base_commit = str(payload.get("base_commit", "")).strip()
    problem_statement = str(payload.get("problem_statement", "")).strip()
    if not instance_id or not repo or not base_commit or not problem_statement:
        raise ValueError(
            f"{path}:{line_no}: instance_id, repo, base_commit, problem_statement are required"
        )
    fail_to_pass = _parse_test_list(payload.get("fail_to_pass"), field="fail_to_pass")
    if not fail_to_pass:
        raise ValueError(f"{path}:{line_no}: fail_to_pass must be a non-empty list")
    pass_to_pass = _parse_test_list(payload.get("pass_to_pass"), field="pass_to_pass")
    configured_runner = str(payload.get("test_runner", "auto")).strip().lower() or "auto"
    return BenchmarkInstance(
        instance_id=instance_id,
        repo=repo,
        base_commit=base_commit,
        problem_statement=problem_statement,
        fail_to_pass=fail_to_pass,
        pass_to_pass=pass_to_pass,
        source=str(payload.get("source", "external")).strip() or "external",
        category=str(payload.get("category", "external")).strip() or "external",
        test_runner=infer_test_runner(fail_to_pass, configured=configured_runner),
    )


def _parse_test_list(raw: object, *, field: str) -> tuple[str, ...]:
    if raw is None:
        return ()
    if isinstance(raw, str):
        parsed = json.loads(raw) if raw.startswith("[") else [raw]
    elif isinstance(raw, list):
        parsed = raw
    else:
        raise ValueError(f"{field} must be a list or JSON array string")
    out: list[str] = []
    for item in parsed:
        text = str(item).strip()
        if text:
            out.append(text)
    return tuple(out)
