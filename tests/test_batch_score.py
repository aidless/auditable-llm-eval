"""batch_score 纯函数测试：校验闸（缺id/空判据/重复id整批拒绝）+ 打分汇总口径。"""

import sys
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO_ROOT))

from batch_score import score_rows, validate_rows  # noqa: E402

GOOD = {
    "id": "a1",
    "output": "这里有 metrics 和验证集。",
    "reference_checks": [{"type": "must_include_any_keywords", "value": ["metrics", "accuracy"]}],
}
BAD_ANSWER = {
    "id": "a2",
    "answer": "随便答一句无关的话。",
    "checks": [{"type": "must_include_any_keywords", "value": ["accuracy"]}],
}


class TestValidateRows(unittest.TestCase):
    def test_good_rows_pass(self):
        self.assertEqual(validate_rows([GOOD, BAD_ANSWER]), [])

    def test_missing_id_rejected(self):
        self.assertTrue(
            any(
                "缺 id" in e
                for e in validate_rows(
                    [
                        {
                            "output": "x",
                            "reference_checks": [
                                {"type": "must_include_any_keywords", "value": ["x"]}
                            ],
                        }
                    ]
                )
            )
        )

    def test_empty_checks_rejected(self):
        errs = validate_rows([{"id": "x", "output": "y"}])
        self.assertTrue(any("判据为空" in e for e in errs))

    def test_duplicate_id_rejected(self):
        errs = validate_rows([GOOD, dict(GOOD)])
        self.assertTrue(any("重复" in e for e in errs))


class TestScoreRows(unittest.TestCase):
    def test_pass_and_fail_scores(self):
        results, summary = score_rows([GOOD, BAD_ANSWER])
        by_id = {r["id"]: r for r in results}
        self.assertEqual(by_id["a1"]["score"], 1.0)
        self.assertEqual(by_id["a2"]["score"], 0.0)
        self.assertEqual(summary["n"], 2)
        self.assertEqual(summary["n_scored"], 2)
        self.assertEqual(summary["mean_score"], 0.5)
        self.assertEqual(summary["check_fail_counts"], {"must_include_any_keywords": 1})

    def test_runtime_error_excluded_from_mean(self):
        row = dict(GOOD, id="a3", error=True)
        _, summary = score_rows([row, BAD_ANSWER])
        self.assertEqual(summary["n_runtime_error"], 1)
        self.assertEqual(summary["mean_score"], 0.0)  # 只剩 BAD_ANSWER 计入

    def test_alias_fields_answer_and_checks(self):
        # BAD_ANSWER 用 answer/checks 别名字段，已在上一例覆盖判分路径
        results, _ = score_rows([BAD_ANSWER])
        self.assertEqual(results[0]["id"], "a2")


if __name__ == "__main__":
    unittest.main()
