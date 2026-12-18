import json
import asyncio
from app.floor_plan.platform_client import platform_client

async def main():
    scene_id = "2026-06-14_d8d9eff1-8abd-4704-b6c6-1bffb16cb8b9"
    res = await platform_client.get_structural_info(scene_id, 1)
    print("code:", res.get("code"))
    data = res.get("data", {})
    viewports = data.get("viewports", [])
    print("viewports count:", len(viewports))
    for vp in viewports:
        print(json.dumps(vp, ensure_ascii=False, indent=2))

asyncio.run(main())
