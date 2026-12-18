"""Stage 4 · Step 1: patch_structural_info (纯函数).

把 RoomDecision 列表应用到 structural_info["rooms"][i].rule_furniture[idx]._id,
返回修改后的 structural_info + 替换日志.

★ 纯函数: 不调任何外部 (LLM/DB/网络).
★ 单测要点: rooms_data 缺失/越界/selected_payload 缺失/build_vrscene_id 失败.
"""
from __future__ import annotations

from typing import Any, Callable

from ..shared.models import AssetDecision, RoomDecision


def patch_structural_info(
    full_structural_info: dict[str, Any] | None,
    rooms_data: list[dict],
    room_decisions: list[RoomDecision],
    build_vrscene_id_fn: Callable | None = None,
    get_asset_fn: Callable | None = None,
) -> tuple[dict[str, Any], list[dict]]:
    """纯函数: 改 structural_info, 不发任何外部请求.

    Args:
        full_structural_info: 完整 structural_info dict (含 rooms)
        rooms_data: 房间数据列表 (full_structural_info 缺失时作为 fallback)
        room_decisions: Stage 3 输出, 按房间聚类的决策

    Returns:
        (modified_structural_info, new_decisions_log)
        new_decisions_log 元素: {room_id, category, old_raw_id, new_path, model_id, model_name, reason}
    """
    if build_vrscene_id_fn is None:
        from app.chat.agent.tools.floor_plan_tools import _build_vrscene_id as _default
        build_vrscene_id_fn = _default
    if get_asset_fn is None:
        from app.vector.payload_service import payload_service
        def _default_get(mid):
            return payload_service.get_asset(mid)
        get_asset_fn = _default_get

    if isinstance(full_structural_info, dict) and "rooms" in full_structural_info:
        writable_rooms = full_structural_info.get("rooms", []) or []
    else:
        writable_rooms = rooms_data

    rooms_map = {r.get("_id"): r for r in writable_rooms if isinstance(r, dict) and r.get("_id")}
    new_decisions: list[dict] = []

    # 铺平 RoomDecision → AssetDecision, 保持原有顺序
    decisions: list[AssetDecision] = []
    for rd in room_decisions:
        decisions.extend(rd.decisions)

    for d in decisions:
        if not d.selected_payload:
            continue
        # 拿完整 payload (含 filePath / level1/2/3)
        payload = d.selected_payload
        if not payload.get("filePath"):
            asset = get_asset_fn(d.selected_id) or {}
            payload = asset.get("payload", {}) if isinstance(asset, dict) else {}
        # 构造新 path
        if not d.new_path:
            d.new_path = build_vrscene_id_fn(payload.get("filePath", ""))
        if not d.new_path:
            continue
        target_room = rooms_map.get(d.task.room_id)
        if not target_room:
            continue
        rf = target_room.get("rule_furniture", [])
        idx = d.task.rule_furniture_index
        if idx >= len(rf):
            continue
        old_raw = rf[idx].get("_id", "")
        rf[idx]["_id"] = d.new_path
        new_decisions.append({
            "room_id": d.task.room_id,
            "category": d.task.category,
            "old_raw_id": old_raw,
            "new_path": d.new_path,
            "model_id": d.selected_id,
            "model_name": payload.get("modelName", ""),
            "reason": d.decision_reason,
        })

    if isinstance(full_structural_info, dict) and "rooms" in full_structural_info:
        return full_structural_info, new_decisions
    return {"rooms": rooms_data}, new_decisions
