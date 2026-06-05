import json
import tempfile
import unittest
from pathlib import Path

from solo.policies.benchmark_instance import load_manifest_jsonl, resolve_instance


class BenchmarkInstanceTests(unittest.TestCase):
    def test_load_and_resolve(self) -> None:
        payload = {
            "instance_id": "django__django-10924",
            "repo": "django/django",
            "base_commit": "abc123",
            "problem_statement": "Fix FilePathField callable path handling.",
            "fail_to_pass": ["model_fields.test_filepathfield.FilePathFieldTests.test_callable_path"],
            "test_runner": "pytest",
        }
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "manifest.jsonl"
            path.write_text(json.dumps(payload) + "\n", encoding="utf-8")
            instances = load_manifest_jsonl(path)
            self.assertEqual(len(instances), 1)
            self.assertEqual(instances[0].instance_id, "django__django-10924")
            resolved = resolve_instance(path, "django__django-10924")
            assert resolved is not None
            self.assertEqual(resolved.repo, "django/django")
            scenario = resolved.to_scenario()
            self.assertEqual(scenario["test_runner"], "pytest")


if __name__ == "__main__":
    unittest.main()
