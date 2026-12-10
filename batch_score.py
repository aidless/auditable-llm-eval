#!/usr/bin/env python3
"""批量质检 CLI：单表 JSONL（每行自带判据与答案）→ 逐条判定 + CSV + HTML 报告 + 汇总。

输入行格式（字段可别名）：
  {"id": "...", "output"|"answer"|"prediction": "模型回答",
   "reference_checks"|"checks": [{"type": "must_include_any_keywords",
                                   "value": ["指标", "metrics"]}, ...],
   "error": false}

用法：
  python3 batch_score.py --input items.jsonl --out-dir out/
  产出 out/scores.jsonl（逐条 score_one 结果）、out/summary.csv（id,score,...）、
       out/report.html（人读报告）、out/summary.json（批次汇总）。

纪律（fail-closed）：
- 任一行缺 id 或判据为空 → 整批拒绝（exit 2），不写半成品报告；
- runtime_error 行单独计数，不计入均分（沿用 score_one 口径）。
零第三方依赖：只用标准库 + copilot.score_copilot_run_v2.score_one。
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from copilot.score_copilot_run_v2 import _load, _out_text, score_one  # noqa: E402


def validate_rows(rows: list[dict]) -> list[str]:
    """返回错误清单；空 = 全行合法。"""
    errors = []
    seen: set = set()
    for i, row in enumerate(rows, 1):
        rid = row.get("id")
        if not rid:
            errors.append(f"第{i}行缺 id")
            continue
        if rid in seen:
            errors.append(f"第{i}行 id 重复: {rid}")
        seen.add(rid)
        checks = row.get("reference_checks") or row.get("checks")
        if not checks:
            errors.append(f"第{i}行({rid})判据为空(reference_checks/checks)")
    return errors


def score_rows(rows: list[dict]) -> tuple[list[dict], dict]:
    """逐行打分并产出批次汇总（纯函数，可测）。"""
    results = []
    for row in rows:
        results.append(score_one(row, _out_text(row), harness_error=bool(row.get("error"))))
    scored = [r["score"] for r in results if r["score"] is not None]
    check_fail: Counter = Counter()
    check_total: Counter = Counter()
    for r in results:
        for ctype, entry in r["exact_checks"].items():
            check_total[ctype] += 1
            if entry["passed"] is False:
                check_fail[ctype] += 1
    summary = {
        "n": len(results),
        "n_scored": len(scored),
        "n_runtime_error": sum(1 for r in results if r["runtime_error"]),
        "mean_score": round(sum(scored) / len(scored), 4) if scored else None,
        "n_unsupported_claims": sum(len(r["unsupported_claims"]) for r in results),
        "check_fail_counts": dict(check_fail),
        "check_total_counts": dict(check_total),
    }
    return results, summary


def write_outputs(results: list[dict], summary: dict, out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "scores.jsonl").open("w", encoding="utf-8") as f:
        for r in results:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with (out_dir / "summary.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "id",
                "task",
                "score",
                "runtime_error",
                "n_unsupported_claims",
                "missing_required_points",
            ]
        )
        for r in results:
            w.writerow(
                [
                    r["id"],
                    r["task"] or "",
                    r["score"],
                    r["runtime_error"],
                    len(r["unsupported_claims"]),
                    ";".join(r["missing_required_points"]),
                ]
            )
    (out_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    rows_html = "".join(
        "<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
            html.escape(str(r["id"])),
            html.escape(str(r["task"] or "")),
            r["score"],
            r["runtime_error"],
            len(r["unsupported_claims"]),
        )
        for r in results
    )
    (out_dir / "report.html").write_text(
        '<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">'
        "<title>批量质检报告</title></head><body>"
        "<h1>批量质检报告</h1>"
        f"<p>n={summary['n']}，已打分 {summary['n_scored']}，"
        f"运行时错误 {summary['n_runtime_error']}，均分 {summary['mean_score']}，"
        f"无支撑主张合计 {summary['n_unsupported_claims']}。</p>"
        '<table border="1"><tr><th>id</th><th>task</th><th>score</th>'
        "<th>runtime_error</th><th>无支撑主张数</th></tr>"
        f"{rows_html}</table></body></html>",
        encoding="utf-8",
    )
    return {
        "scores": out_dir / "scores.jsonl",
        "csv": out_dir / "summary.csv",
        "html": out_dir / "report.html",
        "summary": out_dir / "summary.json",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="批量质检：JSONL → 逐条判定 + CSV/HTML报告")
    ap.add_argument("--input", required=True, help="单表 JSONL（每行含 id/答案/判据）")
    ap.add_argument("--out-dir", default="batch_out", help="输出目录")
    args = ap.parse_args(argv)

    rows = _load(args.input)
    if not rows:
        print(f"输入为空: {args.input}", file=sys.stderr)
        return 2
    errors = validate_rows(rows)
    if errors:
        for e in errors:
            print(f"REJECT {e}", file=sys.stderr)
        return 2
    results, summary = score_rows(rows)
    paths = write_outputs(results, summary, Path(args.out_dir))
    print(
        f"n={summary['n']} scored={summary['n_scored']} "
        f"runtime_error={summary['n_runtime_error']} mean_score={summary['mean_score']}"
    )
    for name, p in paths.items():
        print(f"{name} -> {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
