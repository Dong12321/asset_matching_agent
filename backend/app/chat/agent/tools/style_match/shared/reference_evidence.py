"""A3 最终方案中的参考图视觉约束证据。

该模块只做可复算的自动预核验；渲染图是否真正体现约束仍需人工确认。
"""
from __future__ import annotations

import ast
import re
from typing import Any

from .models import RoomDecision
from .reference_schema import REFERENCE_CATEGORY_COMPATIBILITY


def _values(value: Any) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, (list, tuple, set)):
        return {str(item).strip() for item in value if str(item).strip()}
    text = str(value).strip()
    if not text:
        return set()
    if text.startswith("[") and text.endswith("]"):
        try:
            parsed = ast.literal_eval(text)
            if isinstance(parsed, (list, tuple, set)):
                return {str(item).strip() for item in parsed if str(item).strip()}
        except (SyntaxError, ValueError):
            pass
    return {part.strip() for part in re.split(r"[,，、/;；|]", text) if part.strip()}


def evaluate_reference_selection(
    reference: dict[str, Any] | None,
    room_decisions: list[RoomDecision],
) -> dict[str, Any]:
    """核验最终选中资产是否携带至少一项参考图关键约束。"""
    if not reference:
        return {
            "applicable": False,
            "automatic_key_visual_hit": False,
            "hit_dimensions": [],
            "manual_review_status": "not_applicable",
        }

    reference_category = str(reference.get("furniture_type") or "")
    compatible_categories = {
        reference_category,
        *REFERENCE_CATEGORY_COMPATIBILITY.get(reference_category, ()),
    } - {""}
    expected = {
        "core_category": sorted(compatible_categories),
        "style": [str(reference.get("style"))] if reference.get("style") else [],
        "main_color": [str(item) for item in reference.get("dominant_colors") or []],
        "material": [str(item) for item in reference.get("dominant_materials") or []],
    }

    selected_assets: list[dict[str, Any]] = []
    aggregate_hits: set[str] = set()
    for room in room_decisions:
        for decision in room.decisions:
            if not decision.selected_id:
                continue
            payload = decision.selected_payload or {}
            actual_category = str(payload.get("category") or decision.task.category or "")
            actual = {
                "core_category": [actual_category] if actual_category else [],
                "style": sorted(_values(payload.get("styleList"))),
                "main_color": sorted(_values(payload.get("Hue_category_dominant"))),
                "material": sorted(_values(payload.get("Mat_category_dominant"))),
            }
            hits: list[str] = []
            if compatible_categories and actual_category in compatible_categories:
                hits.append("core_category")
            if set(expected["style"]) & set(actual["style"]):
                hits.append("style")
            if set(expected["main_color"]) & set(actual["main_color"]):
                hits.append("main_color")
            if set(expected["material"]) & set(actual["material"]):
                hits.append("material")
            aggregate_hits.update(hits)
            selected_assets.append({
                "room_id": room.room_id,
                "model_id": decision.selected_id,
                "category": decision.task.category,
                "actual": actual,
                "hit_dimensions": hits,
            })

    return {
        "applicable": True,
        "expected": expected,
        "selected_assets": selected_assets,
        "automatic_key_visual_hit": bool(aggregate_hits),
        "hit_dimensions": sorted(aggregate_hits),
        "manual_review_required": True,
        "manual_review_status": "pending",
        "manual_review_note": "需结合最终渲染图确认至少一项关键视觉约束被实际体现",
    }
