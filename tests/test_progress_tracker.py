import unittest

from solo.policies.progress_tracker import ProgressTracker


class ProgressTrackerTests(unittest.TestCase):
    def test_phase_transitions(self) -> None:
        p = ProgressTracker(base_max_turns=30)
        self.assertEqual(p.phase, "explore")
        p.record_tool("apply_edit", {"ok": True})
        self.assertEqual(p.phase, "patch")
        p.record_tool(
            "run_tests",
            {"ok": True, "analysis": {"backend": "swebench", "resolved": True}},
        )
        self.assertEqual(p.phase, "verify")
        self.assertTrue(p.harness_resolved)

    def test_bonus_grant_when_patch_incomplete(self) -> None:
        p = ProgressTracker(base_max_turns=30, max_bonus_turns=15, bonus_per_grant=5)
        p.record_tool("apply_edit", {"ok": True})
        grant = p.try_grant_bonus(turn=30, effective_max=30)
        self.assertEqual(grant, 5)
        self.assertEqual(p.bonus_granted, 5)

    def test_no_bonus_without_edits(self) -> None:
        p = ProgressTracker(base_max_turns=30)
        self.assertEqual(p.try_grant_bonus(30, 30), 0)

    def test_early_stop_explore_trap(self) -> None:
        p = ProgressTracker(
            base_max_turns=30,
            explore_trap_min_turns=12,
            explore_trap_streak=8,
        )
        for _ in range(8):
            p.record_tool("read_file", {"ok": True})
            p.end_turn()
        self.assertFalse(p.should_early_stop(10))
        self.assertFalse(p.should_early_stop(12))
        for _ in range(6):
            p.record_tool("read_file", {"ok": True})
            p.end_turn()
        self.assertFalse(p.should_early_stop(30))
        self.assertTrue(p.should_early_stop(31))
        self.assertIn("explore_trap", p.early_stop_reason)

    def test_needs_auto_verify_near_budget_with_edit(self) -> None:
        p = ProgressTracker(base_max_turns=30)
        p.record_tool("apply_edit", {"ok": True})
        self.assertTrue(p.needs_auto_verify(turn=29, effective_max=30))
        self.assertTrue(p.needs_auto_verify(turn=30, effective_max=30))

    def test_f2p_improvement_tracked(self) -> None:
        p = ProgressTracker(base_max_turns=30)
        p.record_tool(
            "run_tests",
            {
                "ok": True,
                "analysis": {
                    "backend": "swebench",
                    "resolved": False,
                    "fail_to_pass_still_failing": ["a", "b"],
                },
            },
        )
        p.record_tool(
            "run_tests",
            {
                "ok": True,
                "analysis": {
                    "backend": "swebench",
                    "resolved": False,
                    "fail_to_pass_still_failing": ["a"],
                },
            },
        )
        self.assertEqual(p.last_f2p_remaining, 1)
        self.assertEqual(p.best_f2p_remaining, 1)


if __name__ == "__main__":
    unittest.main()
