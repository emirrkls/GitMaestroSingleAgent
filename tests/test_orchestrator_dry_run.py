import tempfile
import unittest
from pathlib import Path

from solo.config.settings import load_config
from solo.core.orchestrator import SoloOrchestrator


class SoloOrchestratorDryRunTests(unittest.TestCase):
    def _write_config(self, path: Path, *, github_enabled: bool = True) -> None:
        path.write_text(
            "\n".join(
                [
                    "models:",
                    "  default: gemini-2.5-flash",
                    "runtime:",
                    "  mock_llm: true",
                    "  max_iterations: 5",
                    "  allow_commit: false",
                    "  allow_push: false",
                    f"  github_enabled: {'true' if github_enabled else 'false'}",
                    '  test_command_allowlist: ["python -m unittest"]',
                ]
            ),
            encoding="utf-8",
        )

    def test_writes_core_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            config_path = tmp_path / "config.yaml"
            self._write_config(config_path)
            config = load_config(config_path=config_path)
            orchestrator = SoloOrchestrator(repo_path=tmp_path, config=config)
            state = orchestrator.run(repo_ref="octo/demo", issue_ref="security-crash-1")

            self.assertTrue((state.run_dir / "events.jsonl").exists())
            self.assertTrue((state.run_dir / "run_meta.json").exists())
            self.assertTrue((state.run_dir / "pr_draft.md").exists())
            events = (state.run_dir / "events.jsonl").read_text(encoding="utf-8")
            self.assertIn('"sender": "Agent"', events)
            self.assertIn('"type": "action"', events)

    def test_ambiguous_issue_escalates(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            config_path = tmp_path / "config.yaml"
            self._write_config(config_path, github_enabled=False)
            config = load_config(config_path=config_path)
            orchestrator = SoloOrchestrator(repo_path=tmp_path, config=config)
            state = orchestrator.run(repo_ref="octo/demo", issue_ref="12")
            self.assertEqual(state.final_decision, "human_escalation")
            events = (state.run_dir / "events.jsonl").read_text(encoding="utf-8")
            self.assertIn('"type": "escalation"', events)


if __name__ == "__main__":
    unittest.main()
