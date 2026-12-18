"""★ Stage 4 单测: apply_replacements + apply_fixed_replacements + patch_structural_info.

3 个层次:
  1) patch_structural_info: 纯函数, 改 structural_info (不需要 mock)
  2) apply_replacements: Stage 4 编排 (写布局/重建/刷 viewports/更新 session)
  3) apply_fixed_replacements: 卡点 3 入口 (吃 list 跑 Stage 4)
"""
from __future__ import annotations

import json

import pytest

from app.chat.agent.tools.floor_plan_tools import _build_vrscene_id
from app.chat.agent.tools.style_match.shared.models import AssetDecision, AssetTask, FixedReplacement, RoomDecision
from app.chat.agent.tools.style_match.stage4.apply_replacements import (
    apply_fixed_replacements,
    apply_replacements,
    patch_structural_info,
)
from tests.fixtures.real_qdrant import make_003prod_pool_payload


def _async_return(value):
    """构造一个 async fn, 返 value. 给 get_struct_fn 之类的注入用."""
    async def _fn(*a, **kw):
        return value
    return _fn


# ===========================================================================
# _build_vrscene_id (新签名: 只接 filePath, 固定根替换)
# ===========================================================================

class TestBuildVrsceneId:
    """新签名 _build_vrscene_id(filePath) → str.

    规则: /data1/khh/ai_design/NAS/003Prod_Model_test_vrscene/... → /Z/003Prod_Model_test_vrscene/...
    异常: filePath 缺 / 不含 marker → 返 ""
    """

    def test_正常data体系路径_返Z体系(self):
        src = "/data1/khh/ai_design/NAS/003Prod_Model_test_vrscene/GoldenHome_livingroom/sofa/test_sofa_0001/test_sofa_0001.vrscene"
        out = _build_vrscene_id(src)
        assert out == "/Z/003Prod_Model_test_vrscene/GoldenHome_livingroom/sofa/test_sofa_0001/test_sofa_0001.vrscene"

    def test_中段保持_不变(self):
        """新函数只换根, 中段和后缀 1:1 透传."""
        src = "/data1/khh/ai_design/NAS/003Prod_Model_test_vrscene/a/b/c/c.vrscene"
        out = _build_vrscene_id(src)
        assert "/Z/003Prod_Model_test_vrscene/a/b/c/c.vrscene" == out
        # 中段 a/b/c/c.vrscene 必须原样保留
        assert out.endswith("/a/b/c/c.vrscene")

    def test_空串_返空(self):
        assert _build_vrscene_id("") == ""

    def test_缺marker_返空(self):
        """filePath 不含 003Prod_Model_test_vrscene → 视为非法, 返空."""
        assert _build_vrscene_id("/data1/khh/ai_design/NAS/OtherPool/sofa/x/x.vrscene") == ""

    def test_Windows风格_不识别(self):
        """新签名不再做 Windows 路径兼容, D:/xxx 应返空 (按当前规则)."""
        # 当前实现: 简单 str.replace, Windows 路径里含 "003Prod_Model_test_vrscene" 也会被替换
        # 锁住这个行为, 后续要改兼容逻辑时, 这个测试会失败提醒
        win_path = "D:/Users/003Prod_Model_test_vrscene/a/b/c/c.vrscene"
        out = _build_vrscene_id(win_path)
        # 因为 filePath 含 marker, str.replace 会试图把 "003Prod_Model_test_vrscene/" 替换成 "/Z/003Prod_Model_test_vrscene/"
        # 当前行为: 不会替换 (因为前面没有 /data1/khh/ai_design/NAS/ 前缀), 整个串原样返回
        assert "003Prod_Model_test_vrscene" in out
        # 但不会有 /Z/ 前缀
        assert not out.startswith("/Z/")


# ===========================================================================
# patch_structural_info (纯函数, 重点测)
# ===========================================================================

