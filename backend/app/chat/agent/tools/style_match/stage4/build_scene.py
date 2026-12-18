"""Stage 4 · Step 3: build_scene (submit + poll).

submit_build_scene(layout_id) → task_id
poll_task("build_scene", task_id) → 轮询直到 done
从 task_result.data 拿 new_scene_id / new_scene_version / viewports.

★ 失败模式:
  - submit 抛异常 → {"error": "submit_build_scene 失败: ..."}
  - poll 超时 / task_result.data 缺 scene_id → {"error": "...", "raw": poll_result}
  - 平台返 200 但 task_result 失败 → {"error": "...", "raw": poll_result}
"""
from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable


async def submit_build_scene_and_poll(
    layout_id: str,
    submit_build_fn: Callable[..., Awaitable[Any]] | None = None,
    poll_fn: Callable[..., Awaitable[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Step 3: 提交 build_scene 任务, 轮询拿到 new_scene_id.

    Returns:
        成功: {
            "scene_id": "...",
            "scene_version": int,
            "viewports": [...]    # 来自 task_result.data, 可能为空
        }
        失败: {"error": "..."[, "raw": <poll_result>]}
    """
    if submit_build_fn is None:
        from app.floor_plan.platform_client import platform_client
        submit_build_fn = platform_client.submit_build_scene
    if poll_fn is None:
        from app.floor_plan.platform_client import poll_task
        async def _default_poll(client, task_type, task_id, max_retries=60, interval=5):
            return await poll_task(client, task_type, task_id, max_retries, interval)
        poll_fn = _default_poll

    # ★ write_layout_result 写入 S3 后, 平台 worker 需要短暂时间完成最终一致性同步.
    #   同云/同区域请求延迟极低, 立即 submit build_scene 会导致 worker HeadObject 404.
    await asyncio.sleep(1)

    # submit
    try:
        from app.floor_plan.platform_client import platform_client
        build_task_id = await submit_build_fn(layout_id=layout_id)
    except Exception as e:
        return {"error": f"submit_build_scene 失败: {e}"}

    # poll
    poll_result = await poll_fn(platform_client, "build_scene", build_task_id)
    task_result = poll_result.get("task_result", {}) if isinstance(poll_result, dict) else {}
    data = task_result.get("data", {}) if isinstance(task_result, dict) else {}

    new_scene_id = data.get("scene_id", "")
    new_scene_version = data.get("scene_version", 1)
    # ★ 与初始会话 router.py:296 保持完全一致的视角获取逻辑
    #   单一来源: data.viewports. 不扩展, 不补救, 不 fallback.
    build_scene_viewports = data.get("viewports", []) if isinstance(data, dict) else []

    if not new_scene_id:
        return {"error": "场景搭建完成但未返回 scene_id", "raw": poll_result}

    # ★ 一致性守卫: viewports 拿不到 → 拒绝更新, 避免 scene_id / viewports 失同步
    # 平台 build_scene 偶尔"假完成" (poll 首次即 task_status=3, 但实际 scene 数据损坏),
    # 此时 data.viewports 为空. 任何一项缺都整体失败, scene_id 不写回 DB.
    if not build_scene_viewports:
        return {
            "error": (
                f"build_scene poll 完成 (scene_id={new_scene_id}) 但 data.viewports 为空, "
                "拒绝更新以避免 scene_id/viewports 失同步 (平台 scene 数据可能损坏)"
            ),
            "raw": poll_result,
            "partial": {"scene_id": new_scene_id, "scene_version": new_scene_version},
        }

    return {
        "scene_id": new_scene_id,
        "scene_version": new_scene_version,
        "viewports": build_scene_viewports,
        "raw": poll_result,
    }
