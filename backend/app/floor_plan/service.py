from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import FloorPlanSession


async def get_or_create_floor_plan_session(
    db: AsyncSession,
    user_id: str,
    conversation_id: str,
) -> FloorPlanSession:
    """获取或创建户型图会话"""
    result = await db.execute(
        select(FloorPlanSession).where(
            FloorPlanSession.conversation_id == conversation_id,
            FloorPlanSession.user_id == user_id,
        )
    )
    session = result.scalar_one_or_none()

    if not session:
        session = FloorPlanSession(
            user_id=user_id,
            conversation_id=conversation_id,
            status="idle",
        )
        db.add(session)
        await db.commit()
        await db.refresh(session)

    return session


async def get_floor_plan_session(
    db: AsyncSession,
    conversation_id: str,
    user_id: str,
) -> Optional[FloorPlanSession]:
    """获取户型图会话"""
    result = await db.execute(
        select(FloorPlanSession).where(
            FloorPlanSession.conversation_id == conversation_id,
            FloorPlanSession.user_id == user_id,
        )
    )
    return result.scalar_one_or_none()


async def update_floor_plan_session(
    db: AsyncSession,
    session: FloorPlanSession,
    **kwargs,
) -> FloorPlanSession:
    """更新户型图会话状态"""
    for key, value in kwargs.items():
        if hasattr(session, key):
            setattr(session, key, value)

    session.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(session)
    return session


async def set_floor_plan_image(
    db: AsyncSession,
    session: FloorPlanSession,
    floor_plan_img_url: str,
) -> FloorPlanSession:
    """设置户型图图片"""
    return await update_floor_plan_session(
        db,
        session,
        floor_plan_img_url=floor_plan_img_url,
        status="waiting_floor_plan",
    )


async def set_layout_recognition_task(
    db: AsyncSession,
    session: FloorPlanSession,
    task_id: str,
) -> FloorPlanSession:
    """设置布局识别任务"""
    return await update_floor_plan_session(
        db,
        session,
        current_task_id=task_id,
        task_type="layout_recognition",
        task_status="running",
        status="layout_recognizing",
    )


async def set_layout_recognition_result(
    db: AsyncSession,
    session: FloorPlanSession,
    layout_id: str,
    layout_result_img_url: str,
    structural_info: dict,
) -> FloorPlanSession:
    """设置布局识别结果"""
    return await update_floor_plan_session(
        db,
        session,
        layout_id=layout_id,
        layout_result_img_url=layout_result_img_url,
        layout_structural_info=json.dumps(structural_info, ensure_ascii=False),
        task_status="success",
        status="layout_done",
    )


async def set_build_scene_task(
    db: AsyncSession,
    session: FloorPlanSession,
    task_id: str,
) -> FloorPlanSession:
    """设置场景搭建任务"""
    return await update_floor_plan_session(
        db,
        session,
        current_task_id=task_id,
        task_type="build_scene",
        task_status="running",
        status="building_scene",
    )


async def set_build_scene_result(
    db: AsyncSession,
    session: FloorPlanSession,
    scene_id: str,
    scene_version: int,
    assets: list,
    viewports: list,
) -> FloorPlanSession:
    """设置场景搭建结果"""
    return await update_floor_plan_session(
        db,
        session,
        scene_id=scene_id,
        scene_version=scene_version,
        scene_assets=json.dumps(assets, ensure_ascii=False),
        scene_viewports=json.dumps(viewports, ensure_ascii=False),
        task_status="success",
        status="scene_done",
    )


async def set_task_error(
    db: AsyncSession,
    session: FloorPlanSession,
    error: str,
) -> FloorPlanSession:
    """设置任务错误"""
    return await update_floor_plan_session(
        db,
        session,
        task_status="failed",
        task_error=error,
        status="error",
    )


async def reset_session(
    db: AsyncSession,
    session: FloorPlanSession,
) -> FloorPlanSession:
    """重置会话（保留户型图）"""
    return await update_floor_plan_session(
        db,
        session,
        status="idle",
        layout_id="",
        layout_result_img_url="",
        layout_structural_info="",
        scene_id="",
        scene_version=0,
        scene_assets="",
        scene_viewports="",
        current_task_id="",
        task_type="",
        task_status="",
        task_error="",
        # ★ 旧 selected_room_id 已删, 由 active_focus_json 在 Stage 1 完成时维护
        active_focus_json="",
        room_assets_map_json="",
        latest_render_images="[]",
        reference_image_understanding_json="{}",
    )


