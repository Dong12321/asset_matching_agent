import json
from app.floor_plan.platform_client import platform_client
import asyncio

async def main():
    scene_id = "2026-06-14_c566f865-373f-4b4e-8aa4-c87587b2d78b"
    print(f"验证 scene_id={scene_id} 的 structural_info...")
    res = await platform_client.get_structural_info(scene_id, 1)
    code = res.get("code")
    if code not in (0, 200):
        print(f"获取失败: code={code}, msg={res.get('message')}")
        return
    raw = res.get("data", {}).get("structural_info", "")
    if not raw:
        print("structural_info 为空")
        return
    si = json.loads(raw)
    for room in si.get("rooms", []):
        if room.get("_id") == "livingroom_0":
            print(f"\nroom {room['_id']} rule_furniture:")
            for i, rf in enumerate(room.get("rule_furniture", [])):
                print(f"  [{i}] _id={rf.get('_id')}")
            break

asyncio.run(main())
