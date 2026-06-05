from __future__ import annotations

import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from solo.agent.fixer import FixerAgent
from solo.agent.tools import ToolExecutor
from solo.config.settings import AppConfig
from solo.core.logger import EventLogger
from solo.core.message import AgentEvent, new_correlation_id
from solo.core.state import RunState
from solo.policies.benchmark_exploration import bootstrap_benchmark_workspace
from solo.policies.benchmark_instance import BenchmarkInstance
from solo.policies.complexity import classify_issue_complexity
from solo.policies.safety import evaluate_safety_gate
from solo.policies.test_feedback import compare_test_results
from solo.policies.test_output import summarize_test_observation
from solo.policies.swebench_harness import parse_swebench_summary
from solo.providers.github import GitHubProvider
from solo.providers.llm.factory import build_llm_provider
from solo.providers.test_runner import TestRunner


@dataclass(slots=True)
class _IssueSnapshot:
    number: str | int
    title: str
    body: str
    url: str


class SoloOrchestrator:
    def __init__(self, repo_path: Path, config: AppConfig) -> None:
        self.repo_path = repo_path
        self.config = config
        self.llm = build_llm_provider(config.runtime)
        self.github = GitHubProvider(repo_path=repo_path, enabled=config.runtime.github_enabled)

    def run(
        self,
        repo_ref: str,
        issue_ref: str,
        *,
        benchmark_instance: BenchmarkInstance | None = None,
    ) -> RunState:
        task_id = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + str(uuid4())[:8]
        run_dir = self.repo_path / "runs" / task_id
        base_commit = benchmark_instance.base_commit if benchmark_instance else None
        workspace_path = self._prepare_workspace(
            repo_ref=repo_ref,
            run_dir=run_dir,
            base_commit=base_commit,
        )
        workspace_bootstrap_log: list[str] = []
        if benchmark_instance is not None:
            scenario_runner = str(benchmark_instance.to_scenario().get("test_runner", "auto"))
            workspace_bootstrap_log = bootstrap_benchmark_workspace(
                workspace_path,
                test_runner=scenario_runner,
            )

        if benchmark_instance is not None:
            issue = _issue_from_benchmark_instance(benchmark_instance)
            issue_text = benchmark_instance.problem_statement.strip()
            effective_repo = benchmark_instance.repo
            effective_issue_ref = benchmark_instance.instance_id
            benchmark_scenario = benchmark_instance.to_scenario()
        else:
            issue = self.github.fetch_issue(repo_ref, issue_ref)
            issue_text = f"{issue.title}\n\n{issue.body}".strip()
            effective_repo = repo_ref
            effective_issue_ref = issue_ref
            benchmark_scenario = None

        complexity = classify_issue_complexity(issue_text, issue_ref=effective_issue_ref)

        state = RunState(
            task_id=task_id,
            repo=effective_repo,
            issue_ref=effective_issue_ref,
            run_dir=run_dir,
            complexity=complexity,
            context={
                "issue_text": issue_text,
                "repo_path": str(workspace_path),
                "complexity": complexity,
                "issue_url": issue.url,
                "issue_number": issue.number,
                "llm_provider": type(self.llm).__name__,
                "workspace_path": str(workspace_path),
                "system_mode": "single_agent",
            },
        )
        if benchmark_scenario is not None:
            state.context["benchmark_scenario"] = dict(benchmark_scenario)
            state.context["issue_category"] = str(benchmark_scenario.get("category", ""))
        if benchmark_instance is not None:
            state.context["benchmark_instance"] = {
                "instance_id": benchmark_instance.instance_id,
                "source": benchmark_instance.source,
                "base_commit": benchmark_instance.base_commit,
            }
        if workspace_bootstrap_log:
            state.context["workspace_bootstrap_log"] = workspace_bootstrap_log

        logger = EventLogger(run_dir)

        def log_event(event: AgentEvent) -> None:
            logger.log_event(event)

        logger.write_json(
            "run_meta.json",
            {
                "system_mode": "single_agent",
                "complexity": complexity,
                "max_iterations": self.config.runtime.max_iterations,
                "model": self.config.models.default,
                "use_tool_calling": self.config.runtime.use_tool_calling,
                "test_backend": self.config.runtime.test_backend,
                "benchmark_instance": benchmark_instance.instance_id if benchmark_instance else None,
            },
        )
        if benchmark_instance is not None:
            logger.write_json(
                "benchmark_instance.json",
                {
                    "instance_id": benchmark_instance.instance_id,
                    "repo": benchmark_instance.repo,
                    "base_commit": benchmark_instance.base_commit,
                    "source": benchmark_instance.source,
                },
            )
        if workspace_bootstrap_log:
            logger.write_json("workspace_bootstrap.json", {"steps": workspace_bootstrap_log})
        logger.write_json(
            "score.json",
            {
                "score_id": task_id,
                "complexity": complexity,
                "system_mode": "single_agent",
                "note": "No multi-agent movements; single FixerAgent tool loop.",
            },
        )

        if complexity == "ambiguous":
            return self._escalate_ambiguous(state, logger, issue, effective_repo)

        test_runner = TestRunner(
            repo_path=workspace_path,
            allowed_prefixes=self.config.runtime.test_command_allowlist,
            timeout_seconds=self.config.runtime.test_timeout_seconds,
            backend=self.config.runtime.test_backend,
            benchmark_instance_id=benchmark_instance.instance_id if benchmark_instance else "",
            benchmark_source=benchmark_instance.source if benchmark_instance else "",
            project_root=self.repo_path,
            run_dir=run_dir,
            swebench_command=self.config.runtime.swebench_command,
            swebench_dataset_name=self.config.runtime.swebench_dataset_name,
            swebench_split=self.config.runtime.swebench_split,
            swebench_max_workers=self.config.runtime.swebench_max_workers,
            swebench_timeout_seconds=self.config.runtime.swebench_timeout_seconds,
            swebench_run_id_prefix=self.config.runtime.swebench_run_id_prefix,
            swebench_model_name=self.config.runtime.swebench_model_name,
            benchmark_context=state.context,
            harness_cooldown_seconds=self.config.runtime.harness_cooldown_seconds,
        )
        tools = ToolExecutor(
            workspace_path,
            test_runner,
            list_files_max=self.config.runtime.list_files_max,
            read_file_max_chars=self.config.runtime.read_file_max_chars,
            max_diff_lines=self.config.runtime.patch_strategy_max_diff_lines,
            max_diff_bytes=self.config.runtime.patch_strategy_max_diff_bytes,
        )

        if self.config.runtime.test_baseline_before_patch:
            baseline = self._run_baseline(test_runner, state, log_event)
            state.context["test_baseline"] = baseline
            state.decision_trace.append(
                f"Baseline tests: passed={baseline.get('passed')} command={baseline.get('command')!r}"
            )

        fixer = FixerAgent(
            llm=self.llm,
            model=self.config.models.default,
            config=self.config,
            tools=tools,
            log_event=log_event,
        )
        finish = fixer.run(state)
        state.context["finish"] = finish

        proposed = str(finish.get("final_decision", "reject"))
        if proposed == "commit_ready":
            post_test = state.context.get("test_result")
            if post_test is None:
                post_test = self._default_test_run(test_runner, state.context)
                state.context["test_result"] = post_test
            comparison = compare_test_results(
                state.context.get("test_baseline") if isinstance(state.context.get("test_baseline"), dict) else None,
                post_test,
            )
            harness = parse_swebench_summary(str(post_test.get("stdout") or ""))
            if harness is not None and not harness.get("resolved"):
                proposed = "reject"
                state.decision_trace.append("Downgraded commit_ready → reject (harness unresolved).")
            state.context["test_comparison"] = comparison
            state.decision_trace.append(f"Test policy: {comparison['summary']}")
            log_event(
                AgentEvent(
                    task_id=task_id,
                    correlation_id=new_correlation_id(),
                    sender="TestPolicy",
                    receiver="Agent",
                    type="observation",
                    content={"test_comparison": comparison},
                    confidence=0.83,
                )
            )
            if not comparison["no_regression"]:
                proposed = "reject"
                state.decision_trace.append("Downgraded commit_ready → reject (test regression).")

            patch_diff = tools.workspace_git_diff()
            state.context["patch_diff"] = patch_diff
            safety = evaluate_safety_gate(state.context)
            log_event(
                AgentEvent(
                    task_id=task_id,
                    correlation_id=new_correlation_id(),
                    sender="SafetyGate",
                    receiver="Agent",
                    type="observation",
                    content=safety,
                    confidence=0.79,
                )
            )
            if not safety.get("passed"):
                proposed = "reject"
                state.decision_trace.append(f"Safety gate blocked: {safety.get('reason')}")

        state.final_decision = proposed
        state.decision_trace.append(f"Agent finish rationale: {finish.get('rationale', '')[:240]}")

        self._write_artifacts(logger, state, issue, effective_repo, tools)
        log_event(
            AgentEvent(
                task_id=task_id,
                correlation_id=new_correlation_id(),
                sender="Agent",
                receiver="System",
                type="decision",
                content={"final_decision": state.final_decision, "iterations": state.iteration_count},
                confidence=0.81,
            )
        )
        return state

    def _escalate_ambiguous(
        self,
        state: RunState,
        logger: EventLogger,
        issue: Any,
        repo_ref: str,
    ) -> RunState:
        state.final_decision = "human_escalation"
        state.decision_trace.append("Escalated: ambiguous issue (numeric short ref).")
        logger.log_event(
            AgentEvent(
                task_id=state.task_id,
                correlation_id=new_correlation_id(),
                sender="Agent",
                receiver="Human",
                type="escalation",
                content={"reason": "ambiguous_issue_requires_clarification"},
                confidence=0.86,
                blocking_reason="insufficient_issue_detail",
            )
        )
        logger.write_artifact("decision_trace.md", "\n".join(f"- {line}" for line in state.decision_trace))
        logger.write_artifact("patch.diff", "# No patch generated due to escalation\n")
        logger.write_artifact("test_report.md", "# Test Report\nSkipped due to escalation.\n")
        logger.write_artifact("pr_draft.md", "# PR Draft\n\nSkipped due to escalation.\n")
        logger.write_artifact("commit_message.txt", "chore: escalated ambiguous issue for human clarification")
        logger.write_artifact(
            "issue_snapshot.md",
            self._issue_snapshot_md(repo_ref, issue),
        )
        logger.log_event(
            AgentEvent(
                task_id=state.task_id,
                correlation_id=new_correlation_id(),
                sender="Agent",
                receiver="System",
                type="decision",
                content={"final_decision": "human_escalation"},
                confidence=0.86,
            )
        )
        return state

    def _run_baseline(
        self,
        test_runner: TestRunner,
        state: RunState,
        log_event: Any,
    ) -> dict[str, Any]:
        commands = test_runner.discover_commands()
        cmd = commands[0] if commands else "python -m unittest discover -s . -p test*.py"
        result = test_runner.run(cmd)
        payload = {"command": cmd, **result, "analysis": summarize_test_observation(result)}
        log_event(
            AgentEvent(
                task_id=state.task_id,
                correlation_id=new_correlation_id(),
                sender="Agent",
                receiver="Tool",
                type="action",
                content={"action": "run_tests", "phase": "baseline", "command": cmd},
            )
        )
        log_event(
            AgentEvent(
                task_id=state.task_id,
                correlation_id=new_correlation_id(),
                sender="Environment",
                receiver="Agent",
                type="observation",
                content={"phase": "baseline", **payload},
            )
        )
        return payload

    def _default_test_run(self, test_runner: TestRunner, context: dict[str, Any]) -> dict[str, Any]:
        commands = test_runner.discover_commands()
        cmd = commands[0] if commands else "python -m unittest discover -s . -p test*.py"
        result = test_runner.run(cmd)
        return {"command": cmd, **result}

    def _write_artifacts(
        self,
        logger: EventLogger,
        state: RunState,
        issue: Any,
        repo_ref: str,
        tools: ToolExecutor,
    ) -> None:
        finish = state.context.get("finish", {})
        test_payload = state.context.get("test_result", {})
        baseline_payload = state.context.get("test_baseline")

        logger.write_artifact("llm_provider.txt", str(state.context.get("llm_provider", "unknown")))
        logger.write_artifact("issue_snapshot.md", self._issue_snapshot_md(repo_ref, issue))
        logger.write_artifact("decision_trace.md", "\n".join(f"- {line}" for line in state.decision_trace))
        logger.write_artifact("patch.diff", tools.workspace_git_diff() or "# No patch generated\n")
        logger.write_artifact(
            "commit_message.txt",
            str(finish.get("commit_message", "chore: solo agent run")),
        )
        logger.write_artifact(
            "pr_draft.md",
            str(finish.get("pr_body", "# PR Draft\n\nNot available.\n")),
        )

        report_parts = ["# Test Report", ""]
        if isinstance(baseline_payload, dict):
            report_parts.extend(
                [
                    "## Pre-patch baseline",
                    f"- Passed: {baseline_payload.get('passed', False)}",
                    f"- Command: {baseline_payload.get('command', 'N/A')}",
                    "",
                    "### stderr (baseline)",
                    str(baseline_payload.get("stderr", ""))[:4000],
                    "",
                    "---",
                    "",
                ]
            )
        report_parts.extend(
            [
                "## Final test run",
                f"- Passed: {test_payload.get('passed', 'N/A')}",
                f"- Command: {test_payload.get('command', 'N/A')}",
                "",
                "### stderr (final)",
                str(test_payload.get("stderr", ""))[:4000],
            ]
        )
        logger.write_artifact("test_report.md", "\n".join(report_parts))
        logger.write_artifact(
            "github_summary.md",
            "GitHub finalize skipped in single-agent MVP (enable via config flags).",
        )

    def _issue_snapshot_md(self, repo_ref: str, issue: _IssueSnapshot) -> str:
        return "\n".join(
            [
                "# Issue Snapshot",
                f"- Repo: {repo_ref}",
                f"- Number: {issue.number}",
                f"- URL: {issue.url}",
                "",
                "## Title",
                issue.title,
                "",
                "## Body",
                issue.body[:4000],
            ]
        )

    def _prepare_workspace(
        self,
        repo_ref: str,
        run_dir: Path,
        *,
        base_commit: str | None = None,
    ) -> Path:
        workspace = run_dir / "workspace"
        clone_url = f"https://github.com/{repo_ref}.git"
        if base_commit:
            clone_args = ["git", "clone", clone_url, str(workspace)]
        else:
            clone_args = ["git", "clone", "--depth", "1", clone_url, str(workspace)]
        completed = subprocess.run(
            clone_args,
            cwd=str(self.repo_path),
            capture_output=True,
            text=True,
            shell=False,
            check=False,
        )
        if completed.returncode != 0:
            return self.repo_path
        if base_commit:
            checkout = subprocess.run(
                ["git", "checkout", "--force", base_commit],
                cwd=str(workspace),
                capture_output=True,
                text=True,
                shell=False,
                check=False,
            )
            if checkout.returncode != 0:
                return self.repo_path
        return workspace


def _issue_from_benchmark_instance(instance: BenchmarkInstance) -> _IssueSnapshot:
    title_line = instance.problem_statement.strip().splitlines()[0] if instance.problem_statement else ""
    title = title_line.lstrip("#").strip()[:240] or instance.instance_id
    return _IssueSnapshot(
        number=instance.instance_id,
        title=title,
        body=instance.problem_statement,
        url=f"benchmark://{instance.instance_id}",
    )
