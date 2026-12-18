"""batch_render 工具：并发渲染客厅/餐厅/卧室三个空间的视角。

style_match 完成后调用此工具获取渲染图。
"""
from __future__ import annotations

import json
from typing import Any

from app.chat.agent.tools.base import BaseTool
from app.chat.agent.tools.floor_plan_tools import _get_scene_structural_info
from app.database.postgres import AsyncSessionLocal
from app.floor_plan.platform_client import platform_client, poll_task
from app.floor_plan.service import get_floor_plan_session, update_floor_plan_session

# 默认渲染的目标房间 (兜底)
_DEFAULT_ROOM_IDS = ["livingroom_0", "kitchen_0", "bedroom_0"]


def _active_room_ids_from_session(session: Any) -> list[str]:
    """从 session.active_focus_json 里解析用户当前聚焦的房间列表."""
    raw = getattr(session, "active_focus_json", "") or ""
    if not raw:
        return []
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return sorted(data.keys())
    except (json.JSONDecodeError, TypeError):
        pass
    return []


class BatchRenderTool(BaseTool):
    """并发渲染多个空间的视角图片"""
    name = "batch_render"
    description = (
        "并发渲染多个空间的效果图，默认从用户当前聚焦房间(active_focus)读取。"
        "style_match 完成后调用此工具获取渲染图。"
        "返回每个空间的渲染图片URL。"
    )

    async def execute(
        self,
        conversation_id: str,
        rooms: list[str] | None = None,
        **kwargs,
    ) -> dict[str, Any]:
        import asyncio

        user_id = kwargs.get("user_id", "")

        async with AsyncSessionLocal() as db:
            session = await get_floor_plan_session(db, conversation_id, user_id)
            if not session or not session.scene_id:
                return {"error": "尚未完成场景搭建，无法渲染"}

            # 优先用显式传入的 rooms, 否则从 active_focus 读取, 兜底默认三间
            if rooms:
                target_room_ids = rooms
            else:
                active_rooms = _active_room_ids_from_session(session)
                target_room_ids = active_rooms if active_rooms else _DEFAULT_ROOM_IDS

            # 1. 获取 viewports
            viewports = []
            if session.scene_viewports:
                try:
                    viewports = json.loads(session.scene_viewports)
                except Exception:
                    pass

            if not viewports:
                try:
                    result = await platform_client.get_structural_info(
                        session.scene_id, session.scene_version or 1
                    )
                    if result.get("code") in (0, 200):
                        data = result.get("data", {})
                        viewports = data.get("viewports", [])
                        if not viewports:
                            raw = data.get("structural_info", "")
                            if raw:
                                si = json.loads(raw) if isinstance(raw, str) else raw
                                viewports = si.get("viewports", []) if isinstance(si, dict) else []
                        if viewports:
                            await update_floor_plan_session(
                                db, session,
                                scene_viewports=json.dumps(viewports, ensure_ascii=False),
                            )
                except Exception as e:
                    return {"error": f"获取视角配置失败: {e}"}

            if not viewports:
                return {"error": "未找到可用视角配置"}

            # 2. 筛选目标房间，每个房间只取一个 viewport（优先 type=normal）
            room_viewport_map: dict[str, dict] = {}
            for vp in viewports:
                if not isinstance(vp, dict):
                    continue
                room_id = vp.get("room_id", "")
                if room_id not in target_room_ids:
                    continue
                if room_id not in room_viewport_map:
                    room_viewport_map[room_id] = vp
                elif vp.get("type") == "normal" and room_viewport_map[room_id].get("type") != "normal":
                    room_viewport_map[room_id] = vp

            target_viewports = list(room_viewport_map.values())

            if not target_viewports:
                available = [vp.get("room_id", "") for vp in viewports if isinstance(vp, dict)]
                return {"error": f"未找到目标房间视角，可用room_id: {available}"}

            # 3. 并发提交渲染任务
            async def submit_and_poll(vp: dict) -> dict:
                room_id = vp.get("room_id", "")
                vp_name = vp.get("name", room_id)
                try:
                    task_id = await platform_client.submit_viewport_render(
                        session.scene_id,
                        session.scene_version or 1,
                        vp,
                    )
                    poll_result = await poll_task(
                        platform_client, "render", task_id,
                        max_retries=60, interval=3,
                    )
                    print(f"[BATCH_RENDER] poll_result for {room_id}: {json.dumps(poll_result, ensure_ascii=False)}", flush=True)
                    task_result = poll_result.get("task_result", {})
                    data = task_result.get("data", {}) if isinstance(task_result, dict) else {}
                    image_url = data.get("result_img_url", "") if isinstance(data, dict) else ""
                    print(f"[BATCH_RENDER] {room_id} image_url={image_url[:80] if image_url else '(empty)'}", flush=True)
                    return {
                        "room_id": room_id,
                        "viewport_name": vp_name,
                        "image_url": image_url,
                        "success": bool(image_url),
                    }
                except Exception as e:
                    print(f"[BATCH_RENDER] {room_id} exception: {e}", flush=True)
                    return {
                        "room_id": room_id,
                        "viewport_name": vp_name,
                        "image_url": "",
                        "success": False,
                        "error": str(e),
                    }

            results = await asyncio.gather(*[submit_and_poll(vp) for vp in target_viewports])

            success_count = sum(1 for r in results if r["success"])

            # ★ 写 latest_render_images, 供 chat 路径注入 multimodal
            # 限 3 张, 跟 batch_render 默认 3 房对应
            image_urls = [
                r["image_url"] for r in results
                if r.get("success") and r.get("image_url")
            ][:3]
            if image_urls:
                try:
                    await update_floor_plan_session(
                        db, session,
                        latest_render_images=json.dumps(image_urls, ensure_ascii=False),
                    )
                except Exception as e:
                    print(f"[BATCH_RENDER] save latest_render_images failed: {e}", flush=True)

            return {
                "status": "success" if success_count > 0 else "failed",
                "renders": results,
                "success_count": success_count,
                "total_count": len(results),
                "image_urls": image_urls,  # 顶层, 方便调用方直接拿
                "message": f"渲染完成，成功 {success_count}/{len(results)} 张",
            }
