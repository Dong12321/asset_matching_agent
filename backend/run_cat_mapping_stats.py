"""统计真实户型图的 cat 映射成功率."""
from __future__ import annotations

import asyncio
import json
from collections import Counter

from app.chat.agent.tools.style_match.stage1.parse_room_assets_map import (
    parse_room_assets_map,
)
from app.chat.agent.tools.style_match.stage1.resolve_rooms_and_cats import (
    strict_struct_to_db_cat,
)
from app.floor_plan.platform_client import platform_client


SCENE_ID = "2026-06-13_f6e98795-e798-4919-951c-1ba9d35fa28a"
SCENE_VERSION = 1


async def main():
    resp = await platform_client.get_structural_info(SCENE_ID, SCENE_VERSION)
    if resp.get("code") not in (0, 200):
        raise RuntimeError(f"获取 structural_info 失败: {resp}")

    data = resp.get("data", {})
    structural_info = data
    if isinstance(data, dict) and "structural_info" in data:
        inner = data["structural_info"]
        structural_info = json.loads(inner) if isinstance(inner, str) else inner

    rooms = structural_info.get("rooms", [])

    room_stats = []
    total_assets = 0
    total_mapped = 0
    global_unknown = Counter()

    for room in rooms:
        rid = room.get("_id", "")
        rft = room.get("rule_furniture", [])
        assets = []
        mapped = 0
        unknown = []
        for idx, rf in enumerate(rft):
            if not isinstance(rf, dict):
                continue
            cat = rf.get("category", "")
            raw_id = rf.get("_id", "")
            model_name = rf.get("modelName", "")
            db_cat = strict_struct_to_db_cat(cat)
            total_assets += 1
            assets.append({
                "index": idx,
                "category": cat,
                "modelName": model_name,
                "mapped_to": db_cat,
            })
            if db_cat:
                mapped += 1
                total_mapped += 1
            else:
                unknown.append(cat)
                global_unknown[cat] += 1

        room_stats.append({
            "room_id": rid,
            "room_type": room.get("room_type", ""),
            "asset_count": len(assets),
            "mapped_count": mapped,
            "mapping_rate": round(mapped / len(assets), 2) if assets else 0,
            "unknown_cats": list(set(unknown)),
            "assets": assets,
        })

    # parse_room_assets_map 层面的统计
    ram = parse_room_assets_map(structural_info)

    print("===== 房间级映射统计 =====")
    for r in room_stats:
        print(
            f"{r['room_id']} ({r['room_type']}): "
            f"{r['mapped_count']}/{r['asset_count']} 成功, "
            f"比例 {r['mapping_rate']:.0%}, "
            f"未映射 cat: {r['unknown_cats'][:5]}"
        )

    print("\n===== 全局统计 =====")
    print(f"总房间数: {len(rooms)}")
    print(f"总资产数: {total_assets}")
    print(f"成功映射: {total_mapped}")
    print(f"全局映射率: {total_mapped / total_assets:.1%}" if total_assets else "N/A")
    print(f"parse_room_assets_map 后非空房间数: {len([v for v in ram.values() if v])}")

    print("\n===== 未映射 cat TOP20 =====")
    for cat, cnt in global_unknown.most_common(20):
        print(f"  {cat}: {cnt}")


if __name__ == "__main__":
    asyncio.run(main())