class TestPatchStructuralInfo:
    def test_改rooms_data_模式(self):
        """没传 full_structural_info → 走 rooms_data 直接改."""
        rooms_data = [
            {"_id": "r1", "rule_furniture": [{"_id": "/old/0"}, {"_id": "/old/1"}]},
        ]
        t = AssetTask("r1", 0, "sofa", "sofa", "/old/0")
        d = AssetDecision(task=t, selected_id="999", selected_payload=make_003prod_pool_payload("sofa", 999, "n"),
                          decision_reason="x", severity="none", new_path="/new/0/0.vrscene")

        out_si, new_decisions = patch_structural_info(None, rooms_data, [RoomDecision(room_id="r1", decisions=[d])])
        assert "rooms" in out_si
        # rule_furniture[0] 被改了
        assert out_si["rooms"][0]["rule_furniture"][0]["_id"] == "/new/0/0.vrscene"
        # rule_furniture[1] 不动
        assert out_si["rooms"][0]["rule_furniture"][1]["_id"] == "/old/1"
        # 1 个 decision
        assert len(new_decisions) == 1
        assert new_decisions[0]["room_id"] == "r1"
        assert new_decisions[0]["old_raw_id"] == "/old/0"
        assert new_decisions[0]["new_path"] == "/new/0/0.vrscene"
        assert new_decisions[0]["model_id"] == "999"
        assert new_decisions[0]["model_name"] == "n"

    def test_改full_structural_info_模式(self):
        """有 full_structural_info → 在它里面改, rooms_data 不变."""
        full_si = {
            "rooms": [
                {"_id": "r1", "rule_furniture": [{"_id": "/old/0"}]},
            ],
        }
        rooms_data = [{"_id": "ghost", "rule_furniture": []}]   # 不该被改
        t = AssetTask("r1", 0, "sofa", "sofa", "/old/0")
        d = AssetDecision(task=t, selected_id="999", selected_payload=make_003prod_pool_payload("sofa", 999, "n"),
                          decision_reason="x", severity="none", new_path="/new/0/0.vrscene")

        out_si, _ = patch_structural_info(full_si, rooms_data, [RoomDecision(room_id="r1", decisions=[d])])
        # full_si 自己被改了
        assert out_si["rooms"][0]["rule_furniture"][0]["_id"] == "/new/0/0.vrscene"
        # rooms_data 完全没动
        assert rooms_data[0]["_id"] == "ghost"

    def test_无selected_payload_跳过(self):
        t = AssetTask("r1", 0, "sofa", "sofa", "/old/0")
        d = AssetDecision(task=t, selected_id=None, selected_payload=None,
                          decision_reason="x", severity="major")
        _, new_decisions = patch_structural_info(
            None, [{"_id": "r1", "rule_furniture": []}], [RoomDecision(room_id="r1", decisions=[d])]
        )
        assert new_decisions == []

    def test_无new_path_跳过(self):
        rooms_data = [{"_id": "r1", "rule_furniture": [{"_id": "/old/0"}]}]
        t = AssetTask("r1", 0, "sofa", "sofa", "/old/0")
        d = AssetDecision(
            task=t, selected_id="999",
            selected_payload=make_003prod_pool_payload("sofa", 999, "n"),
            decision_reason="x", severity="none", new_path="",
        )
        # 注入一个 build_vrscene_id_fn 永远返空, 模拟"拿不到 path"
        _, new_decisions = patch_structural_info(
            None, rooms_data, [RoomDecision(room_id="r1", decisions=[d])],
            build_vrscene_id_fn=lambda *a, **kw: "",
        )
        assert new_decisions == []

    def test_room_id不在_跳过(self):
        rooms_data = [{"_id": "r1", "rule_furniture": [{"_id": "/old/0"}]}]
        t = AssetTask("ghost_room", 0, "sofa", "sofa", "/old/0")
        d = AssetDecision(task=t, selected_id="999", selected_payload=make_003prod_pool_payload("sofa", 999, "n"),
                          decision_reason="x", severity="none", new_path="/new/0")
        _, new_decisions = patch_structural_info(None, rooms_data, [RoomDecision(room_id="r1", decisions=[d])])
        assert new_decisions == []

    def test_rule_furniture_index越界_跳过(self):
        rooms_data = [{"_id": "r1", "rule_furniture": [{"_id": "/old/0"}]}]   # 只有 1 个
        t = AssetTask("r1", 5, "sofa", "sofa", "/old/0")
        d = AssetDecision(task=t, selected_id="999", selected_payload=make_003prod_pool_payload("sofa", 999, "n"),
                          decision_reason="x", severity="none", new_path="/new/0")
        _, new_decisions = patch_structural_info(None, rooms_data, [RoomDecision(room_id="r1", decisions=[d])])
        assert new_decisions == []

    def test_payload缺filePath_走get_asset_fn_注入(self):
        rooms_data = [{"_id": "r1", "rule_furniture": [{"_id": "/old/0"}]}]
        t = AssetTask("r1", 0, "sofa", "sofa", "/old/0")
        # selected_payload 故意没 filePath → 应该调 get_asset_fn
        d = AssetDecision(
            task=t, selected_id="999", selected_payload={"modelID": 999, "modelName": "n"},
            decision_reason="x", severity="none", new_path="",   # new_path 空 → 需要 build_vrscene_id
        )

        def get_asset(mid):
            return {"payload": make_003prod_pool_payload("sofa", 999, "n")}

        def build_vr(filePath: str) -> str:
            # 新签名: 只接 filePath, 返新平台 _id
            return f"/new/{filePath.split('/')[-2]}.vrscene"

        out_si, new_decisions = patch_structural_info(
            None, rooms_data, [RoomDecision(room_id="r1", decisions=[d])],
            get_asset_fn=get_asset,
            build_vrscene_id_fn=build_vr,
        )
        assert len(new_decisions) == 1
        # 新签名: build_vr 只接 filePath, 取倒数第 2 段 (model_name) 作为新 _id
        # fixture: /data1/khh/.../sofa/n/n.vrscene → split('/')[-2] = "n"
        assert new_decisions[0]["new_path"] == "/new/n.vrscene"


