"""eval_manifest — 评测运行的元数据契约：缺字段写 UNKNOWN，不猜。

判据（2026-12-12）：同模型换 harness 可差 8.7 分，思考档 low→max 可从
37 涨到 69。分数不带 harness / thinking_budget / split / n 就不可比：
合并不同 harness 的分数当成模型差异，是本仓要堵的假绿的一种。

契约只有一条：``build_manifest`` 缺什么填 ``UNKNOWN``；``load_manifest``
读到缺字段同样填 ``UNKNOWN``（不从文件名、目录名反推）；``validate_manifest``
把哪些字段还是 UNKNOWN 列出来，让消费方决定要不要拒绝这次运行。
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import eval_manifest as em


class BuildManifestTests(unittest.TestCase):
    def test_missing_fields_become_unknown_not_guessed(self):
        m = em.build_manifest()
        self.assertEqual(m["harness"], em.UNKNOWN)
        self.assertEqual(m["thinking_budget"], em.UNKNOWN)
        self.assertEqual(m["split"], em.UNKNOWN)
        self.assertEqual(m["n"], em.UNKNOWN)

    def test_blank_strings_become_unknown(self):
        m = em.build_manifest(harness="  ", thinking_budget="", split="dev")
        self.assertEqual(m["harness"], em.UNKNOWN)
        self.assertEqual(m["thinking_budget"], em.UNKNOWN)
        self.assertEqual(m["split"], "dev")

    def test_full_manifest_keeps_values(self):
        m = em.build_manifest(harness="agent-harness", thinking_budget="max", split="test", n=200)
        self.assertEqual(m["harness"], "agent-harness")
        self.assertEqual(m["thinking_budget"], "max")
        self.assertEqual(m["split"], "test")
        self.assertEqual(m["n"], 200)
        self.assertEqual(em.validate_manifest(m), [])

    def test_invalid_n_is_a_caller_bug_not_unknown(self):
        with self.assertRaises(ValueError):
            em.build_manifest(n=-1)
        with self.assertRaises(ValueError):
            em.build_manifest(n="200")


class ValidateAndLoadTests(unittest.TestCase):
    def test_validate_lists_unknown_fields(self):
        problems = em.validate_manifest({"harness": "x", "n": 3})
        self.assertIn("thinking_budget", problems)
        self.assertIn("split", problems)
        self.assertNotIn("harness", problems)
        self.assertNotIn("n", problems)

    def test_load_fills_missing_keys_with_unknown(self):
        m = em.normalize_manifest({"harness": "agent-harness", "n": 42})
        self.assertEqual(m["harness"], "agent-harness")
        self.assertEqual(m["n"], 42)
        self.assertEqual(m["thinking_budget"], em.UNKNOWN)
        self.assertEqual(m["split"], em.UNKNOWN)

    def test_load_unknown_string_stays_unknown(self):
        m = em.normalize_manifest({"harness": em.UNKNOWN, "n": em.UNKNOWN})
        self.assertEqual(em.validate_manifest(m), list(em.REQUIRED_FIELDS))

    def test_write_load_roundtrip(self):
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "eval_manifest.json"
            m = em.build_manifest(
                harness="run_cases.py",
                thinking_budget="n/a-deterministic",
                split="cases.jsonl",
                n=20,
            )
            em.write_manifest(path, m)
            self.assertEqual(em.load_manifest(path), m)

    def test_render_names_every_field(self):
        text = em.render_confounds(em.build_manifest(harness="h", n=1))
        for field in em.REQUIRED_FIELDS:
            self.assertIn(field, text)


if __name__ == "__main__":
    unittest.main()
