"""Stage 4 · Step 4: refresh_viewports (3 源 fallback).

优先级:
  1) build_scene.task_result.data.viewports (Step 3 顺带返回)
  2) GET /scenes/{id}/viewports (重拉一次 platform)
  3) 从 structural_info["viewports"] 字段解 (如 2 失败但有 structural_info)
  4) 空数组 (前端兜底)

返回: (refreshed_viewports: list[dict] | None, refreshed_structural: str | None)
两者任一非空 = 成功; 都为空 = 走前端兜底.

★ 失败模式 (非阻塞, 仅 safe_print):
  - get_struct 抛异常 → 走下一源
  - get_struct 返非 0/200 → 走下一源
  - structural_info JSON 解析失败 → 忽略, 走前端兜底
"""
from __future__ import annotations

import json
import logging
from typing import Any, Awaitable, Callable

logger = logging.getLogger(__name__)


async def refresh_viewports_with_fallback(
    scene_id: str,
    scene_version: int,
    build_scene_viewports: list[dict] | None = None,
    get_struct_fn: Callable[..., Awaitable[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Step 4: 3 源 fallback 拿 viewports + structural_info.

    Returns:
        {
            "viewports": list[dict] | None,    # None = 走前端兜底
            "structural_info": str | None,    # None = 不写回 DB
        }
    """
    if get_struct_fn is None:
        from app.floor_plan.platform_client import platform_client
        get_struct_fn = platform_client.get_structural_info

    refreshed_structural: str | None = None
    refreshed_viewports: list[dict] | None = None

    # 源 1: build_scene.task_result.data.viewports
    if isinstance(build_scene_viewports, list) and build_scene_viewports:
        refreshed_viewports = build_scene_viewports

    # 源 2/3: 拉一次 structural_info
    if not refreshed_viewports:
        try:
            refresh = await get_struct_fn(scene_id, scene_version)
            if isinstance(refresh, dict) and refresh.get("code") in (0, 200):
                data_block = refresh.get("data", {}) or {}
                raw = data_block.get("structural_info", "")
                if raw:
                    refreshed_structural = raw
                vps = data_block.get("viewports", [])
                if isinstance(vps, list) and vps:
                    refreshed_viewports = vps
                elif raw:
                    # 源 3: structural_info JSON 里嵌 viewports
                    try:
                        si = json.loads(raw) if isinstance(raw, str) else raw
                        if isinstance(si, dict):
                            si_vps = si.get("viewports", [])
                            if isinstance(si_vps, list) and si_vps:
                                refreshed_viewports = si_vps
                    except Exception:
                        pass
        except Exception as e:
            logger.warning(f"[STYLE_MATCH] structural_info refresh failed: {e}")

    return {
        "viewports": refreshed_viewports,
        "structural_info": refreshed_structural,
    }
