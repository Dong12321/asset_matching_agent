"""验证: 从原始 scene 的 structural_info 重新 write_layout → build_scene → 查新 scene.

这个脚本用于验证用户的假设:
  如果 layout_id 有两个来源(户型图解析 vs structural_info 写入),
  且它们存储位置相同, 那么从 structural_info 写入后 build_scene,
  新 scene 应该能正常获取 structural_info.
  如果仍然 500, 说明平台不支持从 structural_info 反向生成 layout_id 后 build.
"""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime

from app.floor_plan.platform_client import PlatformClient, platform_client
from app.floor_plan.platform_client import poll_task

ORIGINAL_SCENE_ID = "2026-06-14_5d61a3f8-8f97-4c82-92cd-259acc7d6431"
ORIGINAL_SCENE_VERSION = 1
OUTPUT_FILE = "rebuild_from_structural_info_result.json"


async def get_structural_info(scene_id: str, version: int) -> str:
    resp = await platform_client.get_structural_info(scene_id, version)
    code = resp.get("code")
    if code not in (0, 200):
        raise RuntimeError(f"获取 structural_info 失败: {resp}")
    data = resp.get("data", {})
    raw = data.get("structural_info", "")
    if not raw:
        raise RuntimeError("structural_info 为空")
    return raw


async def write_layout_and_get_id(structural_info: str) -> str:
    resp = await platform_client.write_layout_result(
        structural_info=structural_info,
        floor_plan_img_url="",
        area=120,
        source="rebuild_test",
    )
    print(f"write_layout_result 响应: {json.dumps(resp, ensure_ascii=False)[:500]}")
    code = resp.get("code")
    if code not in (0, 200):
        raise RuntimeError(f"write_layout_result 失败: {resp}")
    # 该接口直接返回 layout_id, 不需要 poll
    layout_id = resp.get("layout_id", "")
    if not layout_id:
        raise RuntimeError(f"write_layout_result 没有返回 layout_id: {resp}")
    return layout_id


async def build_scene_and_get_scene_id(layout_id: str) -> dict:
    task_id = await platform_client.submit_build_scene(layout_id)
    print(f"build_scene submit task_id={task_id}")
    poll_res = await poll_task(platform_client, "build_scene", task_id)
    print(f"build_scene poll 完成, task_status={poll_res.get('task_status')}")
    task_result = poll_res.get("task_result", {}) or {}
    data = task_result.get("data", {}) or {}
    return {
        "scene_id": data.get("scene_id", ""),
        "scene_version": data.get("scene_version", 1),
        "viewports": data.get("viewports", []),
        "raw_poll_result": poll_res,
    }


async def check_new_scene(scene_id: str, version: int) -> dict:
    try:
        resp = await platform_client.get_structural_info(scene_id, version)
        code = resp.get("code")
        data = resp.get("data", {})
        raw = data.get("structural_info", "")
        vps = data.get("viewports")
        return {
            "ok": code in (0, 200) and len(raw) > 0,
            "code": code,
            "structural_info_length": len(raw) if isinstance(raw, str) else 0,
            "viewports_count": len(vps) if isinstance(vps, list) else 0,
            "error": None,
        }
    except Exception as e:
        return {"ok": False, "code": None, "error": str(e)}


async def main():
    result = {
        "started_at": datetime.now().isoformat(),
        "original_scene_id": ORIGINAL_SCENE_ID,
        "steps": [],
    }
    try:
        # Step 1: 拿原始 structural_info
        print("Step 1: 获取原始 scene structural_info...")
        si = await get_structural_info(ORIGINAL_SCENE_ID, ORIGINAL_SCENE_VERSION)
        result["original_structural_info_length"] = len(si)
        print(f"原始 structural_info 长度: {len(si)}")

        # Step 2: write_layout 获取 layout_id
        print("\nStep 2: write_layout_result...")
        layout_id = await write_layout_and_get_id(si)
        result["layout_id_from_write"] = layout_id
        print(f"拿到 layout_id: {layout_id}")

        # Step 3: build_scene
        print("\nStep 3: build_scene...")
        build_res = await build_scene_and_get_scene_id(layout_id)
        result["build_scene_result"] = build_res
        print(f"新 scene_id={build_res['scene_id']}, viewports={len(build_res['viewports'])}")

        # Step 4: 查新 scene
        print("\nStep 4: 查询新 scene structural_info...")
        check_res = await check_new_scene(build_res["scene_id"], build_res["scene_version"])
        result["new_scene_check"] = check_res
        print(json.dumps(check_res, ensure_ascii=False, indent=2))

    except Exception as e:
        result["error"] = str(e)
        print(f"\n失败: {e}")
    finally:
        result["finished_at"] = datetime.now().isoformat()
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2)
        print(f"\n结果已保存到: {OUTPUT_FILE}")


if __name__ == "__main__":
    asyncio.run(main())