async def sync_session_after_scene_rebuild(
    db: AsyncSession,
    session: FloorPlanSession,
    new_structural_info_raw: str,
) -> FloorPlanSession:
    """★ 场景重建 (replace_asset / build_scene) 后同步派生缓存.

    做的事:
      1) 重新从 new_structural_info 派生 room_assets_map_json
      2) active_focus_json: 删掉已经不存在的 room key (新 room 不主动加, 等用户提)

    Args:
        db: async session
        session: FloorPlanSession
        new_structural_info_raw: 平台最新返回的 scene_structural_info 字符串

    Returns:
        更新后的 session
    """
    update_kwargs: dict = {}

    # 1) 派生 room_assets_map
    try:
        si = json.loads(new_structural_info_raw)
    except Exception:
        si = None
    if isinstance(si, dict):
        try:
            from app.chat.agent.tools.style_match.stage1.parse_room_assets_map import (
                parse_room_assets_map,
            )
            new_map = parse_room_assets_map(si)
            update_kwargs["room_assets_map_json"] = json.dumps(new_map, ensure_ascii=False)
        except Exception as e:
            # 派生失败不要阻断, 留旧值
            print(f"[sync_session_after_scene_rebuild] parse_room_assets_map failed: {e}", flush=True)

    # 2) 同步 active_focus (只删不增)
    current_focus = _parse_active_focus(session.active_focus_json)
    if isinstance(si, dict) and isinstance(si.get("rooms"), list):
        valid_room_ids = {
            r.get("_id", "") for r in si.get("rooms", [])
            if isinstance(r, dict) and r.get("_id")
        }
        synced_focus = {
            rid: cats for rid, cats in current_focus.items()
            if rid in valid_room_ids
        }
        update_kwargs["active_focus_json"] = json.dumps(synced_focus, ensure_ascii=False)

    if update_kwargs:
        return await update_floor_plan_session(db, session, **update_kwargs)
    return session


def _parse_active_focus(raw: str | None) -> dict[str, list[str]]:
    """★ 解析 active_focus_json 字符串, 损坏/空返 {}.

    形态: {room_id: [mapped_cat, ...]}
    """
    if not raw:
        return {}
    try:
        loaded = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
    if not isinstance(loaded, dict):
        return {}
    # 兜底: 保证 value 是 list[str]
    out: dict[str, list[str]] = {}
    for rid, cats in loaded.items():
        if not isinstance(rid, str):
            continue
        if isinstance(cats, list):
            out[rid] = [str(c) for c in cats if isinstance(c, (str, int))]
        elif isinstance(cats, str):
            out[rid] = [cats]
    return out


async def resolve_scene_room_ids(
    session: FloorPlanSession,
    db: AsyncSession | None = None,
) -> tuple[list[dict], dict]:
    """从 session 解析所有真实 room_id, 多源 fallback.

    优先级:
      1. session.scene_structural_info.rooms[]._id   (build_scene 工具成功刷新后应有)
      2. session.layout_structural_info.rooms[]._id   (build_scene 没刷新时兜底)
      3. platform_client.get_structural_info(scene_id, scene_version) live 拉取
         (DB 完全没存时, 现场从平台拉; 同时把结果回写 DB, 下次直接命中)

    Returns:
        (rooms_list, diag_dict)
        rooms_list: [{"_id": "bedroom_0", "name": "卧室"}, ...]
    """
    diag: dict = {
        "source": "",            # 实际命中的来源: scene/layout/live/empty
        "raw_len": 0,            # DB 里 scene_structural_info 字符串长度
        "parsed_keys": [],       # 解析后顶层 keys
        "fallback_used": False,  # 是否走了非主路径
        "live_fetched": False,   # 是否做了 live 拉取
    }

    async def _extract_from_raw(raw: str) -> list[dict]:
        try:
            sinfo = json.loads(raw)
        except Exception:
            return []
        if not isinstance(sinfo, dict):
            return []
        if not diag["parsed_keys"]:
            diag["parsed_keys"] = list(sinfo.keys())[:10]
        rooms = sinfo.get("rooms")
        if not isinstance(rooms, list):
            return []
        return [r for r in rooms if isinstance(r, dict) and r.get("_id")]

    # 1 + 2: 先试 DB 里的两个字段
    for source_name, raw in [
        ("scene", session.scene_structural_info),
        ("layout", session.layout_structural_info),
    ]:
        if not raw:
            continue
        diag["raw_len"] = max(diag["raw_len"], len(raw))
        rooms = await _extract_from_raw(raw)
        if rooms:
            diag["source"] = source_name
            if source_name == "layout":
                diag["fallback_used"] = True
            return rooms, diag

    # 3: DB 都解析不到, 但有 scene_id, 现场从平台拉
    if session.scene_id and session.scene_version:
        try:
            from app.floor_plan.platform_client import platform_client
            r = await platform_client.get_structural_info(
                session.scene_id, session.scene_version
            )
            if r.get("code") in (0, 200):
                raw = r.get("data", {}).get("structural_info", "")
                if raw:
                    diag["live_fetched"] = True
                    diag["raw_len"] = len(raw)
                    rooms = await _extract_from_raw(raw)
                    if rooms:
                        diag["source"] = "live"
                        diag["fallback_used"] = True
                        # 回写 DB, 下次 chat / style_match 直接命中
                        if db is not None:
                            try:
                                session.scene_structural_info = raw
                                await db.commit()
                            except Exception:
                                await db.rollback()
                        return rooms, diag
        except Exception as e:
            diag["live_fetch_error"] = str(e)[:200]

    diag["source"] = "empty"
    return [], diag


