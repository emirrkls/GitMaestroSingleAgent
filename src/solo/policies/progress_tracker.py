from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

Phase = Literal["explore", "patch", "verify"]


@dataclass(slots=True)
class ProgressTracker:
    """Cursor-style progress signals for adaptive turn budget."""

    base_max_turns: int
    adaptive_budget: bool = True
    max_bonus_turns: int = 15
    bonus_per_grant: int = 5
    explore_trap_min_turns: int = 12
    explore_trap_streak: int = 8
    auto_verify_at_budget: bool = True

    edits_ok: int = 0
    edits_fail: int = 0
    harness_runs: int = 0
    harness_resolved: bool = False
    local_tests_passed: int = 0
    last_f2p_remaining: int | None = None
    best_f2p_remaining: int | None = None
    no_progress_streak: int = 0
    bonus_granted: int = 0
    last_harness_turn: int | None = None
    edits_since_last_harness: int = 0
    last_turn_had_ok_edit: bool = False
    _turn_had_progress: bool = False
    early_stop_reason: str = ""
    _events: list[str] = field(default_factory=list)

    @property
    def hard_ceiling(self) -> int:
        return self.base_max_turns + self.max_bonus_turns

    @property
    def phase(self) -> Phase:
        if self.harness_resolved:
            return "verify"
        if self.edits_ok > 0:
            return "patch"
        return "explore"

    @property
    def score(self) -> float:
        if self.harness_resolved:
            return 1.0
        parts = 0.0
        if self.edits_ok > 0:
            parts += min(0.35, 0.12 * self.edits_ok)
        if self.harness_runs > 0:
            parts += 0.15
        if self.last_f2p_remaining is not None:
            if self.last_f2p_remaining == 0:
                parts += 0.35
            elif self.best_f2p_remaining is not None and self.best_f2p_remaining > 0:
                parts += max(0.0, 0.25 * (1.0 - self.last_f2p_remaining / max(self.best_f2p_remaining, 1)))
        if self.local_tests_passed > 0:
            parts += min(0.15, 0.05 * self.local_tests_passed)
        return min(1.0, parts)

    def record_tool(self, tool_name: str, observation: dict[str, Any]) -> None:
        self.last_turn_had_ok_edit = False
        progress = False

        if tool_name in ("apply_edit", "apply_unified_diff"):
            if observation.get("ok"):
                self.edits_ok += 1
                self.edits_since_last_harness += 1
                self.last_turn_had_ok_edit = True
                progress = True
                self._events.append(f"edit_ok (total={self.edits_ok})")
            else:
                self.edits_fail += 1
        elif tool_name == "run_tests" and observation.get("ok"):
            self.harness_runs += 1
            self.edits_since_last_harness = 0
            analysis = observation.get("analysis")
            if isinstance(analysis, dict) and analysis.get("backend") == "swebench":
                if analysis.get("resolved"):
                    self.harness_resolved = True
                    progress = True
                    self._events.append("harness_resolved")
                f2p = analysis.get("fail_to_pass_still_failing") or []
                count = len(f2p) if isinstance(f2p, list) else 0
                if self.best_f2p_remaining is None or count < self.best_f2p_remaining:
                    if self.last_f2p_remaining is not None and count < self.last_f2p_remaining:
                        progress = True
                        self._events.append(f"f2p_improved {self.last_f2p_remaining}->{count}")
                    self.best_f2p_remaining = count if self.best_f2p_remaining is None else min(self.best_f2p_remaining, count)
                self.last_f2p_remaining = count
            elif observation.get("passed") or (isinstance(analysis, dict) and analysis.get("passed")):
                self.local_tests_passed += 1
                progress = True

        if progress:
            self._turn_had_progress = True

    def end_turn(self) -> None:
        """Call once per LLM turn; streak counts turns, not individual tool calls."""
        if self._turn_had_progress:
            self.no_progress_streak = 0
        else:
            self.no_progress_streak += 1
        self._turn_had_progress = False

    def mark_harness_turn(self, turn: int) -> None:
        self.last_harness_turn = turn

    def should_early_stop(self, turn: int) -> bool:
        if not self.adaptive_budget:
            return False
        if self.edits_ok > 0 or self.harness_resolved:
            return False
        # Allow full base budget for exploration before cutting a run short.
        if turn <= self.base_max_turns:
            return False
        if turn < self.explore_trap_min_turns:
            return False
        if self.no_progress_streak >= self.explore_trap_streak:
            self.early_stop_reason = (
                f"explore_trap: {self.no_progress_streak} LLM turns without edits or harness progress"
            )
            return True
        return False

    def try_grant_bonus(self, turn: int, effective_max: int) -> int:
        if not self.adaptive_budget:
            return 0
        if turn < effective_max:
            return 0
        if self.harness_resolved:
            return 0
        if self.bonus_granted >= self.max_bonus_turns:
            return 0
        if self.edits_ok < 1:
            return 0
        if effective_max >= self.hard_ceiling:
            return 0

        remaining_pool = self.max_bonus_turns - self.bonus_granted
        headroom = self.hard_ceiling - effective_max
        grant = min(self.bonus_per_grant, remaining_pool, headroom)
        if grant <= 0:
            return 0

        self.bonus_granted += grant
        self._events.append(f"bonus_turns +{grant} (phase={self.phase}, score={self.score:.2f})")
        return grant

    def needs_auto_verify(self, turn: int, effective_max: int) -> bool:
        if not self.auto_verify_at_budget:
            return False
        if self.harness_resolved:
            return False
        if self.edits_ok < 1:
            return False
        if self.edits_since_last_harness < 1 and not self.last_turn_had_ok_edit:
            return False
        remaining = effective_max - turn
        if remaining <= 1 or turn >= effective_max:
            return True
        return False

    def prompt_nudge(self, turn: int, effective_max: int) -> str | None:
        if not self.adaptive_budget:
            return None
        remaining = effective_max - turn + 1
        notable = (
            remaining <= 5
            or turn % 3 == 0
            or self.harness_resolved
            or (self.edits_ok > 0 and self.harness_runs == 0)
            or (self.edits_since_last_harness > 0 and remaining <= 8)
        )
        if not notable:
            return None
        lines = [
            f"=== PROGRESS ({self.phase}, score={self.score:.0%}) ===",
            f"Turn {turn}/{effective_max} ({remaining} left, bonus used {self.bonus_granted}/{self.max_bonus_turns})",
            f"Edits: {self.edits_ok} ok / {self.edits_fail} fail | Harness runs: {self.harness_runs}",
        ]
        if self.harness_resolved:
            lines.append("Harness RESOLVED — call finish(commit_ready) now.")
        elif self.last_f2p_remaining is not None:
            lines.append(f"FAIL_TO_PASS still failing: {self.last_f2p_remaining}")
        elif self.edits_ok > 0 and self.harness_runs == 0:
            lines.append("Patch applied but harness not run — run_tests() with no command.")
        elif self.edits_ok == 0 and turn >= max(8, self.explore_trap_min_turns // 2):
            lines.append(
                "No edits yet — derive a minimal src/ fix from the issue; "
                "do not search for FAIL_TO_PASS tests that may not exist in the repo."
            )

        if remaining <= 3 and self.edits_ok > 0 and not self.harness_resolved:
            lines.append(
                "Budget low: verify with run_tests (empty command = SWE-bench harness) before more edits."
            )
        return "\n".join(lines)

    def summary(self) -> dict[str, Any]:
        return {
            "phase": self.phase,
            "score": round(self.score, 3),
            "edits_ok": self.edits_ok,
            "edits_fail": self.edits_fail,
            "harness_runs": self.harness_runs,
            "harness_resolved": self.harness_resolved,
            "fail_to_pass_remaining": self.last_f2p_remaining,
            "bonus_granted": self.bonus_granted,
            "no_progress_streak": self.no_progress_streak,
            "events": list(self._events[-8:]),
        }


def progress_tracker_from_runtime(runtime: Any) -> ProgressTracker:
    return ProgressTracker(
        base_max_turns=int(runtime.max_iterations),
        adaptive_budget=bool(getattr(runtime, "progress_adaptive_budget", True)),
        max_bonus_turns=int(getattr(runtime, "progress_max_bonus_turns", 15)),
        bonus_per_grant=int(getattr(runtime, "progress_bonus_per_grant", 5)),
        explore_trap_min_turns=int(getattr(runtime, "progress_explore_trap_min_turns", 12)),
        explore_trap_streak=int(getattr(runtime, "progress_explore_trap_streak", 8)),
        auto_verify_at_budget=bool(getattr(runtime, "progress_auto_verify_at_budget", True)),
    )
