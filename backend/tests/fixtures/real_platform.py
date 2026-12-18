"""real_platform fixture: 平台 API 响应工厂.

风格:
  - 全部 dict, 不依赖任何平台类
  - 成功路径 + 失败路径都有
  - 字段名跟 style_match.apply_replacements 期望的完全一致
"""
from __future__ import annotations

import json
from typing import Any


def make_write_layout_ok(
    layout_id: str = "layout_test_001",
) -> dict[str, Any]:
    """write_layout_result 成功响应."""
    return {
        "code": 0,
        "message": "ok",
        "data": {"layout_id": layout_id},
    }


def make_write_layout_fail(message: str = "write failed") -> dict[str, Any]:
    """write_layout_result 失败响应."""
    return {
        "code": 500,
        "message": message,
    }


def make_write_layout_no_layout_id() -> dict[str, Any]:
    """write_layout_result 200 但没返 layout_id (边缘 case)."""
    return {
        "code": 0,
        "message": "ok",
        "data": {},
    }


def make_build_task_done(
    scene_id: str = "scene_test_001",
    scene_version: int = 2,
    viewports: list[dict] | None = None,
) -> dict[str, Any]:
    """build_scene 任务完成响应."""
    if viewports is None:
        viewports = [
            {"name": "front", "matrix": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 5, 1]},
            {"name": "top", "matrix": [1, 0, 0, 0, 0, 0, -1, 0, 0, 1, 0, 0, 0, 0, 5, 1]},
        ]
    return {
        "status": "success",
        "task_result": {
            "data": {
                "scene_id": scene_id,
                "scene_version": scene_version,
                "viewports": viewports,
            }
        },
    }


def make_build_task_failed(message: str = "build failed") -> dict[str, Any]:
    """build_scene 任务失败响应."""
    return {
        "status": "failed",
        "task_result": {
            "data": {},
            "error": message,
        },
    }


def make_build_task_no_scene_id() -> dict[str, Any]:
    """build_scene 任务完成但没返 scene_id (边缘 case)."""
    return {
        "status": "success",
        "task_result": {"data": {}},
    }


def make_get_structural_info(
    scene_id: str = "scene_test_001",
    structural_info: dict[str, Any] | None = None,
    viewports: list[dict] | None = None,
) -> dict[str, Any]:
    """get_structural_info 响应."""
    if structural_info is None:
        structural_info = {"rooms": [], "scale": 1.0, "all_room": True, "total_area": 80.0, "valid": True}
    return {
        "code": 0,
        "message": "ok",
        "data": {
            "structural_info": json.dumps(structural_info, ensure_ascii=False),
            "viewports": viewports or [],
        },
    }


def make_get_structural_info_fail() -> dict[str, Any]:
    return {"code": 500, "message": "fetch failed"}


def make_platform_client_double(
    *,
    write_layout_response: dict | None = None,
    write_layout_raises: Exception | None = None,
    build_task_response: dict | None = None,
    refresh_structural: dict | None = None,
) -> dict[str, Any]:
    """返回一组 callable, 用来替换 platform_client 的方法.

    用法:
        doubles = make_platform_client_double(write_layout_response=make_write_layout_ok())
        result = await apply_replacements(..., write_layout_fn=doubles["write_layout"], ...)
    """
    async def write_layout_fn(**kwargs):
        if write_layout_raises:
            raise write_layout_raises
        return write_layout_response or make_write_layout_ok()

    async def submit_build_fn(**kwargs):
        return "build_task_test_001"

    async def poll_fn(client, task_type, task_id, **kwargs):
        return build_task_response or make_build_task_done()

    async def get_struct_fn(scene_id, scene_version):
        return refresh_structural

    return {
        "write_layout": write_layout_fn,
        "submit_build": submit_build_fn,
        "poll": poll_fn,
        "get_struct": get_struct_fn,
    }
