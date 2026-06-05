from __future__ import annotations

import hashlib
import json
import shlex
import subprocess
import sys
import time
from pathlib import Path
from solo.policies.test_targets import benchmark_target_commands


class TestRunner:
    def __init__(
        self,
        repo_path: Path,
        allowed_prefixes: list[str],
        timeout_seconds: int = 120,
        *,
        backend: str = "local",
        benchmark_instance_id: str = "",
        benchmark_source: str = "",
        project_root: Path | None = None,
        run_dir: Path | None = None,
        swebench_command: str = "python -m swebench.harness.run_evaluation",
        swebench_dataset_name: str = "SWE-bench/SWE-bench_Lite",
        swebench_split: str = "test",
        swebench_max_workers: int = 1,
        swebench_timeout_seconds: int = 1800,
        swebench_run_id_prefix: str = "solo-inline",
        swebench_model_name: str = "solo",
        benchmark_context: dict[str, object] | None = None,
        harness_cooldown_seconds: int = 120,
    ) -> None:
        self.repo_path = repo_path
        self.allowed_prefixes = allowed_prefixes
        self.timeout_seconds = timeout_seconds
        self.backend = backend.strip().lower()
        self.benchmark_instance_id = benchmark_instance_id
        self.benchmark_source = benchmark_source.strip().lower()
        self.project_root = project_root or repo_path
        self.run_dir = run_dir or repo_path
        self.swebench_command = swebench_command.strip()
        self.swebench_dataset_name = swebench_dataset_name
        self.swebench_split = swebench_split
        self.swebench_max_workers = max(1, swebench_max_workers)
        self.swebench_timeout_seconds = max(60, swebench_timeout_seconds)
        self.swebench_run_id_prefix = swebench_run_id_prefix or "solo-inline"
        self.swebench_model_name = swebench_model_name or "solo"
        self.benchmark_context = benchmark_context or {}
        self.harness_cooldown_seconds = max(0, harness_cooldown_seconds)
        self._swebench_run_count = 0
        self._last_harness_patch_hash = ""
        self._last_harness_at = 0.0
        self._last_harness_result: dict[str, object] | None = None

    def run(self, command: str) -> dict[str, object]:
        cmd = command.strip()
        backend = self._resolved_backend()

        if backend == "swebench":
            return self._run_swebench_mode(cmd)

        if not self._is_allowed(cmd):
            return {
                "passed": False,
                "exit_code": 126,
                "stdout": "",
                "stderr": f"Command not allowed by whitelist: {command}",
            }
        return self._run_local_test(cmd)

    def _run_swebench_mode(self, cmd: str) -> dict[str, object]:
        """Harness only on empty command; explicit cmds are local pytest or blocked."""
        if not cmd:
            default = self._default_benchmark_command()
            return self._run_swebench_harness(default)

        if self._is_blocked_exploration_command(cmd):
            return {
                "passed": False,
                "exit_code": 126,
                "stdout": "",
                "stderr": (
                    f"Command blocked on SWE-bench: {cmd!r}. "
                    "Use run_tests() with no command for official harness verification. "
                    "Use read_file/search_text for exploration — not run_tests."
                ),
            }

        if self._is_allowed(cmd) and not self._is_debug_test_command(cmd):
            return self._run_local_test(cmd)

        return {
            "passed": False,
            "exit_code": 126,
            "stdout": "",
            "stderr": (
                f"Command not allowed on SWE-bench: {cmd!r}. "
                "Allowed: empty (harness), or pytest/python -m unittest/python -m pytest."
            ),
        }

    def _default_benchmark_command(self) -> str:
        targeted = benchmark_target_commands(self.benchmark_context)
        if targeted:
            return targeted[0]
        return "python -m pytest -x harness"

    def _run_local_test(self, command: str) -> dict[str, object]:
        args = shlex.split(command, posix=False)
        try:
            completed = subprocess.run(
                args,
                cwd=str(self.repo_path),
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                shell=False,
            )
            return {
                "passed": completed.returncode == 0,
                "exit_code": completed.returncode,
                "stdout": completed.stdout[-8000:],
                "stderr": completed.stderr[-8000:],
            }
        except subprocess.TimeoutExpired:
            return {"passed": False, "exit_code": 124, "stdout": "", "stderr": "Test command timed out"}
        except FileNotFoundError:
            return {"passed": False, "exit_code": 127, "stdout": "", "stderr": f"Command not found: {command}"}

    _BLOCKED_EXPLORATION_MARKERS = (
        "git log",
        "git ",
        "head ",
        "tail ",
        "type ",
        "findstr",
        "powershell",
        "cd ",
        "||",
        "echo ",
        "cat ",
        "dir ",
        "collect-only",
        " --co",
        "no git",
    )

    def _is_blocked_exploration_command(self, command: str) -> bool:
        lower = command.strip().lower()
        if lower.startswith("git"):
            return True
        return any(marker in lower for marker in self._BLOCKED_EXPLORATION_MARKERS)

    def _is_debug_test_command(self, command: str) -> bool:
        lower = command.strip().lower()
        return any(
            token in lower
            for token in ("collect-only", " --co", " --collect", "-q 2>&1 |", "| head", "| findstr")
        )

    def _resolved_backend(self) -> str:
        if self.backend == "swebench":
            return "swebench"
        if self.backend != "auto":
            return "local"
        if not self.benchmark_source.startswith("swe"):
            return "local"
        if sys.platform == "win32" and not self._swebench_uses_wsl():
            return "local"
        return "swebench"

    def _run_swebench_harness(self, requested_command: str) -> dict[str, object]:
        if not self.benchmark_instance_id:
            return {
                "passed": False,
                "exit_code": 126,
                "stdout": "",
                "stderr": "SWE-Bench harness failed: benchmark_instance_id is missing.",
            }
        if not self.swebench_command:
            return {
                "passed": False,
                "exit_code": 126,
                "stdout": "",
                "stderr": "SWE-Bench harness failed: swebench_command is empty.",
            }

        self._swebench_run_count += 1
        run_id = f"{self.swebench_run_id_prefix}-{self.run_dir.name}-{self._swebench_run_count}"
        predictions_path = self.run_dir / f"swebench_predictions_{self._swebench_run_count}.jsonl"
        model_patch = self._workspace_diff()
        if not model_patch.strip():
            return {
                "passed": False,
                "exit_code": 125,
                "stdout": "",
                "stderr": (
                    "SWE-Bench harness skipped: empty patch. "
                    "Apply edits before running harness verification."
                ),
            }

        patch_hash = hashlib.sha256(model_patch.encode("utf-8")).hexdigest()[:16]
        now = time.monotonic()
        if (
            self.harness_cooldown_seconds > 0
            and patch_hash == self._last_harness_patch_hash
            and self._last_harness_result is not None
            and (now - self._last_harness_at) < self.harness_cooldown_seconds
        ):
            cached = dict(self._last_harness_result)
            summary = self._parse_stdout_summary(str(cached.get("stdout") or ""))
            if summary is not None:
                summary = {
                    **summary,
                    "cached": True,
                    "cooldown_seconds": self.harness_cooldown_seconds,
                    "hint": "Identical patch re-tested within cooldown; returning last harness result.",
                }
                cached["stdout"] = json.dumps(summary, ensure_ascii=False) + "\n"
            return cached

        record = {
            "instance_id": self.benchmark_instance_id,
            "model_name_or_path": self.swebench_model_name,
            "model_patch": model_patch,
        }
        predictions_path.write_text(json.dumps(record) + "\n", encoding="utf-8")

        args = self._swebench_args(predictions_path=predictions_path, run_id=run_id)
        try:
            completed = subprocess.run(
                args,
                cwd=str(self.project_root),
                capture_output=True,
                text=True,
                timeout=self.swebench_timeout_seconds,
                shell=False,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return {
                "passed": False,
                "exit_code": 124,
                "stdout": "",
                "stderr": "SWE-Bench harness failed: evaluation timed out.",
            }
        except FileNotFoundError:
            return {
                "passed": False,
                "exit_code": 127,
                "stdout": "",
                "stderr": f"SWE-Bench harness failed: command not found: {self.swebench_command}",
            }

        report_path = self._find_swebench_report_path(run_id, stdout=completed.stdout)
        if not report_path.is_file():
            return {
                "passed": False,
                "exit_code": completed.returncode or 125,
                "stdout": completed.stdout[-4000:],
                "stderr": (
                    "SWE-Bench harness failed: report not found at "
                    f"{report_path}\n{completed.stderr[-4000:]}"
                ),
            }

        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
            entry = report.get(self.benchmark_instance_id, {})
        except (OSError, json.JSONDecodeError, AttributeError):
            return {
                "passed": False,
                "exit_code": completed.returncode or 125,
                "stdout": completed.stdout[-4000:],
                "stderr": f"SWE-Bench harness failed: could not parse report {report_path}",
            }

        resolved = bool(entry.get("resolved"))
        summary = {
            "backend": "swebench",
            "requested_command": requested_command,
            "run_id": run_id,
            "report_path": str(report_path),
            "resolved": resolved,
            "patch_successfully_applied": entry.get("patch_successfully_applied"),
            "tests_status": entry.get("tests_status"),
        }
        result = {
            "passed": resolved,
            "exit_code": 0 if resolved else 1,
            "stdout": json.dumps(summary, ensure_ascii=False) + "\n" + completed.stdout[-3000:],
            "stderr": completed.stderr[-4000:],
        }
        self._last_harness_patch_hash = patch_hash
        self._last_harness_at = now
        self._last_harness_result = dict(result)
        return result

    @staticmethod
    def _parse_stdout_summary(stdout: str) -> dict[str, object] | None:
        for line in stdout.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                payload = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(payload, dict) and payload.get("backend") == "swebench":
                return payload
        return None

    def _workspace_diff(self) -> str:
        completed = subprocess.run(
            ["git", "diff"],
            cwd=str(self.repo_path),
            capture_output=True,
            text=True,
            shell=False,
            check=False,
        )
        if completed.returncode != 0:
            return ""
        return completed.stdout

    def _swebench_args(self, *, predictions_path: Path, run_id: str) -> list[str]:
        args = shlex.split(self.swebench_command, posix=False)
        args.extend(
            [
                "--dataset_name",
                self.swebench_dataset_name,
                "--split",
                self.swebench_split,
                "--predictions_path",
                self._runner_path(predictions_path),
                "--instance_ids",
                self.benchmark_instance_id,
                "--max_workers",
                str(self.swebench_max_workers),
                "--run_id",
                run_id,
            ]
        )
        return args

    def _swebench_report_path(self, run_id: str) -> Path:
        return (
            self.project_root
            / "logs"
            / "run_evaluation"
            / run_id
            / self.swebench_model_name
            / self.benchmark_instance_id
            / "report.json"
        )

    def _find_swebench_report_path(self, run_id: str, *, stdout: str) -> Path:
        per_instance = self._swebench_report_path(run_id)
        if per_instance.is_file():
            return per_instance
        for line in stdout.splitlines():
            marker = "Report written to "
            if marker in line:
                raw = line.split(marker, 1)[1].strip()
                candidate = Path(raw)
                if not candidate.is_absolute():
                    candidate = self.project_root / candidate
                if candidate.is_file():
                    return candidate
        aggregate = self.project_root / f"{self.swebench_model_name}.{run_id}.json"
        if aggregate.is_file():
            return aggregate
        return per_instance

    def _runner_path(self, path: Path) -> str:
        resolved = path.resolve()
        if self._swebench_uses_wsl():
            drive = resolved.drive.rstrip(":").lower()
            rest = resolved.as_posix().split(":", 1)[-1].lstrip("/")
            if drive:
                return f"/mnt/{drive}/{rest}"
        return str(resolved)

    def _swebench_uses_wsl(self) -> bool:
        try:
            first = shlex.split(self.swebench_command, posix=False)[0].lower()
        except IndexError:
            return False
        return first == "wsl"

    def discover_commands(self) -> list[str]:
        targeted = benchmark_target_commands(self.benchmark_context)
        if targeted:
            return targeted
        if self._resolved_backend() == "swebench":
            return ["python -m pytest -x harness"]
        commands: list[str] = [
            "python -m pytest -q",
            "pytest -q",
            "python -m unittest discover -s tests -p test*.py",
            "python -m unittest discover -s . -p test*.py",
        ]
        test_dirs = self._discover_test_dirs(limit=6)
        for test_dir in test_dirs:
            commands.append(f"python -m unittest discover -s {test_dir} -p test*.py")
        seen: set[str] = set()
        unique: list[str] = []
        for cmd in commands:
            if cmd not in seen:
                seen.add(cmd)
                unique.append(cmd)
        return unique

    @staticmethod
    def looks_like_no_tests(result: dict[str, object]) -> bool:
        merged = f"{result.get('stdout', '')}\n{result.get('stderr', '')}".lower()
        return ("no tests ran" in merged) or ("ran 0 tests" in merged)

    @staticmethod
    def looks_like_infra_error(result: dict[str, object]) -> bool:
        merged = f"{result.get('stdout', '')}\n{result.get('stderr', '')}".lower()
        infra_markers = [
            "no module named pytest",
            "command not allowed by whitelist",
            "command not found",
            "swe-bench harness failed",
            "swebench harness failed",
            "swe-bench harness skipped",
            "swebench harness skipped",
            "is not recognized as an internal or external command",
            "start directory is not importable",
        ]
        return any(marker in merged for marker in infra_markers)

    def _is_allowed(self, command: str) -> bool:
        normalized = command.strip().lower()
        return any(normalized.startswith(prefix.lower()) for prefix in self.allowed_prefixes)

    def _discover_test_dirs(self, limit: int) -> list[str]:
        dirs: list[str] = []
        for path in self.repo_path.rglob("test*.py"):
            parent = str(path.parent.relative_to(self.repo_path))
            if parent and parent not in dirs:
                dirs.append(parent)
            if len(dirs) >= limit:
                break
        return dirs
