import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from solo.agent.fixer import FixerAgent, _harness_resolved, _turn_budget_nudge
from solo.config.settings import AppConfig, ModelConfig, RuntimeConfig
from solo.core.state import RunState


def _runtime(**overrides: object) -> RuntimeConfig:
    base = {
        "mock_llm": True,
        "max_iterations": 30,
        "allow_commit": True,
        "allow_push": False,
        "test_timeout_seconds": 120,
        "test_command_allowlist": ["python -m pytest"],
        "test_backend": "auto",
        "swebench_command": "",
        "swebench_dataset_name": "SWE-bench/SWE-bench_Lite",
        "swebench_split": "test",
        "swebench_max_workers": 1,
        "swebench_timeout_seconds": 1800,
        "swebench_run_id_prefix": "solo-test",
        "swebench_model_name": "solo-test",
        "github_enabled": False,
        "allow_pr_draft": False,
        "branch_prefix": "solo/test",
        "llm_backend": "hybrid",
        "use_tool_calling": True,
        "ollama_base_url": "http://127.0.0.1:11434/v1",
        "ollama_max_tokens": 8192,
        "ollama_think": False,
        "ollama_timeout_seconds": 600,
        "test_baseline_before_patch": False,
        "patch_strategy_max_diff_lines": 600,
        "patch_strategy_max_diff_bytes": 100_000,
        "read_file_max_chars": 12_000,
        "list_files_max": 120,
        "nvidia_base_url": "https://example.com",
        "nvidia_timeout_seconds": 180,
        "nvidia_max_tokens": 4096,
        "nvidia_rpm_limit": 0,
        "nvidia_rpm_overrides": {},
        "deepseek_base_url": "https://api.deepseek.com/v1",
        "deepseek_timeout_seconds": 300,
        "deepseek_max_tokens": 8192,
        "deepseek_rpm_limit": 0,
        "deepseek_rpm_overrides": {},
        "deepseek_max_retries": 3,
        "deepseek_initial_backoff": 2.0,
        "harness_cooldown_seconds": 120,
        "auto_finish_on_harness_pass": True,
        "progress_adaptive_budget": True,
        "progress_max_bonus_turns": 15,
        "progress_bonus_per_grant": 5,
        "progress_explore_trap_min_turns": 12,
        "progress_explore_trap_streak": 8,
        "progress_auto_verify_at_budget": True,
    }
    base.update(overrides)
    return RuntimeConfig(**base)  # type: ignore[arg-type]


class FixerWorkflowTests(unittest.TestCase):
    def test_harness_resolved_from_analysis(self) -> None:
        obs = {"analysis": {"backend": "swebench", "resolved": True}}
        self.assertTrue(_harness_resolved(obs))

    def test_turn_budget_nudge_only_when_low(self) -> None:
        self.assertIsNone(_turn_budget_nudge(10, 30))
        self.assertIn("remaining", _turn_budget_nudge(28, 30) or "")

    def test_auto_finish_after_harness_pass(self) -> None:
        config = AppConfig(models=ModelConfig(default="deepseek/deepseek-v4-flash"), runtime=_runtime())
        fixer = FixerAgent(MagicMock(), "deepseek/deepseek-v4-flash", config, MagicMock(), MagicMock())
        state = RunState(
            task_id="t1",
            repo="r",
            issue_ref="i",
            run_dir=Path(tempfile.gettempdir()),
            complexity="low",
        )
        observation = {
            "ok": True,
            "analysis": {"backend": "swebench", "resolved": True, "human_summary": "resolved"},
        }
        finish = fixer._maybe_auto_finish_from_harness(state, 30, observation)
        self.assertIsNotNone(finish)
        assert finish is not None
        self.assertEqual(finish["final_decision"], "commit_ready")

    def test_budget_exhausted_upgrades_when_harness_passed(self) -> None:
        config = AppConfig(models=ModelConfig(default="deepseek/deepseek-v4-flash"), runtime=_runtime())
        fixer = FixerAgent(MagicMock(), "deepseek/deepseek-v4-flash", config, MagicMock(), MagicMock())
        state = RunState(
            task_id="t1",
            repo="r",
            issue_ref="i",
            run_dir=Path(tempfile.gettempdir()),
            complexity="low",
        )
        state.context["test_result"] = {
            "analysis": {"backend": "swebench", "resolved": True},
        }
        finish = fixer._budget_exhausted(30, state)
        self.assertEqual(finish["final_decision"], "commit_ready")


if __name__ == "__main__":
    unittest.main()
