"""OpenAI-compatible tool schemas for DeepSeek / NVIDIA chat completions."""

from __future__ import annotations

TOOL_DEFINITIONS: list[dict[str, object]] = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List up to N source files in the workspace (skips .git, node_modules, venv).",
            "parameters": {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a UTF-8 text file from the workspace. Use line ranges for large files.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Relative path from repo root."},
                    "start_line": {
                        "type": "integer",
                        "description": "1-based start line (optional).",
                    },
                    "end_line": {
                        "type": "integer",
                        "description": "1-based inclusive end line (optional).",
                    },
                },
                "required": ["path"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_text",
            "description": "Search the workspace with ripgrep (falls back to Python scan).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Substring or regex to find."},
                },
                "required": ["query"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "apply_edit",
            "description": (
                "Replace old_snippet with new_snippet in path. "
                "old_snippet must match the file exactly once; copy verbatim from read_file."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "old_snippet": {"type": "string"},
                    "new_snippet": {"type": "string"},
                },
                "required": ["path", "old_snippet", "new_snippet"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "apply_unified_diff",
            "description": "Apply a unified diff patch to the workspace via git apply.",
            "parameters": {
                "type": "object",
                "properties": {
                    "patch": {"type": "string", "description": "Unified diff text."},
                },
                "required": ["patch"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_tests",
            "description": (
                "Run tests. On SWE-bench: empty command runs official Docker harness; "
                "pytest/unittest runs quick local checks. "
                "Do not pass git/shell/debug commands — use read_file/search_text instead."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Optional test command; defaults to benchmark targets.",
                    },
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish",
            "description": "End the run with a final decision after verifying tests when possible.",
            "parameters": {
                "type": "object",
                "properties": {
                    "final_decision": {
                        "type": "string",
                        "enum": ["commit_ready", "reject", "human_escalation"],
                    },
                    "commit_message": {"type": "string"},
                    "pr_body": {"type": "string"},
                    "rationale": {"type": "string"},
                },
                "required": ["final_decision", "rationale"],
                "additionalProperties": False,
            },
        },
    },
]
