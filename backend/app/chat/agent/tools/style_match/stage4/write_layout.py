"""Stage 4 · Step 2: write_layout (平台写布局 API).

调用 platform_client.write_layout_result(structural_info=...).
返回 layout_id, 用于下一步 submit_build_scene.

★ 失败模式:
  - 平台返非 dict → {"error": ...}
  - 平台返 code != 0/200 → {"error": ...}
  - 平台返 200 但 data.layout_id 为空 → {"error": ..., "raw": ...}
  - 平台调用本身抛异常 → {"error": ...}
"""
from __future__ import annotations

import json
from typing import Any, Awaitable, Callable


async def write_layout_result(
    modified_si: dict[str, Any],
    write_layout_fn: Callable[..., Awaitable[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Step 2: 把改完的 structural_info 写到平台, 拿 layout_id.

    Returns:
        成功: {"layout_id": "...", "raw": <原响应>}
        失败: {"error": "..."[, "raw": <原响应>]}
    """
    if write_layout_fn is None:
        from app.floor_plan.platform_client import platform_client
        write_layout_fn = platform_client.write_layout_result

    modified_str = json.dumps(modified_si, ensure_ascii=False)
    try:
        write_result = await write_layout_fn(structural_info=modified_str)
    except Exception as e:
        return {"error": f"write_layout 失败: {e}"}

    if not isinstance(write_result, dict):
        return {"error": f"write_layout 返非 dict: {type(write_result)}"}
    if write_result.get("code") not in (0, 200):
        return {"error": f"write_layout 失败: {write_result.get('message', '未知错误')}", "raw": write_result}

    layout_id = (
        write_result.get("data", {}).get("layout_id", "")
        or write_result.get("layout_id", "")
    )
    if not layout_id:
        return {"error": "write_layout 成功但未返回 layout_id", "raw": write_result}

    return {"layout_id": layout_id, "raw": write_result}
