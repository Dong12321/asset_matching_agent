import asyncio
import json
from pathlib import Path
from typing import Any

from app.chat.agent.tools.style_match.stage4.write_layout import write_layout_result
from app.chat.agent.tools.style_match.stage4.build_scene import submit_build_scene_and_poll


def replace_id_prefix(si: dict[str, Any], old_prefix: str, new_prefix: str) -> dict[str, Any]:
    import copy
    out = copy.deepcopy(si)
    for room in out.get("rooms", []):
        for rf in room.get("rule_furniture", []):
            old = rf.get("_id", "")
            if old.startswith(old_prefix):
                rf["_id"] = new_prefix + old[len(old_prefix):]
    return out


def replace_suffix(si: dict[str, Any], old: str, new: str) -> dict[str, Any]:
    import copy
    out = copy.deepcopy(si)
    for room in out.get("rooms", []):
        for rf in room.get("rule_furniture", []):
            _id = rf.get("_id", "")
            if _id.endswith(old):
                rf["_id"] = _id[:-len(old)] + new
    return out


async def main():
    base = Path(r"C:\Users\25621\Downloads\debug_si_backup")
    before = json.loads((base / "af72f64a-c7d2-42aa-9a63-21582e3794f1_20260614_120312_584976_before_patch.json").read_text(encoding="utf-8"))
    after = json.loads((base / "af72f64a-c7d2-42aa-9a63-21582e3794f1_20260614_120312_584976_after_patch.json").read_text(encoding="utf-8"))

    variants = {
        "1_original": before,
        "2_current_after_patch": after,
        "3_prefix_Z_colon": replace_id_prefix(after, "/Z/", "Z:/"),
        "4_prefix_Z_003Prod_Model_test": replace_id_prefix(after, "/Z/003Prod_Model_test_vrscene/", "Z:/003Prod_Model_test/"),
        "5_prefix_Z_003Prod_Model_test_and_max_suffix": replace_suffix(
            replace_id_prefix(after, "/Z/003Prod_Model_test_vrscene/", "Z:/003Prod_Model_test/"),
            ".vrscene",
            ".max"
        ),
    }

    print("=" * 80)
    print("STEP 1: 为每个变体获取 layout_id")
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
    print("STEP 2: 基于每个 layout_id 轮询 build_scene")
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
