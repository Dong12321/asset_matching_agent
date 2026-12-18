"""检查原始场景与新场景的可用性,结果写入 JSON 文件保留."""
import asyncio
import json
from datetime import datetime
from app.floor_plan.platform_client import platform_client

SCENES = [
    ("original", "2026-06-14_5d61a3f8-8f97-4c82-92cd-259acc7d6431", 1),
    ("rebuilt", "2026-06-14_240b8124-98f9-4a98-9c70-ebd1c8bab86d", 1),
]


async def check(label: str, scene_id: str, version: int) -> dict:
    result = {
        "label": label,
        "scene_id": scene_id,
        "scene_version": version,
        "checked_at": datetime.now().isoformat(),
        "ok": False,
        "code": None,
        "structural_info_length": 0,
        "viewports_count": 0,
        "error": None,
    }
    try:
        resp = await platform_client.get_structural_info(scene_id, version)
        result["code"] = resp.get("code")
        data = resp.get("data", {})
        raw_si = data.get("structural_info", "")
        vps = data.get("viewports")
        result["structural_info_length"] = len(raw_si) if isinstance(raw_si, str) else 0
        result["viewports_count"] = len(vps) if isinstance(vps, list) else 0
        result["ok"] = resp.get("code") in (0, 200) and result["structural_info_length"] > 0
        result["raw_response_preview"] = json.dumps(resp, ensure_ascii=False)[:500]
    except Exception as e:
        result["error"] = str(e)
    return result


async def main():
    results = [await check(label, sid, ver) for label, sid, ver in SCENES]
    output = {
        "checked_at": datetime.now().isoformat(),
        "results": results,
    }
    output_path = "scene_availability_check.json"
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(json.dumps(output, ensure_ascii=False, indent=2))
    print(f"\n结果已保存到: {output_path}")


if __name__ == "__main__":
    asyncio.run(main())
