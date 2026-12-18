import asyncio
import json
from pathlib import Path

from app.chat.agent.tools.style_match.stage4.write_layout import write_layout_result
from app.chat.agent.tools.style_match.stage4.build_scene import submit_build_scene_and_poll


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
    print("STEP 1: 获取 layout_id")
    print("=" * 80)
    layouts = {}
    for name, si in variants.items():
        res = await write_layout_result(si)
        if "error" in res:
            print(f"{name}: write_layout FAILED -> {res['error']}")
            layouts[name] = None
        else:
            layouts[name] = res["layout_id"]
            print(f"{name}: layout_id = {res['layout_id']}")

    print("\n" + "=" * 80)
    print("STEP 2: build_scene 轮询")
    print("=" * 80)
    results = []
    for name, layout_id in layouts.items():
        if not layout_id:
            results.append({"variant": name, "status": "no_layout_id"})
            continue
        print(f"\n[{name}] build_scene polling for layout_id={layout_id} ...")
        build_res = await submit_build_scene_and_poll(layout_id)
        if "error" in build_res:
            r = {"variant": name, "status": "build_failed", "error": build_res["error"], "layout_id": layout_id}
        else:
            r = {
                "variant": name,
                "status": "success" if build_res.get("viewports") else "empty_viewports",
                "layout_id": layout_id,
                "scene_id": build_res.get("scene_id"),
                "scene_version": build_res.get("scene_version"),
                "viewports_count": len(build_res.get("viewports", [])),
            }
        results.append(r)
        print(json.dumps(r, ensure_ascii=False, indent=2))

    print("\n" + "=" * 80)
    print("FINAL SUMMARY")
    print("=" * 80)
    for r in results:
        print(json.dumps(r, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
