"""用真实 scene 测试单房间 style_match."""
from __future__ import annotations

import asyncio
import json
import sys
from dataclasses import dataclass

sys.path.insert(0, __file__.rsplit("\\", 1)[0])

from app.chat.agent.tools.style_match.tool import StyleMatchToolV2
from app.chat.agent.tools.style_match.stage1.parse_room_assets_map import (
    parse_room_assets_map,
)
from app.floor_plan.platform_client import platform_client


SCENE_ID = "2026-06-13_f6e98795-e798-4919-951c-1ba9d35fa28a"


class FakeDB:
    async def __aenter__(self): return self
    async def __aexit__(self, *args): return None
    async def commit(self): pass


@dataclass
class FakeSession:
    conversation_id: str = "conv_test"
    user_id: str = "user_test"
    status: str = "scene_done"
    scene_id: str = SCENE_ID
    scene_version: int = 1
    scene_structural_info: str = ""
    room_assets_map_json: str = ""


async def main():
    resp = await platform_client.get_structural_info(SCENE_ID, 1)
    si = resp.get("data", {})
    if isinstance(si, dict) and "structural_info" in si:
        inner = si["structural_info"]
        si = json.loads(inner) if isinstance(inner, str) else inner

    ram = parse_room_assets_map(si)
    print("room_assets_map keys:", list(ram.keys()))
    print("bedroom_0 cats:", ram.get("bedroom_0"))
    print("livingroom_0 cats:", ram.get("livingroom_0"))

    session = FakeSession(
        scene_structural_info=json.dumps(si, ensure_ascii=False),
        room_assets_map_json=json.dumps(ram, ensure_ascii=False),
    )

    # monkeypatch DB
    from app.chat.agent.tools.style_match import tool as tool_mod
    from app.chat.agent.tools import batch_render as br_mod
    from app.chat.agent.tools import floor_plan_tools as fpt_mod
    from app.floor_plan import service as fp_service

    tool_mod.AsyncSessionLocal = FakeDB
    fpt_mod.AsyncSessionLocal = FakeDB
    br_mod.AsyncSessionLocal = FakeDB

    async def fake_get_session(db, conv_id, user_id):
        return session

    async def fake_update_session(db, sess, **kw):
        for k, v in kw.items():
            setattr(sess, k, v)

    tool_mod.get_floor_plan_session = fake_get_session
    fpt_mod.get_floor_plan_session = fake_get_session
    br_mod.get_floor_plan_session = fake_get_session
    fp_service.update_floor_plan_session = fake_update_session

    async def fake_sync(db, sess, **kw):
        pass
    tool_mod.sync_session_after_scene_rebuild = fake_sync

    tool = StyleMatchToolV2()
    for room_id in ["bedroom_0", "livingroom_0"]:
        print(f"\n===== 测试房间: {room_id} =====")
        result = await tool.execute(
            style="换成奶油风",
            conversation_id=session.conversation_id,
            rooms=[room_id],
            user_id=session.user_id,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str)[:1000])


if __name__ == "__main__":
    asyncio.run(main())
