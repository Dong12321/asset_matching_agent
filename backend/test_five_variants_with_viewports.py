import asyncio
import json
from pathlib import Path

from app.chat.agent.tools.style_match.stage4.write_layout import write_layout_result
from app.chat.agent.tools.style_match.stage4.build_scene import submit_build_scene_and_poll
from app.floor_plan.platform_client import platform_client, poll_task


async def render_viewport(scene_id: str, scene_version: int, vp: dict) -> dict:
    room_id = vp.get("room_id", "")
    vp_name = vp.get("name", room_id)
    try:
        task_id = await platform_client.submit_viewport_render(scene_id, scene_version, vp)
        poll_result = await poll_task(platform_client, "render", task_id, max_retries=60, interval=3)
        task_result = poll_result.get("task_result", {})
        data = task_result.get("data", {}) if isinstance(task_result, dict) else {}
        image_url = data.get("result_img_url", "") if isinstance(data, dict) else ""
        return {
            "room_id": room_id,
            "viewport_name": vp_name,
            "image_url": image_url,
            "success": bool(image_url),
        }
    except Exception as e:
        return {"room_id": room_id, "viewport_name": vp_name, "image_url": "", "success": False, "error": str(e)}


async def main():
    base = Path(r"C:\Users\25621\Downloads\debug_si_backup")
    files = {
        "1_after_patch": "af72f64a-c7d2-42aa-9a63-21582e3794f1_20260614_120312_584976_after_patch.json",
        "2_Z_colon_prefix": "variant_Z_colon_prefix.json",
        "3_Z_003Prod_Model_test_prefix": "variant_Z_003Prod_Model_test_prefix.json",
        "4_data1_NAS_prefix": "variant_data1_NAS_prefix.json",
        "5_Z_003Prod_Model_test_and_max_suffix": "variant_Z_003Prod_Model_test_and_max_suffix.json",
    }

    variants = {name: json.loads((base / fname).read_text(encoding="utf-8")) for name, fname in files.items()}

    print("=" * 80)
    print("STEP 1: write_layout")
    print("=" * 80)
    layouts = {}
    for name, si in variants.items():
        res = await write_layout_result(si)
        if "error" in res:
            print(f"{name}: FAILED -> {res['error']}")
            layouts[name] = None
        else:
            layouts[name] = res["layout_id"]
            print(f"{name}: layout_id = {res['layout_id']}")

    print("\n" + "=" * 80)
    print("STEP 2: build_scene + save viewports")
    print("=" * 80)
    scenes = {}
    for name, layout_id in layouts.items():
        if not layout_id:
            continue
        build_res = await submit_build_scene_and_poll(layout_id)
        if "error" in build_res:
            print(f"[{name}] build_scene FAILED: {build_res['error']}")
            scenes[name] = None
            continue
        scenes[name] = {
            "scene_id": build_res["scene_id"],
            "scene_version": build_res["scene_version"],
            "viewports": build_res["viewports"],
        }
        print(f"[{name}] scene_id={build_res['scene_id']}, viewports_count={len(build_res['viewports'])}")

    # save scenes info
    out_file = base / "variant_scenes_and_viewports.json"
    out_file.write_text(json.dumps(scenes, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n场景和视角信息已保存到 {out_file}")

    print("\n" + "=" * 80)
    print("STEP 3: 渲染每个场景的客厅 (livingroom_0)")
    print("=" * 80)
    render_results = {}
    for name, scene_info in scenes.items():
        if not scene_info:
            continue
        scene_id = scene_info["scene_id"]
        scene_version = scene_info["scene_version"]
        viewports = scene_info["viewports"]
        living_vp = next((vp for vp in viewports if vp.get("room_id") == "livingroom_0"), None)
        if not living_vp:
            print(f"[{name}] 未找到 livingroom_0 视角")
            continue
        print(f"\n[{name}] 渲染 scene_id={scene_id} 的客厅...")
        render_res = await render_viewport(scene_id, scene_version, living_vp)
        render_results[name] = render_res
        print(json.dumps(render_res, ensure_ascii=False, indent=2))

    print("\n" + "=" * 80)
    print("FINAL RENDER SUMMARY")
    print("=" * 80)
    for name, rr in render_results.items():
        print(f"{name}: {rr.get('image_url') if rr.get('success') else rr.get('error')}")


if __name__ == "__main__":
    asyncio.run(main())
