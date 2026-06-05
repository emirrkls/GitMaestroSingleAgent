import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from solo.providers.test_runner import TestRunner


class SwebenchCommandPolicyTests(unittest.TestCase):
    def _runner(self, tmp: str) -> TestRunner:
        root = Path(tmp)
        return TestRunner(
            repo_path=root,
            allowed_prefixes=["python -m pytest", "pytest", "python -m unittest"],
            backend="swebench",
            benchmark_instance_id="pytest-dev__pytest-11148",
            benchmark_source="swe",
            benchmark_context={
                "benchmark_scenario": {
                    "test_targets": [
                        "testing/test_pathlib.py::TestImportPath::test_remembers_previous_imports",
                    ],
                    "test_runner": "pytest",
                }
            },
        )

    def test_empty_command_routes_to_harness(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = self._runner(td)
            with patch.object(runner, "_run_swebench_harness", return_value={"passed": True}) as harness:
                result = runner.run("")
                harness.assert_called_once()
                self.assertTrue(result["passed"])

    def test_git_log_blocked_without_harness(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = self._runner(td)
            with patch.object(runner, "_run_swebench_harness") as harness:
                result = runner.run("git log --oneline -20")
                harness.assert_not_called()
                self.assertEqual(result["exit_code"], 126)
                self.assertIn("blocked", result["stderr"].lower())

    def test_collect_only_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = self._runner(td)
            with patch.object(runner, "_run_swebench_harness") as harness:
                with patch.object(runner, "_run_local_test") as local:
                    result = runner.run("pytest --collect-only testing/test_pathlib.py -q")
                    harness.assert_not_called()
                    local.assert_not_called()
                    self.assertEqual(result["exit_code"], 126)

    def test_pytest_runs_local_not_harness(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = self._runner(td)
            with patch.object(runner, "_run_swebench_harness") as harness:
                with patch.object(
                    runner,
                    "_run_local_test",
                    return_value={"passed": False, "exit_code": 1, "stdout": "fail", "stderr": ""},
                ) as local:
                    runner.run("python -m pytest testing/test_foo.py -x")
                    harness.assert_not_called()
                    local.assert_called_once()


if __name__ == "__main__":
    unittest.main()
