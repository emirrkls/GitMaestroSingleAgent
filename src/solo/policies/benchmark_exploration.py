"""Bootstrap helpers for SWE-bench Lite workspaces."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def bootstrap_benchmark_workspace(
    workspace: Path,
    *,
    test_runner: str = "auto",
    timeout_seconds: int = 300,
) -> list[str]:
    """Best-effort pip bootstrap so pytest targets can run in cloned repos."""
    logs: list[str] = []
    if not workspace.is_dir():
        return logs

    def run_pip(args: list[str], label: str) -> None:
        cmd = [sys.executable, "-m", "pip", *args]
        completed = subprocess.run(
            cmd,
            cwd=str(workspace),
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        if completed.returncode == 0:
            logs.append(f"{label}: ok")
        else:
            tail = (completed.stderr or completed.stdout or "").strip()[-400:]
            logs.append(f"{label}: exit {completed.returncode} ({tail})")

    run_pip(["install", "-U", "setuptools<70", "wheel"], "setuptools")

    installable = any(
        (workspace / marker).is_file()
        for marker in ("pyproject.toml", "setup.py", "setup.cfg")
    )
    if installable:
        run_pip(["install", "-e", "."], "editable install")

    runner = test_runner.strip().lower()
    needs_pytest = runner == "pytest" or runner == "auto"
    if needs_pytest:
        run_pip(["install", "pytest"], "pytest")

    return logs