# ===========================================================================
# apply_replacements (Stage 4 编排)
# ===========================================================================

def _mk_decision(room="r1", idx=0, new_path="/new/0", mid="999"):
    t = AssetTask(room, idx, "sofa", "sofa", "/old/0")
    return AssetDecision(
        task=t, selected_id=mid,
        selected_payload=make_003prod_pool_payload("sofa", int(mid), f"n{mid}"),
        decision_reason="x", severity="none", new_path=new_path,
    )


def _mk_room_decision(room="r1", idx=0, new_path="/new/0", mid="999"):
    return RoomDecision(room_id=room, decisions=[_mk_decision(room, idx, new_path, mid)])


class TestApplyReplacements:
    @pytest.mark.asyncio
    async def test_完整链路_写布局_重建_刷vp_更新session(self):
        rooms_data = [{"_id": "r1", "rule_furniture": [{"_id": "/old/0"}]}]
        room_decisions = [_mk_room_decision()]

        # 5 个外部依赖的 mock
        async def write_layout(structural_info: str):
            assert json.loads(structural_info)["rooms"][0]["rule_furniture"][0]["_id"] == "/new/0"
            return {"code": 0, "data": {"layout_id": "layout_001"}}

        async def submit_build(layout_id: str):
            assert layout_id == "layout_001"
            return "build_task_001"

        async def poll(client, task_type, task_id, max_retries=60, interval=5):
            assert task_id == "build_task_001"
            return {"task_result": {"data": {
                "scene_id": "scene_new", "scene_version": 2,
                "viewports": [{"x": 0, "y": 0, "w": 100, "h": 100}],
            }}}

        async def get_struct(scene_id, scene_version):
            return {"code": 0, "data": {}}   # 不会用到 (build_scene 已经给了 viewports)

        update_session_calls = []

        async def update_session(db, session, **kw):
            update_session_calls.append(kw)

        result = await apply_replacements(
            None, None, None, rooms_data, room_decisions,
            write_layout_fn=write_layout,
            submit_build_fn=submit_build,
            poll_fn=poll,
            get_struct_fn=get_struct,
            update_session_fn=update_session,
        )
        assert result["status"] == "success"
        assert result["scene_id"] == "scene_new"
        assert result["scene_version"] == 2
        assert result["layout_id"] == "layout_001"
        assert len(result["replacements"]) == 1
        assert len(update_session_calls) == 1
        kw = update_session_calls[0]
        assert kw["scene_id"] == "scene_new"
        assert kw["scene_version"] == 2
        assert kw["status"] == "scene_done"
        assert "scene_viewports" in kw

    @pytest.mark.asyncio
    async def test_无decision_no_change(self):
        """decisions 为空 → 直接 no_change, 不调外部."""
        write_called = []

        async def write_layout(structural_info: str):
            write_called.append(structural_info)
            return {"code": 0}

        result = await apply_replacements(
            None, None, None, [], [],
            write_layout_fn=write_layout,
        )
        assert result["status"] == "no_change"
        assert write_called == []

    @pytest.mark.asyncio
    async def test_write_layout_返错误_透传(self):
        async def write_layout(structural_info: str):
            return {"code": 500, "message": "platform down"}

        result = await apply_replacements(
            None, None, None, [{"_id": "r1", "rule_furniture": [{"_id": "/old"}]}], [_mk_room_decision()],
            write_layout_fn=write_layout,
        )
        assert "error" in result
        assert "write_layout" in result["error"]

    @pytest.mark.asyncio
    async def test_write_layout_抛异常_被捕获(self):
        async def write_layout(structural_info: str):
            raise RuntimeError("network broken")

        result = await apply_replacements(
            None, None, None, [{"_id": "r1", "rule_furniture": [{"_id": "/old"}]}], [_mk_room_decision()],
            write_layout_fn=write_layout,
        )
        assert "error" in result
        assert "network broken" in result["error"]

    @pytest.mark.asyncio
    async def test_build_scene返scene_id为空_返error(self):
        async def write_layout(structural_info: str):
            return {"code": 0, "data": {"layout_id": "L1"}}

        async def submit_build(layout_id: str):
            return "T1"

        async def poll(client, task_type, task_id, **kw):
            return {"task_result": {"data": {}}}   # 没 scene_id

        result = await apply_replacements(
            None, None, None, [{"_id": "r1", "rule_furniture": [{"_id": "/old"}]}], [_mk_room_decision()],
            write_layout_fn=write_layout,
            submit_build_fn=submit_build,
            poll_fn=poll,
            get_struct_fn=_async_return({"code": 0, "data": {}}),
        )
        assert "error" in result
        assert "scene_id" in result["error"]

    @pytest.mark.asyncio
    async def test_build_scene没viewports_返回error(self):
        """★ build_scene 没 viewports → 现在直接失败,不走 fallback."""
        async def write_layout(structural_info: str):
            return {"code": 0, "data": {"layout_id": "L1"}}

        async def submit_build(layout_id: str):
            return "T1"

        async def poll(client, task_type, task_id, **kw):
            return {"task_result": {"data": {"scene_id": "s", "scene_version": 2}}}

        result = await apply_replacements(
            None, None, None,
            [{"_id": "r1", "rule_furniture": [{"_id": "/old"}]}], [_mk_room_decision()],
            write_layout_fn=write_layout,
            submit_build_fn=submit_build,
            poll_fn=poll,
            get_struct_fn=_async_return({"code": 0, "data": {}}),
            update_session_fn=_async_return({"status": "ok"}),
        )
        assert "error" in result
        assert "viewports" in result["error"]


