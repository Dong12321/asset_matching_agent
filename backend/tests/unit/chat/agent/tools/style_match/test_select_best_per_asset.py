"""select_best_per_asset 单测: Stage 3 选优逻辑."""
from __future__ import annotations

import pytest

from app.chat.agent.tools.style_match.shared.models import AssetDecision, AssetTask, RoomDecision
from app.chat.agent.tools.style_match.stage3.select_best_per_asset import (
    select_best_by_rule,
    select_best_per_asset,
)
from tests.fixtures.real_qdrant import make_003prod_pool_payload


def _task(cat: str = "sofa") -> AssetTask:
    return AssetTask(
        room_id="livingroom_0",
        rule_furniture_index=0,
        original_category=cat,
        category=cat,
        old_raw_id="x",
        search_query=f"奶油风 {cat}",
        search_tags={"styleList": "奶油风"},
    )


def _cand(model_id, cat="sofa", name="x") -> dict:
    return {
        "modelID": str(model_id),
        "modelName": name,
        "payload": make_003prod_pool_payload(cat, model_id, name),
        "tags": "",
        "source_round": 1,
    }


class TestSelectBestByRule:
    def test_基本选第一条(self):
        t = _task("sofa")
        cands = [_cand(1, "sofa"), _cand(2, "sofa"), _cand(3, "sofa")]
        d = select_best_by_rule(t, cands)
        assert d.selected_id == "1"
        assert d.severity == "none"

    def test_cat硬过滤_非匹配不选(self):
        """★ 防御: Qdrant 数据脏, 候选里有 cat 不匹配的 → 跳过, 不选."""
        t = _task("sofa")
        cands = [_cand(1, "carpet"), _cand(2, "sofa"), _cand(3, "lighting")]
        d = select_best_by_rule(t, cands)
        # 跳过 cat≠sofa 的 #1,#3, 选 #2
        assert d.selected_id == "2"

    def test_全无cat匹配_major_severity(self):
        t = _task("sofa")
        cands = [_cand(1, "carpet"), _cand(2, "lighting")]
        d = select_best_by_rule(t, cands)
        assert d.selected_id is None
        assert d.severity == "major"

    def test_空cands_major(self):
        d = select_best_by_rule(_task(), [])
        assert d.selected_id is None
        assert d.severity == "major"

    def test_decision_reason人类可读(self):
        d = select_best_by_rule(_task("sofa"), [_cand(1, "sofa")])
        assert "规则取 #1" in d.decision_reason
        assert "sofa" in d.decision_reason


class TestSelectBestPerAsset:
    @pytest.mark.asyncio
    async def test_批量(self):
        tasks = [_task("sofa"), _task("carpet"), _task("sofa")]
        cands = [
            [_cand(11, "sofa")],
            [_cand(22, "carpet")],
            [_cand(33, "sofa")],
        ]
        room_decisions = await select_best_per_asset(tasks, cands)
        # 全部 task 都在同一个 room, 应聚类为一个 RoomDecision
        assert len(room_decisions) == 1
        assert isinstance(room_decisions[0], RoomDecision)
        assert room_decisions[0].room_id == "livingroom_0"
        assert len(room_decisions[0].decisions) == 3
        assert [d.selected_id for d in room_decisions[0].decisions] == ["11", "22", "33"]
