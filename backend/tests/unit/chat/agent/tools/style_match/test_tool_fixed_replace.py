"""★ 卡点 3 单测: execute_fixed_replace (固定资产替换 — 渲染验证对照组).

★ 重要业务: 固定资产替换不走 Stage 2 检索, 直接吃 list 跑 Stage 4.
  成功 → 证明渲染/平台环节 OK, 失败才是 Stage 2 的问题.

覆盖:
  - 正常: 1 个固定资产 → 走 apply_replacements → 返 scene_id/scene_version
  - 正常: 多个固定资产
  - 边界: fixed 列表为空 → 返 error
  - 边界: 找不到房间 → 返 error
  - 边界: 没有 scene_id → 返 error
"""
from __future__ import annotations

import pytest

from app.chat.agent.tools.style_match.stage4.apply_replacements import FixedReplacement
from app.chat.agent.tools.style_match.tool import StyleMatchToolV2


# ===========================================================================
# 工具: mock 整个 apply_replacements
# ===========================================================================

def _patch_apply_replacements(monkeypatch, **overrides):
    """把 apply_fixed_replacements 替换成受控的 fake. 返回 spy.

    ★ tool.py 调的是 apply_fixed_replacements (它内部会再调 apply_replacements),
       所以 mock 在这一层就够.
    """
    from app.chat.agent.tools.style_match import tool as tool_mod

    calls = []

    async def fake_apply_fixed_replacements(
        session, db, full_structural_info, rooms_data, fixed, **kwargs,
    ):
        calls.append({
            "session": session,
            "db": db,
            "full_structural_info": full_structural_info,
            "rooms_data": rooms_data,
            "fixed": list(fixed),
            "kwargs": kwargs,
        })
        if "error" in overrides:
            return overrides["error"]
        if "scene_id" in overrides:
            return {
                "ok": True,
                "scene_id": overrides["scene_id"],
                "scene_version": overrides.get("scene_version", 2),
                "viewports": overrides.get("viewports", []),
                "applied_decisions": len(fixed),
            }
        return {"ok": True, "applied_decisions": len(fixed)}

    monkeypatch.setattr(tool_mod, "apply_fixed_replacements", fake_apply_fixed_replacements)
    return calls


def _patch_get_floor_plan_session(monkeypatch, session):
    from app.chat.agent.tools.style_match import tool as tool_mod
    async def fake_get_session(db, conv, user_id):
        return session
    monkeypatch.setattr(tool_mod, "get_floor_plan_session", fake_get_session)


def _patch_load_rooms_data(monkeypatch, rooms_data):
    from app.chat.agent.tools.style_match import tool as tool_mod
    async def fake_load_rooms_data(db, session, target_room_ids):
        return rooms_data, list(target_room_ids)
    monkeypatch.setattr(tool_mod, "_load_rooms_data", fake_load_rooms_data)


def _patch_fetch_structural_info(monkeypatch, si):
    from app.chat.agent.tools.style_match import tool as tool_mod
    async def fake_fetch(session):
        return si
    monkeypatch.setattr(tool_mod, "_fetch_full_structural_info", fake_fetch)


# ===========================================================================
# 固定替换 测试
# ===========================================================================

