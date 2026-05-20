from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from solo.patch_safe import SnippetEdit, apply_snippet_edits_safe
from solo.providers.test_runner import TestRunner


class ToolExecutor:
    def __init__(
        self,
        workspace: Path,
        test_runner: TestRunner,
        *,
        list_files_max: int = 120,
        read_file_max_chars: int = 12_000,
        max_diff_lines: int = 600,
        max_diff_bytes: int = 100_000,
    ) -> None:
        self.workspace = workspace
        self.test_runner = test_runner
        self.list_files_max = list_files_max
        self.read_file_max_chars = read_file_max_chars
        self.max_diff_lines = max_diff_lines
        self.max_diff_bytes = max_diff_bytes
        self.last_patch_diff = ""

    def execute(self, action: dict[str, Any]) -> dict[str, Any]:
        name = str(action.get("action", "")).strip().lower()
        if name == "list_files":
            return self._list_files()
        if name == "read_file":
            return self._read_file(str(action.get("path", "")))
        if name == "search_text":
            return self._search_text(str(action.get("query", "")))
        if name == "apply_edit":
            return self._apply_edit(
                str(action.get("path", "")),
                str(action.get("old_snippet", "")),
                str(action.get("new_snippet", "")),
            )
        if name == "run_tests":
            return self._run_tests(action.get("command"))
        return {"ok": False, "error": f"unknown_action:{name}"}

    def _list_files(self) -> dict[str, Any]:
        skip = {".git", "__pycache__", ".venv", "node_modules"}
        paths: list[str] = []
        for path in sorted(self.workspace.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(self.workspace)
            if any(part in skip for part in rel.parts):
                continue
            paths.append(str(rel).replace("\\", "/"))
            if len(paths) >= self.list_files_max:
                break
        return {"ok": True, "files": paths, "count": len(paths)}

    def _read_file(self, rel_path: str) -> dict[str, Any]:
        path = self._resolve(rel_path)
        if path is None:
            return {"ok": False, "error": "invalid_path"}
        if not path.is_file():
            return {"ok": False, "error": "file_not_found"}
        text = path.read_text(encoding="utf-8", errors="replace")
        truncated = len(text) > self.read_file_max_chars
        if truncated:
            text = text[: self.read_file_max_chars]
        return {
            "ok": True,
            "path": str(path.relative_to(self.workspace)).replace("\\", "/"),
            "content": text,
            "truncated": truncated,
        }

    def _search_text(self, query: str) -> dict[str, Any]:
        if not query.strip():
            return {"ok": False, "error": "empty_query"}
        hits: list[dict[str, str]] = []
        for path in sorted(self.workspace.rglob("*.py")):
            rel = str(path.relative_to(self.workspace)).replace("\\", "/")
            for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if query.lower() in line.lower():
                    hits.append({"path": rel, "line": str(lineno), "text": line.strip()[:200]})
                if len(hits) >= 20:
                    break
            if len(hits) >= 20:
                break
        return {"ok": True, "query": query, "hits": hits}

    def _apply_edit(self, rel_path: str, old_snippet: str, new_snippet: str) -> dict[str, Any]:
        if not rel_path or not old_snippet:
            return {"ok": False, "error": "missing_path_or_old_snippet"}
        edit = SnippetEdit(path=rel_path, old_snippet=old_snippet, new_snippet=new_snippet)
        ok, msg, diff, touched = apply_snippet_edits_safe(
            self.workspace,
            [edit],
            max_diff_lines=self.max_diff_lines,
            max_diff_bytes=self.max_diff_bytes,
        )
        if ok and diff:
            self.last_patch_diff = diff
        return {
            "ok": ok,
            "status": msg,
            "touched_files": touched,
            "patch_diff": diff[:4000] if diff else "",
        }

    def _run_tests(self, command: object) -> dict[str, Any]:
        cmd = str(command).strip() if command else ""
        if not cmd:
            discovered = self.test_runner.discover_commands()
            cmd = discovered[0] if discovered else "python -m unittest discover -s . -p test*.py"
        result = self.test_runner.run(cmd)
        return {
            "ok": True,
            "command": cmd,
            "passed": result.get("passed"),
            "exit_code": result.get("exit_code"),
            "stdout": result.get("stdout"),
            "stderr": result.get("stderr"),
        }

    def workspace_git_diff(self) -> str:
        completed = subprocess.run(
            ["git", "diff"],
            cwd=str(self.workspace),
            capture_output=True,
            text=True,
            shell=False,
            check=False,
        )
        if completed.returncode == 0 and completed.stdout.strip():
            return completed.stdout
        return self.last_patch_diff

    def _resolve(self, rel_path: str) -> Path | None:
        rel = rel_path.strip().replace("\\", "/").lstrip("/")
        if not rel or ".." in rel.split("/"):
            return None
        candidate = (self.workspace / rel).resolve()
        try:
            candidate.relative_to(self.workspace.resolve())
        except ValueError:
            return None
        return candidate
