"""text_utils: 标签序列化等纯函数.

所有纯函数, 无 LLM/DB 依赖, 单测最容易写.
"""
from __future__ import annotations

from typing import Any


def tags_to_text(tags: dict[str, Any]) -> str:
    """把 tag dict 转成简短文本 (用于 prompt)."""
    if not tags:
        return "无"
    fields = [
        "Hue_category_dominant", "Mat_dominant", "styleList", "Tone_Level",
        "Surface_Pattern", "Complexity", "Asset_Class",
    ]
    parts = []
    for f in fields:
        v = tags.get(f)
        if v:
            if isinstance(v, list):
                parts.append(f"{f}={','.join(str(x) for x in v)}")
            else:
                parts.append(f"{f}={v}")
    return "; ".join(parts) if parts else "无"