def get_session_status_message(session: FloorPlanSession) -> dict:
    """获取会话状态信息（用于前端展示）"""
    status_messages = {
        "idle": {"message": "请上传户型图以开始", "can_proceed": False},
        "waiting_floor_plan": {"message": "已收到户型图，等待处理", "can_proceed": True},
        "layout_recognizing": {"message": "正在识别户型图布局...", "can_proceed": False},
        "layout_done": {"message": "户型图识别完成，请确认或选择房间", "can_proceed": True},
        "building_scene": {"message": "正在搭建3D场景...", "can_proceed": False},
        "scene_done": {"message": "场景搭建完成，可以进行资产替换", "can_proceed": True},
        "rendering": {"message": "正在渲染视角...", "can_proceed": False},
        "render_done": {"message": "视角渲染完成", "can_proceed": True},
        "error": {"message": f"处理出错: {session.task_error}", "can_proceed": True},
    }

    info = status_messages.get(session.status, {"message": "未知状态", "can_proceed": False})

    # 从 session 同步解析所有真实 room_id (2 源 fallback: scene -> layout)
    # 注意: 本函数同步保留, live fetch 由调用方在 async 上下文里预填
    scene_room_ids: list[str] = []
    for source_name, raw in [
        ("scene", session.scene_structural_info),
        ("layout", session.layout_structural_info),
    ]:
        if not raw:
            continue
        try:
            sinfo = json.loads(raw)
        except Exception:
            continue
        if not isinstance(sinfo, dict):
            continue
        rooms = sinfo.get("rooms")
        if not isinstance(rooms, list) or not rooms:
            continue
        scene_room_ids = [r.get("_id", "") for r in rooms if isinstance(r, dict) and r.get("_id")]
        if scene_room_ids:
            break

    reference_understanding: dict | None = None
    try:
        parsed_reference = json.loads(
            getattr(session, "reference_image_understanding_json", "{}") or "{}"
        )
        if isinstance(parsed_reference, dict) and parsed_reference:
            reference_understanding = parsed_reference
    except (json.JSONDecodeError, TypeError):
        reference_understanding = None

    return {
        "status": session.status,
        "message": info["message"],
        "can_proceed": info["can_proceed"],
        "floor_plan_img_url": session.floor_plan_img_url or None,
        "layout_id": session.layout_id or None,
        "layout_result_img_url": session.layout_result_img_url or None,
        "scene_id": session.scene_id or None,
        "scene_version": session.scene_version,
        "design_style": session.design_style,
        "active_focus": _parse_active_focus(session.active_focus_json),
        "reference_image_understanding": reference_understanding,
        "scene_room_ids": scene_room_ids,
        "current_task_id": session.current_task_id or None,
        "task_type": session.task_type or None,
        "task_status": session.task_status or None,
        "task_error": session.task_error or None,
    }


async def get_session_status_message_async(
    session: FloorPlanSession,
    db: AsyncSession | None = None,
) -> dict:
    """async 版本: 额外做 live fetch 兜底, 并返回 diag 字段. 用于 /floor-plan/sessions/{id}/status."""
    base = get_session_status_message(session)
    rooms_data, diag = await resolve_scene_room_ids(session, db=db)
    if rooms_data:
        base["scene_room_ids"] = [r["_id"] for r in rooms_data if r.get("_id")]
    base["scene_structural_info_diag"] = diag
    return base
