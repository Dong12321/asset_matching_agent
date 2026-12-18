"""Stage 4 orchestrator: 5 步串联 + 固定资产替换入口.

5 步:
  1) patch_structural_info      改字典
  2) write_layout_result        平台写布局
  3) submit_build_scene_and_poll 提交 + 轮询
  4) refresh_viewports_with_fallback 3 源 fallback
  5) update_floor_plan_session_db    写 DB

每一步都返回 {"error": "..."} → orchestrator 早返回, 不污染后续.
任一注入点都可通过参数替换 → 单测极便利.
"""
from __future__ import annotations

import copy
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

from ..shared.llm_client import safe_print
from ..shared.models import AssetDecision, AssetTask, FixedReplacement, RoomDecision
from .build_scene import submit_build_scene_and_poll
from .patch_structural_info import patch_structural_info
from .refresh_viewports import refresh_viewports_with_fallback
from .update_session import update_floor_plan_session_db
from .write_layout import write_layout_result

logger = logging.getLogger(__name__)


def _dump_structural_info_debug(
    prefix: str,
    full_si: dict[str, Any] | None,
    modified_si: dict[str, Any],
) -> list[Path]:
    """★ 调试: 把 patch 前后的 structural_info 落盘,供 diff 分析字段缺失."""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    out_dir = Path("debug_structural_info")
    out_dir.mkdir(exist_ok=True)
    saved: list[Path] = []
    try:
        if full_si is not None:
            p1 = out_dir / f"{prefix}_{ts}_before_patch.json"
            p1.write_text(json.dumps(full_si, ensure_ascii=False, indent=2), encoding="utf-8")
            saved.append(p1)
        p2 = out_dir / f"{prefix}_{ts}_after_patch.json"
        p2.write_text(json.dumps(modified_si, ensure_ascii=False, indent=2), encoding="utf-8")
        saved.append(p2)
        safe_print(f"[STAGE4 DEBUG] structural_info 调试文件: {[str(s) for s in saved]}")
    except Exception as e:
        safe_print(f"[STAGE4 DEBUG] dump 失败(不影响主流程): {e}")
    return saved


async def apply_replacements(
    session: Any,
    db: Any,
    full_structural_info: dict[str, Any] | None,
    rooms_data: list[dict],
    room_decisions: list[RoomDecision],
    *,
    write_layout_fn: Callable[..., Awaitable[Any]] | None = None,
    submit_build_fn: Callable[..., Awaitable[Any]] | None = None,
    poll_fn: Callable[..., Awaitable[Any]] | None = None,
    get_struct_fn: Callable[..., Awaitable[Any]] | None = None,
    update_session_fn: Callable[..., Awaitable[Any]] | None = None,
) -> dict[str, Any]:
    """Stage 4 orchestrator: 5 步串联.

    Returns:
        成功: {"status": "success", "scene_id": ..., "scene_version": ..., ...}
        无效输入: {"status": "no_change", ...}
        任一失败: {"error": "..."}
    """
    # ---- Step 1: 改 structural_info ----
    # patch_structural_info 会原地修改 dict, 先深拷贝一份原始数据用于 debug
    full_si_before = copy.deepcopy(full_structural_info) if full_structural_info is not None else None
    modified_si, new_decisions = patch_structural_info(
        full_structural_info, rooms_data, room_decisions
    )
    if not new_decisions:
        return {"status": "no_change", "message": "无有效替换", "replacements": []}

    # ★ 调试: 落盘 patch 前后 structural_info
    debug_prefix = getattr(session, "conversation_id", None) or getattr(session, "id", "unknown")
    _dump_structural_info_debug(str(debug_prefix), full_si_before, modified_si)

    # ---- Step 2: 写布局 ----
    write_res = await write_layout_result(modified_si, write_layout_fn=write_layout_fn)
    if "error" in write_res:
        return write_res
    layout_id = write_res["layout_id"]

    # ---- Step 3: submit + poll build_scene ----
    build_res = await submit_build_scene_and_poll(
        layout_id, submit_build_fn=submit_build_fn, poll_fn=poll_fn
    )
    if "error" in build_res:
        return build_res
    new_scene_id = build_res["scene_id"]
    new_scene_version = build_res["scene_version"]
    build_scene_viewports = build_res.get("viewports", [])

    # ---- Step 4: refresh viewports (3 源 fallback) ----
    refresh_res = await refresh_viewports_with_fallback(
        new_scene_id,
        new_scene_version,
        build_scene_viewports=build_scene_viewports,
        get_struct_fn=get_struct_fn,
    )
    refreshed_viewports = refresh_res.get("viewports")
    refreshed_structural = refresh_res.get("structural_info")

    # ---- Step 5: 写 DB (★ 同步派生并写入 room_assets_map_json) ----
    room_assets_map_json: str | None = None
    if refreshed_structural:
        try:
            from ..stage1.parse_room_assets_map import parse_room_assets_map
            si_parsed = json.loads(refreshed_structural)
            if isinstance(si_parsed, dict):
                ram = parse_room_assets_map(si_parsed)
                if ram:
                    room_assets_map_json = json.dumps(ram, ensure_ascii=False)
        except (json.JSONDecodeError, TypeError, ValueError) as e:
            safe_print(f"[STAGE4] 派生 room_assets_map 失败: {e}, 跳过写入")

    update_res = await update_floor_plan_session_db(
        db,
        session,
        new_scene_id,
        new_scene_version,
        refreshed_structural=refreshed_structural,
        refreshed_viewports=refreshed_viewports,
        room_assets_map_json=room_assets_map_json,
        update_session_fn=update_session_fn,
    )
    if "error" in update_res:
        return update_res

    return {
        "status": "success",
        "scene_id": new_scene_id,
        "scene_version": new_scene_version,
        "layout_id": layout_id,
        "replacements": new_decisions,
        "structural_info_refreshed": bool(refreshed_structural),
        "message": f"搭配完成, 共替换 {len(new_decisions)} 个资产, 场景已重建。",
    }


