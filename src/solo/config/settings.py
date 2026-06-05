from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    import yaml  # type: ignore[import-not-found]
except Exception:
    yaml = None


@dataclass(slots=True)
class RuntimeConfig:
    mock_llm: bool
    max_iterations: int
    allow_commit: bool
    allow_push: bool
    test_timeout_seconds: int
    test_command_allowlist: list[str]
    test_backend: str
    swebench_command: str
    swebench_dataset_name: str
    swebench_split: str
    swebench_max_workers: int
    swebench_timeout_seconds: int
    swebench_run_id_prefix: str
    swebench_model_name: str
    github_enabled: bool
    allow_pr_draft: bool
    branch_prefix: str
    llm_backend: str
    use_tool_calling: bool
    ollama_base_url: str
    ollama_max_tokens: int
    ollama_think: bool | str
    ollama_timeout_seconds: int
    test_baseline_before_patch: bool
    patch_strategy_max_diff_lines: int
    patch_strategy_max_diff_bytes: int
    read_file_max_chars: int
    list_files_max: int
    nvidia_base_url: str
    nvidia_timeout_seconds: int
    nvidia_max_tokens: int
    nvidia_rpm_limit: int
    nvidia_rpm_overrides: dict[str, int]
    deepseek_base_url: str
    deepseek_timeout_seconds: int
    deepseek_max_tokens: int
    deepseek_rpm_limit: int
    deepseek_rpm_overrides: dict[str, int]
    deepseek_max_retries: int
    deepseek_initial_backoff: float
    harness_cooldown_seconds: int
    auto_finish_on_harness_pass: bool
    progress_adaptive_budget: bool
    progress_max_bonus_turns: int
    progress_bonus_per_grant: int
    progress_explore_trap_min_turns: int
    progress_explore_trap_streak: int
    progress_auto_verify_at_budget: bool


@dataclass(slots=True)
class ModelConfig:
    default: str


@dataclass(slots=True)
class AppConfig:
    models: ModelConfig
    runtime: RuntimeConfig


