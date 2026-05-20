import unittest

from solo.agent.json_utils import extract_json_object


class JsonUtilsTests(unittest.TestCase):
    def test_extracts_from_fence(self) -> None:
        raw = '```json\n{"action": "list_files"}\n```'
        self.assertEqual(extract_json_object(raw)["action"], "list_files")


if __name__ == "__main__":
    unittest.main()