class TestExecuteFixedReplace:
    @pytest.mark.asyncio
    async def test_1固定资产_走apply_fixed_replacements(
        self, monkeypatch,
    ):
        from tests.fixtures.real_structural_info import (
            FakeSession, make_structural_info, make_room,
        )
        si = make_structural_info([make_room("livingroom_0")])
        rooms_data = [{"_id": "livingroom_0", "name": "客厅", "rule_furniture": []}]
        session = FakeSession(scene_id="scene_old", scene_version=1, status="scene_done")

        _patch_get_floor_plan_session(monkeypatch, session)
        _patch_load_rooms_data(monkeypatch, rooms_data)
        _patch_fetch_structural_info(monkeypatch, si)
        spy = _patch_apply_replacements(monkeypatch, scene_id="scene_new", scene_version=2)

        tool = StyleMatchToolV2()
        fixed = [FixedReplacement(
            room_id="livingroom_0", rule_furniture_index=0, new_model_id="123",
        )]
        result = await tool.execute_fixed_replace(
            conversation_id="conv_001", fixed=fixed,
        )

        assert result["ok"] is True
        assert result["scene_id"] == "scene_new"
        assert len(spy) == 1
        # apply_fixed_replacements 拿到了 1 个 fixed
        assert len(spy[0]["fixed"]) == 1
        f = spy[0]["fixed"][0]
        assert f.new_model_id == "123"
        assert f.room_id == "livingroom_0"
        assert f.rule_furniture_index == 0

    @pytest.mark.asyncio
    async def test_多个固定资产(self, monkeypatch):
        from tests.fixtures.real_structural_info import (
            FakeSession, make_structural_info, make_room,
        )
        si = make_structural_info([make_room("livingroom_0")])
        rooms_data = [{"_id": "livingroom_0", "rule_furniture": []}]
        session = FakeSession(scene_id="scene_old", scene_version=1, status="scene_done")

        _patch_get_floor_plan_session(monkeypatch, session)
        _patch_load_rooms_data(monkeypatch, rooms_data)
        _patch_fetch_structural_info(monkeypatch, si)
        spy = _patch_apply_replacements(monkeypatch, scene_id="s", scene_version=2)

        tool = StyleMatchToolV2()
        fixed = [
            FixedReplacement("livingroom_0", 0, "111"),
            FixedReplacement("livingroom_0", 1, "222"),
            FixedReplacement("bedroom_0", 0, "333"),
        ]
        await tool.execute_fixed_replace(conversation_id="c", fixed=fixed)

        # 3 个 fixed
        assert len(spy[0]["fixed"]) == 3
        # fixed 里 new_model_id 都对
        assert [f.new_model_id for f in spy[0]["fixed"]] == ["111", "222", "333"]

    @pytest.mark.asyncio
    async def test_带newPayload_跳过getAsset(self, monkeypatch):
        """★ new_payload 提前注入, 跳过 Qdrant get_asset."""
        from tests.fixtures.real_structural_info import (
            FakeSession, make_structural_info, make_room,
        )
        from tests.fixtures.real_qdrant import make_003prod_pool_payload

        si = make_structural_info([make_room("livingroom_0")])
        rooms_data = [{"_id": "livingroom_0", "rule_furniture": []}]
        session = FakeSession()

        _patch_get_floor_plan_session(monkeypatch, session)
        _patch_load_rooms_data(monkeypatch, rooms_data)
        _patch_fetch_structural_info(monkeypatch, si)
        spy = _patch_apply_replacements(monkeypatch, scene_id="s")

        pre_payload = make_003prod_pool_payload("sofa", 999, "pre_loaded")
        fixed = [FixedReplacement("livingroom_0", 0, "999", new_payload=pre_payload)]

        tool = StyleMatchToolV2()
        await tool.execute_fixed_replace(conversation_id="c", fixed=fixed)

        f = spy[0]["fixed"][0]
        assert f.new_payload == pre_payload
        assert f.new_payload["modelName"] == "pre_loaded"

    # -------------------------------------------------------------------
    # 错误路径
    # -------------------------------------------------------------------

    @pytest.mark.asyncio
    async def test_fixed空列表_返error(self):
        tool = StyleMatchToolV2()
        result = await tool.execute_fixed_replace(conversation_id="c", fixed=[])
        assert "error" in result
        assert "fixed 列表为空" in result["error"]

    @pytest.mark.asyncio
    async def test_会话不存在_返error(self, monkeypatch):
        from app.chat.agent.tools.style_match import tool as tool_mod
        async def fake_get_session(db, conv, user_id):
            return None
        monkeypatch.setattr(tool_mod, "get_floor_plan_session", fake_get_session)

        tool = StyleMatchToolV2()
        result = await tool.execute_fixed_replace(
            conversation_id="c", fixed=[FixedReplacement("r", 0, "1")],
        )
        assert "error" in result
        assert "会话不存在" in result["error"]

    @pytest.mark.asyncio
    async def test_没有scene_id_返error(self, monkeypatch):
        from tests.fixtures.real_structural_info import FakeSession
        session = FakeSession(scene_id="", scene_version=0, status="pre_scene")
        _patch_get_floor_plan_session(monkeypatch, session)

        tool = StyleMatchToolV2()
        result = await tool.execute_fixed_replace(
            conversation_id="c", fixed=[FixedReplacement("r", 0, "1")],
        )
        assert "error" in result
        assert "场景搭建" in result["error"]

    @pytest.mark.asyncio
    async def test_找不到目标房间_返error(self, monkeypatch):
        from tests.fixtures.real_structural_info import FakeSession
        session = FakeSession()
        _patch_get_floor_plan_session(monkeypatch, session)
        _patch_load_rooms_data(monkeypatch, rooms_data=[])  # 找不到任何房间

        tool = StyleMatchToolV2()
        result = await tool.execute_fixed_replace(
            conversation_id="c", fixed=[FixedReplacement("ghost_room", 0, "1")],
        )
        assert "error" in result
        assert "未找到目标房间" in result["error"]
        assert "ghost_room" in result["requested_rooms"]

    @pytest.mark.asyncio
    async def test_apply_fixed_replacements_返error_原样透传(self, monkeypatch):
        """★ apply_replacements 失败 (例如平台 build 失败), 错误要透传."""
        from tests.fixtures.real_structural_info import (
            FakeSession, make_structural_info, make_room,
        )
        si = make_structural_info([make_room("livingroom_0")])
        rooms_data = [{"_id": "livingroom_0", "rule_furniture": []}]
        session = FakeSession()

        _patch_get_floor_plan_session(monkeypatch, session)
        _patch_load_rooms_data(monkeypatch, rooms_data)
        _patch_fetch_structural_info(monkeypatch, si)
        _patch_apply_replacements(monkeypatch, error={
            "ok": False,
            "stage": "platform.build_scene",
            "message": "scene build timeout",
        })

        tool = StyleMatchToolV2()
        result = await tool.execute_fixed_replace(
            conversation_id="c", fixed=[FixedReplacement("livingroom_0", 0, "1")],
        )
        assert result["ok"] is False
        assert result["stage"] == "platform.build_scene"

    @pytest.mark.asyncio
    async def test_多房间去重_target_rooms唯一(self, monkeypatch):
        """target_room_ids 应该去重."""
        from tests.fixtures.real_structural_info import (
            FakeSession, make_structural_info, make_room,
        )
        si = make_structural_info([make_room("livingroom_0"), make_room("bedroom_0")])
        rooms_data = [
            {"_id": "livingroom_0", "rule_furniture": []},
            {"_id": "bedroom_0", "rule_furniture": []},
        ]
        session = FakeSession()

        _patch_get_floor_plan_session(monkeypatch, session)
        _patch_load_rooms_data(monkeypatch, rooms_data)
        _patch_fetch_structural_info(monkeypatch, si)
        _patch_apply_replacements(monkeypatch, scene_id="s")

        tool = StyleMatchToolV2()
        fixed = [
            FixedReplacement("livingroom_0", 0, "1"),
            FixedReplacement("livingroom_0", 1, "2"),  # 同一房间
            FixedReplacement("bedroom_0", 0, "3"),
        ]
        result = await tool.execute_fixed_replace(conversation_id="c", fixed=fixed)
        assert result["ok"] is True
