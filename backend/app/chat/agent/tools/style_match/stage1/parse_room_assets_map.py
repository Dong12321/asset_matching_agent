"""★ 解析器: structural_info → room_assets_map.

形态: {room_id: {qdrant_cat: [original_cat, ...]}}.
来源: scene_structural_info["rooms"][i]["rule_furniture"][j]["category"].
适用: Stage 1 输入, 每次渲染后失效并重算.
"""
from __future__ import annotations

import logging
from typing import Any

from .resolve_rooms_and_cats import strict_struct_to_db_cat

logger = logging.getLogger(__name__)


def parse_room_assets_map(structural_info: dict[str, Any] | None) -> dict[str, dict[str, list[str]]]:
    """★ 从 scene_structural_info 派生 room_assets_map.

    输入: scene_structural_info 解码后的 dict.
    流程:
      1) 取 structural_info["rooms"] = [{_id, name, rule_furniture: [...]}, ...]
      2) 对每个 room, 收集 rule_furniture[].category
      3) 走 strict_struct_to_db_cat() 映射到 Qdrant 144 cat
      4) 保留 original_cat → qdrant_cat 的映射关系
      5) 映射失败的 cat 显式记 logger.warning

    Args:
        structural_info: 已解码的 scene_structural_info dict, None 返空 map.

    Returns:
        {room_id: {qdrant_cat: [original_cat, ...]}}, 缺失字段静默跳过.
    """
    out: dict[str, dict[str, list[str]]] = {}
    if not isinstance(structural_info, dict):
        return out

    rooms = structural_info.get("rooms", [])
    if not isinstance(rooms, list):
        return out

    for room in rooms:
        if not isinstance(room, dict):
            continue
        rid = room.get("_id", "")
        if not rid:
            continue
        rft = room.get("rule_furniture", [])
        if not isinstance(rft, list):
            out[rid] = {}
            continue

        mapping: dict[str, set[str]] = {}
        for rf in rft:
            if not isinstance(rf, dict):
                continue
            original_cat = rf.get("category", "")
            if not original_cat:
                continue
            qcat = strict_struct_to_db_cat(original_cat)
            if qcat:
                mapping.setdefault(qcat, set()).add(original_cat)
            else:
                logger.warning(
                    "[parse_room_assets_map] room=%s cat=%s 映射失败, 跳过",
                    rid, original_cat,
                )
        out[rid] = {qcat: sorted(ocats) for qcat, ocats in mapping.items()}
    return out