# ===========================================================================
# ★ 卡点 3 主入口: 固定资产替换 (对照组)
# ===========================================================================

async def apply_fixed_replacements(
    session: Any,
    db: Any,
    full_structural_info: dict[str, Any] | None,
    rooms_data: list[dict],
    fixed: list[FixedReplacement],
    **kwargs,
) -> dict[str, Any]:
    """★ 卡点 3: 固定资产替换 — 不走 Stage 2 检索, 直接吃 list 跑 Stage 4.

    用法:
      await tool.execute_fixed_replace(
          session, db, full_si, rooms_data,
          fixed=[FixedReplacement(room_id, idx, new_model_id, payload)],
      )

    这条路径是渲染验证的对照组, 用来定位"是检索环节错还是渲染环节错":
      - execute_fixed_replace 成功 → Stage 2 检索环节是瓶颈
      - execute_fixed_replace 失败 → 渲染/平台环节是瓶颈
    """
    # 把 FixedReplacement 转成 RoomDecision (走 patch_structural_info 同一条路径)
    room_groups: dict[str, list[AssetDecision]] = {}
    for fr in fixed:
        task = AssetTask(
            room_id=fr.room_id,
            rule_furniture_index=fr.rule_furniture_index,
            original_category="",  # 固定资产不知道原 category
            category="",  # 固定资产不需要 cat
            old_raw_id="",  # 不知道
        )
        d = AssetDecision(task=task)
        d.selected_id = fr.new_model_id
        d.selected_payload = fr.new_payload or {}
        d.decision_reason = f"固定资产替换 (modelID={fr.new_model_id})"
        d.severity = "none"
        # new_path 留给 patch_structural_info 时构造
        room_groups.setdefault(fr.room_id, []).append(d)

    room_decisions = [RoomDecision(room_id=rid, decisions=room_groups[rid]) for rid in sorted(room_groups.keys())]
    return await apply_replacements(
        session, db, full_structural_info, rooms_data, room_decisions, **kwargs
    )


# 重导出, 兼容老 import
__all__ = [
    "AssetDecision",
    "AssetTask",
    "FixedReplacement",
    "apply_fixed_replacements",
    "apply_replacements",
    "patch_structural_info",
    "refresh_viewports_with_fallback",
    "submit_build_scene_and_poll",
    "update_floor_plan_session_db",
    "write_layout_result",
]
