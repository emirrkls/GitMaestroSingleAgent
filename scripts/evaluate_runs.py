from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Metrics:
    total_runs: int = 0
    success_count: int = 0
    reject_count: int = 0
    escalation_count: int = 0
    total_iterations: int = 0
    action_count: int = 0
    test_pass_count: int = 0
    estimated_cost_units: float = 0.0
    estimated_time_units: float = 0.0
    final_decisions: list[str] = field(default_factory=list)

    def to_markdown(self, title: str) -> str:
        success_rate = self.success_count / self.total_runs if self.total_runs else 0.0
        avg_iterations = self.total_iterations / self.total_runs if self.total_runs else 0.0
        return "\n".join(
            [
                f"## {title}",
                f"- total_runs: {self.total_runs}",
                f"- success_rate: {success_rate:.2f}",
                f"- reject_count: {self.reject_count}",
                f"- escalation_count: {self.escalation_count}",
                f"- avg_iterations: {avg_iterations:.2f}",
                f"- total_agent_actions: {self.action_count}",
                f"- test_pass_rate: {self.test_pass_count / self.total_runs if self.total_runs else 0:.2f}",
                f"- estimated_total_duration_units: {self.estimated_time_units:.1f}",
                f"- estimated_total_cost_units: {self.estimated_cost_units:.1f}",
                "",
            ]
        )


def parse_run_dir(run_dir: Path, metrics: Metrics) -> None:
    events_path = run_dir / "events.jsonl"
    if not events_path.exists():
        return
    metrics.total_runs += 1
    decisions: list[str] = []
    max_turn = 0

    for line in events_path.read_text(encoding="utf-8").splitlines():
        event = json.loads(line)
        if event.get("type") == "action" and event.get("sender") == "Agent":
            metrics.action_count += 1
            turn = int(event.get("content", {}).get("turn", 0))
            max_turn = max(max_turn, turn)
        if event.get("type") == "decision" and event.get("receiver") == "System":
            decisions.append(str(event.get("content", {}).get("final_decision", "unknown")))
        metrics.estimated_time_units += 1.0
        metrics.estimated_cost_units += 0.25

    metrics.total_iterations += max_turn
    final_decision = decisions[-1] if decisions else "unknown"
    metrics.final_decisions.append(final_decision)
    if final_decision == "commit_ready":
        metrics.success_count += 1
    elif final_decision == "reject":
        metrics.reject_count += 1
    elif final_decision == "human_escalation":
        metrics.escalation_count += 1

    test_report = run_dir / "test_report.md"
    if test_report.exists() and "Passed: True" in test_report.read_text(encoding="utf-8"):
        metrics.test_pass_count += 1


def main() -> int:
    repo_root = Path(__file__).resolve().parents[1]
    runs_root = repo_root / "runs"
    metrics = Metrics()
    if runs_root.exists():
        for run_dir in sorted(p for p in runs_root.iterdir() if p.is_dir()):
            parse_run_dir(run_dir, metrics)

    report = [
        "# Single-Agent Evaluation Report",
        "",
        metrics.to_markdown("GitMaestroSingleAgent"),
    ]
    out_path = repo_root / "EVALUATION_REPORT.md"
    out_path.write_text("\n".join(report), encoding="utf-8")
    print(f"Evaluation report generated at: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