# ===========================================================================
# apply_fixed_replacements (卡点 3)
# ===========================================================================

class TestApplyFixedReplacements:
    @pytest.mark.asyncio
    async def test_走apply_replacements_主体(self):
        """★ apply_fixed_replacements 内部走 apply_replacements 的注入点."""
        rooms_data = [{"_id": "r1", "rule_furniture": [{"_id": "/old/0"}]}]
        # ★ 必须有 new_payload (selected_payload), 否则 patch_structural_info 会跳过
        pre = make_003prod_pool_payload("sofa", 999, "n")
        fixed = [FixedReplacement(
            room_id="r1", rule_furniture_index=0, new_model_id="999", new_payload=pre,
        )]
        decisions_made = []

        async def write_layout(structural_info: str):
            si = json.loads(structural_info)
            decisions_made.append(si["rooms"][0]["rule_furniture"][0]["_id"])
            return {"code": 0, "data": {"layout_id": "L1"}}

        async def submit_build(layout_id: str):
            return "T1"

        async def poll(client, task_type, task_id, **kw):
            return {"task_result": {"data": {
                "scene_id": "s", "scene_version": 2,
                "viewports": [{"x": 0, "y": 0, "w": 100, "h": 100}],
            }}}

        async def update_session(db, session, **kw):
            pass

        result = await apply_fixed_replacements(
            None, None, None, rooms_data, fixed,
            write_layout_fn=write_layout,
            submit_build_fn=submit_build,
            poll_fn=poll,
            update_session_fn=update_session,
        )
        assert result["status"] == "success"
        assert decisions_made[0] != "/old/0"

    @pytest.mark.asyncio
    async def test_new_payload注入_跳过getAsset(self):
        """★ new_payload 显式注入 → patch_structural_info 不该再调 get_asset_fn."""
        rooms_data = [{"_id": "r1", "rule_furniture": [{"_id": "/old/0"}]}]
        pre = make_003prod_pool_payload("sofa", 999, "pre_loaded")
        fixed = [FixedReplacement(
            room_id="r1", rule_furniture_index=0, new_model_id="999", new_payload=pre,
        )]

        # 不提供 get_asset 注入点 (patch_structural_info 会用 payload_service.get_asset)
        # 但因 new_payload 完整 (含 filePath), 不会进 get_asset 分支
        async def write_layout(structural_info: str):
            return {"code": 0, "data": {"layout_id": "L1"}}

        async def submit_build(layout_id: str):
            return "T1"

        async def poll(client, task_type, task_id, **kw):
            return {"task_result": {"data": {
                "scene_id": "s", "scene_version": 2,
                "viewports": [{"x": 0, "y": 0, "w": 100, "h": 100}],
            }}}

        async def update_session(db, session, **kw):
            pass

        result = await apply_fixed_replacements(
            None, None, None, rooms_data, fixed,
            write_layout_fn=write_layout,
            submit_build_fn=submit_build,
            poll_fn=poll,
            update_session_fn=update_session,
        )
        assert result["status"] == "success"
        # 决策里 model_name 是 pre_loaded (来自 new_payload)
        assert result["replacements"][0]["model_name"] == "pre_loaded"
