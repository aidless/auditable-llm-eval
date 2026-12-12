"""eval_manifest.py — 评测运行元数据契约（harness / thinking / split / n）。

为什么需要它：一份分数如果不写清是哪个 harness、什么思考档、哪个
split、多少样本，就不能和另一份分数比较——同模型换 harness 能差
8.7 分，思考档 low→max 能从 37 涨到 69（2026-12 评测笔记实测口径）。
把不同 harness/思考档的分数合并排名，是假绿的一种。

契约只有一条：缺字段写 ``UNKNOWN``，不猜。``load_manifest`` 读到旧
文件缺字段时同样补 ``UNKNOWN``，绝不从文件名或目录名反推。
``validate_manifest`` 列出仍是 UNKNOWN 的字段，由消费方决定拒收。
"""

from __future__ import annotations

import json
from pathlib import Path

UNKNOWN = "UNKNOWN"
REQUIRED_FIELDS = ("harness", "thinking_budget", "split", "n")


def _clean_str(value) -> str:
    if value is None:
        return UNKNOWN
    text = str(value).strip()
    return text or UNKNOWN


def _clean_n(value):
    if value is None or (isinstance(value, str) and not value.strip()):
        return UNKNOWN
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"manifest n must be an int >= 0 or missing, got {value!r}")
    if value < 0:
        raise ValueError(f"manifest n must be >= 0, got {value}")
    return value


def build_manifest(harness=None, thinking_budget=None, split=None, n=None) -> dict:
    """组装一份 manifest；没给的字段是 UNKNOWN，n 类型错是调用方 bug（抛错）。"""
    return {
        "harness": _clean_str(harness),
        "thinking_budget": _clean_str(thinking_budget),
        "split": _clean_str(split),
        "n": _clean_n(n),
    }


def normalize_manifest(raw: dict) -> dict:
    """把任意 dict 补齐成四字段；缺键或空值一律 UNKNOWN，不反推。"""
    raw = raw or {}
    n = raw.get("n")
    return {
        "harness": _clean_str(raw.get("harness")),
        "thinking_budget": _clean_str(raw.get("thinking_budget")),
        "split": _clean_str(raw.get("split")),
        "n": UNKNOWN if n is None or n == UNKNOWN else _clean_n(n),
    }


def validate_manifest(manifest: dict) -> list:
    """返回仍为 UNKNOWN（或缺失）的字段名清单；空清单 = 元数据齐全。"""
    normalized = normalize_manifest(manifest)
    return [f for f in REQUIRED_FIELDS if normalized[f] == UNKNOWN]


def write_manifest(path, manifest: dict) -> Path:
    path = Path(path)
    path.write_text(
        json.dumps(normalize_manifest(manifest), ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )
    return path


def load_manifest(path) -> dict:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return normalize_manifest(raw)


def render_confounds(manifest: dict) -> str:
    """四行人读清单：每个字段一行，UNKNOWN 的明确写出来源缺失。"""
    normalized = normalize_manifest(manifest)
    lines = []
    for field in REQUIRED_FIELDS:
        value = normalized[field]
        suffix = "（缺失，未猜测）" if value == UNKNOWN else ""
        lines.append(f"- {field}: {value}{suffix}")
    return "\n".join(lines)
