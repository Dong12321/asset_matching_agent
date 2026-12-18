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


async def run_variant(name: str, si: dict[str, Any]) -> dict[str, Any]:
    print(f"\n[{name}] write_layout...")
    write_res = await write_layout_result(si)
    if "error" in write_res:
        return {"variant": name, "status": "write_layout_failed", "error": write_res["error"]}
    layout_id = write_res["layout_id"]
    print(f"[{name}] layout_id={layout_id}, build_scene polling...")
    build_res = await submit_build_scene_and_poll(layout_id)
    if "error" in build_res:
        return {"variant": name, "status": "build_failed", "error": build_res["error"], "layout_id": layout_id}
    return {
        "variant": name,
        "status": "success" if build_res.get("viewports") else "empty_viewports",
        "scene_id": build_res.get("scene_id"),
        "scene_version": build_res.get("scene_version"),
        "viewports_count": len(build_res.get("viewports", [])),
        "layout_id": layout_id,
    }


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

    out_dir = Path(r"C:\Users\25621\Downloads\debug_build_variants")
    out_dir.mkdir(exist_ok=True)
    for name, si in variants.items():
        (out_dir / f"{name}.json").write_text(json.dumps(si, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"变体已保存到 {out_dir}")

    results = await asyncio.gather(*[run_variant(name, si) for name, si in variants.items()])

    print("\n" + "=" * 80)
    print("RESULTS SUMMARY")
    print("=" * 80)
    for r in results:
        print(json.dumps(r, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
