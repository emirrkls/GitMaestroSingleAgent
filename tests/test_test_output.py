import unittest

from solo.policies.test_output import summarize_test_observation
from solo.policies.test_targets import benchmark_target_commands


class TestOutputTests(unittest.TestCase):
    def test_summarize_swebench_stdout(self) -> None:
        stdout = (
            '{"backend": "swebench", "resolved": false, "tests_status": '
            '{"FAIL_TO_PASS": {"success": [], "failure": ["a::test_x"]}, '
            '"PASS_TO_PASS": {"success": ["b::test_y"], "failure": []}}}\n'
        )
        obs = summarize_test_observation({"stdout": stdout, "stderr": "", "passed": False})
        self.assertEqual(obs["backend"], "swebench")
        self.assertFalse(obs["resolved"])
        self.assertIn("a::test_x", obs["fail_to_pass_still_failing"])

    def test_benchmark_target_commands_pytest(self) -> None:
        ctx = {
            "benchmark_scenario": {
                "test_targets": ["pkg/test_foo.py::test_bar"],
                "test_runner": "pytest",
            }
        }
        cmds = benchmark_target_commands(ctx)
        self.assertEqual(len(cmds), 1)
        self.assertIn("pytest", cmds[0])
        self.assertIn("test_foo.py::test_bar", cmds[0])


if __name__ == "__main__":
    unittest.main()
