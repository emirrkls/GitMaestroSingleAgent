import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from solo.agent.tools import ToolExecutor


class ToolExecutorTests(unittest.TestCase):
    def test_read_file_line_range(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sample = root / "sample.py"
            sample.write_text("line1\nline2\nline3\n", encoding="utf-8")
            tools = ToolExecutor(root, MagicMock())
            result = tools._read_file("sample.py", start_line=2, end_line=2)
            self.assertTrue(result["ok"])
            self.assertIn("line2", result["content"])
            self.assertEqual(result["start_line"], 2)

    def test_apply_edit_returns_context_on_failure(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sample = root / "mod.py"
            sample.write_text("def foo():\n    return 1\n", encoding="utf-8")
            tools = ToolExecutor(root, MagicMock())
            result = tools._apply_edit("mod.py", "def bar():", "def bar():\n    return 2\n")
            self.assertFalse(result["ok"])
            self.assertIn("context_excerpt", result)

    def test_read_file_rejects_outside_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            outside = Path(td).parent / "outside.txt"
            outside.write_text("secret", encoding="utf-8")
            tools = ToolExecutor(root, MagicMock())
            result = tools._read_file(str(outside.resolve()))
            self.assertFalse(result["ok"])
            self.assertEqual(result["error"], "invalid_path")


if __name__ == "__main__":
    unittest.main()
