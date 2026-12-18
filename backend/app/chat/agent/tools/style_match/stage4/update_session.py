"""Stage 4 · Step 5: update_floor_plan_session (写 DB).

把 new_scene_id / new_scene_version / status="scene_done" 写到 floor_plan_session.
可选附带 refreshed structural_info + viewports (供下次渲染跳过重建).

★ 失败模式:
  - update_session_fn 抛异常 → 向上抛 (orchestrator 接住返 error)
"""
from __future__ import annotations

import json
from typing import Any, Awaitable, Callable


async def update_floor_plan_session_db(
    db: Any,
    session: Any,
    new_scene_id: str,
    new_scene_version: int,
    refreshed_structural: str | None = None,
    refreshed_viewports: list[dict] | None = None,
    room_assets_map_json: str | None = None,
    update_session_fn: Callable[..., Awaitable[Any]] | None = None,
) -> dict[str, Any]:
    """Step 5: 写 floor_plan_session.

    额外支持写入 room_assets_map_json (★ 与 structural_info 同步失效).
    上游 apply_replacements 在拿到 refreshed_structural 后派生 room_assets_map,
    一起传进来.

    Returns:
        {"status": "ok"} on success
        {"error": "..."} if update_session_fn raises
    """
    if update_session_fn is None:
        from app.floor_plan.service import update_floor_plan_session
        update_session_fn = update_floor_plan_session

    update_kwargs: dict[str, Any] = dict(
        scene_id=new_scene_id,
        scene_version=new_scene_version,
        status="scene_done",
    )
    if refreshed_structural:
        update_kwargs["scene_structural_info"] = refreshed_structural
    if refreshed_viewports:
        update_kwargs["scene_viewports"] = json.dumps(refreshed_viewports, ensure_ascii=False)
    if room_assets_map_json is not None:
        update_kwargs["room_assets_map_json"] = room_assets_map_json

    try:
        await update_session_fn(db, session, **update_kwargs)
    except Exception as e:
        return {"error": f"update_floor_plan_session 失败: {e}"}
    return {"status": "ok"}