def load_env_file(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        striped = line.strip()
        if not striped or striped.startswith("#") or "=" not in striped:
            continue
        key, value = striped.split("=", 1)
        os.environ[key.strip()] = value.strip()


def load_config(config_path: Path, env_path: Path | None = None) -> AppConfig:
    if env_path:
        load_env_file(env_path)

    raw_config = config_path.read_text(encoding="utf-8")
    if yaml is not None:
        payload: dict[str, Any] = yaml.safe_load(raw_config) or {}
    else:
        payload = _parse_minimal_yaml(raw_config)

    models = payload.get("models", {})
    runtime = payload.get("runtime", {})

    env_mock = os.getenv("MOCK_LLM")
    mock_llm = runtime.get("mock_llm", True)
    if env_mock is not None:
        mock_llm = env_mock.lower() == "true"

    return AppConfig(
        models=ModelConfig(default=models.get("default", "gemini-2.5-flash")),
        runtime=RuntimeConfig(
            mock_llm=bool(mock_llm),
            max_iterations=int(runtime.get("max_iterations", 25)),
            allow_commit=bool(runtime.get("allow_commit", False)),
            allow_push=bool(runtime.get("allow_push", False)),
            test_timeout_seconds=int(runtime.get("test_timeout_seconds", 120)),
            test_command_allowlist=list(
                runtime.get(
                    "test_command_allowlist",
                    ["python -m unittest", "pytest", "python -m pytest"],
                )
            ),
            test_backend=str(runtime.get("test_backend", "local")).strip().lower(),
            swebench_command=str(
                runtime.get(
                    "swebench_command",
                    "python -m swebench.harness.run_evaluation",
                )
            ).strip(),
            swebench_dataset_name=str(
                runtime.get("swebench_dataset_name", "SWE-bench/SWE-bench_Lite")
            ).strip(),
            swebench_split=str(runtime.get("swebench_split", "test")).strip(),
            swebench_max_workers=max(1, int(runtime.get("swebench_max_workers", 1))),
            swebench_timeout_seconds=max(
                60, int(runtime.get("swebench_timeout_seconds", 1800))
            ),
            swebench_run_id_prefix=str(
                runtime.get("swebench_run_id_prefix", "solo-inline")
            ).strip(),
            swebench_model_name=str(runtime.get("swebench_model_name", "solo")).strip(),
            github_enabled=bool(runtime.get("github_enabled", True)),
            allow_pr_draft=bool(runtime.get("allow_pr_draft", False)),
            branch_prefix=str(runtime.get("branch_prefix", "solo/issue")),
            llm_backend=str(runtime.get("llm_backend", "cloud")).strip().lower(),
            use_tool_calling=bool(runtime.get("use_tool_calling", True)),
            ollama_base_url=str(runtime.get("ollama_base_url", "http://127.0.0.1:11434/v1")).strip(),
            ollama_max_tokens=int(runtime.get("ollama_max_tokens", 8192)),
            ollama_think=_coerce_ollama_think(runtime.get("ollama_think", False)),
            ollama_timeout_seconds=max(60, int(runtime.get("ollama_timeout_seconds", 600))),
            test_baseline_before_patch=bool(runtime.get("test_baseline_before_patch", True)),
            patch_strategy_max_diff_lines=max(20, int(runtime.get("patch_strategy_max_diff_lines", 600))),
            patch_strategy_max_diff_bytes=max(1000, int(runtime.get("patch_strategy_max_diff_bytes", 100_000))),
            read_file_max_chars=max(1000, int(runtime.get("read_file_max_chars", 12_000))),
            list_files_max=max(10, int(runtime.get("list_files_max", 120))),
            nvidia_base_url=str(
                runtime.get("nvidia_base_url", "https://integrate.api.nvidia.com/v1")
            ).strip(),
            nvidia_timeout_seconds=max(60, int(runtime.get("nvidia_timeout_seconds", 180))),
            nvidia_max_tokens=max(256, int(runtime.get("nvidia_max_tokens", 4096))),
            nvidia_rpm_limit=max(0, int(runtime.get("nvidia_rpm_limit", 0))),
            nvidia_rpm_overrides={
                str(k): max(0, int(v))
                for k, v in (runtime.get("nvidia_rpm_overrides") or {}).items()
            },
            deepseek_base_url=str(
                runtime.get("deepseek_base_url", "https://api.deepseek.com/v1")
            ).strip(),
            deepseek_timeout_seconds=max(60, int(runtime.get("deepseek_timeout_seconds", 300))),
            deepseek_max_tokens=max(256, int(runtime.get("deepseek_max_tokens", 8192))),
            deepseek_rpm_limit=max(0, int(runtime.get("deepseek_rpm_limit", 0))),
            deepseek_rpm_overrides={
                str(k): max(0, int(v))
                for k, v in (runtime.get("deepseek_rpm_overrides") or {}).items()
            },
            deepseek_max_retries=max(0, int(runtime.get("deepseek_max_retries", 3))),
            deepseek_initial_backoff=max(0.5, float(runtime.get("deepseek_initial_backoff", 2.0))),
            harness_cooldown_seconds=max(0, int(runtime.get("harness_cooldown_seconds", 120))),
            auto_finish_on_harness_pass=bool(runtime.get("auto_finish_on_harness_pass", True)),
            progress_adaptive_budget=bool(runtime.get("progress_adaptive_budget", True)),
            progress_max_bonus_turns=max(0, int(runtime.get("progress_max_bonus_turns", 15))),
            progress_bonus_per_grant=max(1, int(runtime.get("progress_bonus_per_grant", 5))),
            progress_explore_trap_min_turns=max(
                1, int(runtime.get("progress_explore_trap_min_turns", 12))
            ),
            progress_explore_trap_streak=max(
                1, int(runtime.get("progress_explore_trap_streak", 8))
            ),
            progress_auto_verify_at_budget=bool(
                runtime.get("progress_auto_verify_at_budget", True)
            ),
        ),
    )


def _coerce_ollama_think(raw: object) -> bool | str:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        s = raw.strip().lower()
        if s in ("true", "1", "yes", "on"):
            return True
        if s in ("false", "0", "no", "off", ""):
            return False
        if s in ("low", "medium", "high"):
            return s
    return False


def _parse_minimal_yaml(raw: str) -> dict[str, Any]:
    result: dict[str, Any] = {"models": {}, "runtime": {}}
    section: str | None = None
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.endswith(":") and not stripped.startswith("-"):
            section = stripped[:-1]
            if section not in result:
                result[section] = {}
            continue
        if ":" not in stripped or section is None:
            continue
        key, value = (part.strip() for part in stripped.split(":", 1))
        parsed: Any = value.strip('"').strip("'")
        if parsed.lower() in ("true", "false"):
            parsed = parsed.lower() == "true"
        elif parsed.isdigit():
            parsed = int(parsed)
        elif parsed.startswith("[") and parsed.endswith("]"):
            items = [x.strip().strip('"').strip("'") for x in parsed[1:-1].split(",") if x.strip()]
            parsed = items
        result[section][key] = parsed
    return result
