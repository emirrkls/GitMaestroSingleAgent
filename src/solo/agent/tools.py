from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from solo.patch_safe import SnippetEdit, apply_snippet_edits_safe
from solo.policies.test_output import summarize_test_observation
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
            return self._read_file(
                str(action.get("path", "")),
                start_line=action.get("start_line"),
                end_line=action.get("end_line"),
            )
        if name == "search_text":
            return self._search_text(str(action.get("query", "")))
        if name == "apply_edit":
            return self._apply_edit(
                str(action.get("path", "")),
                str(action.get("old_snippet", "")),
                str(action.get("new_snippet", "")),
            )
        if name == "apply_unified_diff":
            return self._apply_unified_diff(str(action.get("patch", "")))
        if name == "run_tests":
            return self._run_tests(action.get("command"))
        if name == "finish":
            return {"ok": True, "finish": True, **action}
        return {"ok": False, "error": f"unknown_action:{name}"}

    def execute_tool_call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        payload = {"action": name, **arguments}
        return self.execute(payload)

    def _list_files(self) -> dict[str, Any]:
        skip = {".git", "__pycache__", ".venv", "node_modules", ".pytest_cache"}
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

    def _read_file(
        self,
        rel_path: str,
        *,
        start_line: object = None,
        end_line: object = None,
    ) -> dict[str, Any]:
        path = self._resolve(rel_path)
        if path is None:
            return {
                "ok": False,
                "error": "invalid_path",
                "hint": "Paths must stay inside the repository workspace; do not read harness report.json files.",
            }
        if not path.is_file():
            return {"ok": False, "error": "file_not_found"}
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines(keepends=True)
        start = int(start_line) if start_line else 1
        end = int(end_line) if end_line else len(lines)
        start = max(1, start)
        end = min(len(lines), max(start, end))
        sliced = lines[start - 1 : end]
        numbered = "".join(f"{start + idx:5d}| {line}" for idx, line in enumerate(sliced))
        truncated = len(numbered) > self.read_file_max_chars
        if truncated:
            numbered = numbered[: self.read_file_max_chars]
        return {
            "ok": True,
            "path": str(path.relative_to(self.workspace)).replace("\\", "/"),
            "content": numbered,
            "start_line": start,
            "end_line": end,
            "total_lines": len(lines),
            "truncated": truncated,
        }

    def _search_text(self, query: str) -> dict[str, Any]:
        if not query.strip():
            return {"ok": False, "error": "empty_query"}
        rg_hits = self._search_with_rg(query)
        if rg_hits is not None:
            return {"ok": True, "query": query, "backend": "rg", "hits": rg_hits}
        hits: list[dict[str, str]] = []
        for path in sorted(self.workspace.rglob("*.py")):
            rel = str(path.relative_to(self.workspace)).replace("\\", "/")
            for lineno, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if query.lower() in line.lower():
                    hits.append({"path": rel, "line": str(lineno), "text": line.strip()[:200]})
                if len(hits) >= 30:
                    break
            if len(hits) >= 30:
                break
        return {"ok": True, "query": query, "backend": "python", "hits": hits}

    def _search_with_rg(self, query: str) -> list[dict[str, str]] | None:
        try:
            completed = subprocess.run(
                ["rg", "-n", "--no-heading", "--max-count", "30", query, "."],
                cwd=str(self.workspace),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                shell=False,
                check=False,
            )
        except (FileNotFoundError, UnicodeDecodeError, subprocess.SubprocessError):
            return None
        if completed.returncode not in (0, 1):
            return None
        stdout = completed.stdout or ""
        hits: list[dict[str, str]] = []
        for line in stdout.splitlines():
            parts = line.split(":", 2)
            if len(parts) < 3:
                continue
            hits.append(
                {
                    "path": parts[0].lstrip("./").replace("\\", "/"),
                    "line": parts[1],
                    "text": parts[2].strip()[:200],
                }
            )
        return hits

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
                "ok": True,
                "status": msg,
                "touched_files": touched,
                "patch_diff": diff[:4000],
            }
        context = self._snippet_context(rel_path, old_snippet)
        return {
            "ok": False,
            "status": msg,
            "touched_files": touched,
            "patch_diff": "",
            "hint": "Copy old_snippet verbatim from read_file output (without line numbers).",
            "context_excerpt": context,
        }

    def _snippet_context(self, rel_path: str, old_snippet: str, *, radius: int = 15) -> str:
        path = self._resolve(rel_path)
        if path is None or not path.is_file():
            return ""
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        needle = old_snippet.strip().splitlines()[0].strip() if old_snippet.strip() else ""
        if not needle:
            return ""
        match_idx = None
        for idx, line in enumerate(lines):
            if needle in line:
                match_idx = idx
                break
        if match_idx is None:
            return ""
        start = max(0, match_idx - radius)
        end = min(len(lines), match_idx + radius + 1)
        return "\n".join(f"{start + i + 1:5d}| {lines[i]}" for i in range(start, end))

    def _apply_unified_diff(self, patch: str) -> dict[str, Any]:
        if not patch.strip():
            return {"ok": False, "error": "empty_patch"}
        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".diff",
            delete=False,
            encoding="utf-8",
        ) as handle:
            handle.write(patch)
            tmp_path = handle.name
        try:
            completed = subprocess.run(
                ["git", "apply", "--whitespace=nowarn", tmp_path],
                cwd=str(self.workspace),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                shell=False,
                check=False,
            )
        finally:
            Path(tmp_path).unlink(missing_ok=True)
        if completed.returncode != 0:
            return {
                "ok": False,
                "error": "git_apply_failed",
                "stderr": (completed.stderr or "")[-2000:],
            }
        diff = self.workspace_git_diff()
        if diff:
            self.last_patch_diff = diff
        return {"ok": True, "status": "git_apply_ok", "patch_diff": diff[:4000]}

    def _run_tests(self, command: object) -> dict[str, Any]:
        cmd = str(command).strip() if command else ""
        used_default = False
        if not cmd:
            discovered = self.test_runner.discover_commands()
            cmd = discovered[0] if discovered else "python -m unittest discover -s . -p test*.py"
            used_default = True
        result = self.test_runner.run(cmd)
        structured = summarize_test_observation(result)
        blocked = int(result.get("exit_code", 0)) == 126
        payload: dict[str, Any] = {
            "ok": not blocked,
            "command": cmd,
            "passed": result.get("passed"),
            "exit_code": result.get("exit_code"),
            "stdout": result.get("stdout"),
            "stderr": result.get("stderr"),
            "analysis": structured,
        }
        if used_default:
            payload["note"] = "No command provided; ran official SWE-bench harness on FAIL_TO_PASS targets."
        if blocked:
            payload["error"] = "command_blocked"
        return payload

    def workspace_git_diff(self) -> str:
        completed = subprocess.run(
            ["git", "diff"],
            cwd=str(self.workspace),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            check=False,
        )
        stdout = completed.stdout or ""
        if completed.returncode == 0 and stdout.strip():
            return stdout
        return self.last_patch_diff

    def _resolve(self, rel_path: str) -> Path | None:
        raw = rel_path.strip()
        if not raw:
            return None
        workspace = self.workspace.resolve()
        candidate_path = Path(raw)
        if candidate_path.is_absolute():
            try:
                resolved = candidate_path.resolve()
                resolved.relative_to(workspace)
            except ValueError:
                return None
            return resolved
        rel = raw.replace("\\", "/").lstrip("/")
        if not rel or ".." in rel.split("/"):
            return None
        candidate = (self.workspace / rel).resolve()
        try:
            candidate.relative_to(workspace)
        except ValueError:
            return None
        return candidate
