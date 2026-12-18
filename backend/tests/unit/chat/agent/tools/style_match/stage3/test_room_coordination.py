"""★ Stage 3 房间级搭配模块单测."""
from __future__ import annotations

import pytest

from app.chat.agent.tools.style_match.shared.models import AssetDecision, AssetTask, RoomDecision
from app.chat.agent.tools.style_match.stage3.room_coordination import (
    _compute_room_targets,
    _room_coordination_score,
    select_best_by_room_coordination,
)


def _task(room_id: str, category: str, style: str = "奶油风", hue: str = "", mat: str = "") -> AssetTask:
    tags: dict[str, str] = {"styleList": style}
    if hue:
        tags["Hue_category_dominant"] = hue
    if mat:
        tags["Mat_category_dominant"] = mat
    return AssetTask(
        room_id=room_id,
        rule_furniture_index=0,
        original_category=category,
        category=category,
        old_raw_id="/Z/003Prod/Old/x/old.vrscene",
        search_tags=tags,
    )


def _cand(model_id: str, category: str, style: str | list[str], hue: str = "", mat: str = "", final: float = 0.5) -> dict:
    payload = {"modelID": model_id, "category": category}
    if isinstance(style, list):
        payload["styleList"] = str(style)
    else:
        payload["styleList"] = f"['{style}']"
    if hue:
        payload["Hue_category_dominant"] = hue
    if mat:
        payload["Mat_category_dominant"] = mat
    return {
        "modelID": model_id,
        "modelName": f"x{model_id}",
        "payload": payload,
        "final_score": final,
    }


class TestRoomTargets:
    def test_compute_room_targets_取最常见值(self):
        tasks = [
            _task("r1", "sofa", style="奶油风", hue="White_Cream"),
            _task("r1", "bed", style="奶油风", hue="White_Cream"),
            _task("r1", "nightstand", style="现代简约风", hue="White_Cream"),
        ]
        targets = _compute_room_targets(tasks)
        assert targets["styleList"] == "奶油风"
        assert targets["Hue_category_dominant"] == "White_Cream"
        assert targets["Mat_category_dominant"] is None


class TestRoomCoordinationScore:
    def test_style_match(self):
        room_targets = {"styleList": "奶油风", "Hue_category_dominant": None, "Mat_category_dominant": None}
        c = _cand("1", "sofa", "奶油风")
        assert _room_coordination_score(c, room_targets) == 1.0

    def test_style_mismatch(self):
        room_targets = {"styleList": "奶油风", "Hue_category_dominant": None, "Mat_category_dominant": None}
        c = _cand("1", "sofa", "现代简约风")
        assert _room_coordination_score(c, room_targets) == 0.0

    def test_partial_match(self):
        room_targets = {"styleList": "奶油风", "Hue_category_dominant": "White_Cream", "Mat_category_dominant": None}
        c = _cand("1", "sofa", "奶油风", hue="Black")
        # style 命中 0.5, hue 没命中, 总权 0.8 → 0.5/0.8 = 0.625
        assert _room_coordination_score(c, room_targets) == pytest.approx(0.625)


class TestSelectBestByRoomCoordination:
    def test_返回room_decision结构(self):
        tasks = [
            _task("r1", "sofa", style="奶油风"),
        ]
        result = select_best_by_room_coordination(tasks, [[_cand("s1", "sofa", "奶油风")]])
        assert len(result) == 1
        assert isinstance(result[0], RoomDecision)
        assert result[0].room_id == "r1"
        assert len(result[0].decisions) == 1

    def test_同一房间内优先选共同风格(self):
        tasks = [
            _task("r1", "sofa", style="奶油风"),
            _task("r1", "bed", style="奶油风"),
        ]
        # sofa: #1 现代简约分高, #2 奶油风分低
        sofa_cands = [
            _cand("s1", "sofa", "现代简约风", final=0.9),
            _cand("s2", "sofa", "奶油风", final=0.6),
        ]
        # bed: #1 奶油风分高
        bed_cands = [
            _cand("b1", "bed", "奶油风", final=0.8),
        ]

        result = select_best_by_room_coordination(tasks, [sofa_cands, bed_cands])

        assert len(result) == 1
        rd = result[0]
        assert rd.room_id == "r1"
        assert len(rd.decisions) == 2
        # 房间目标是奶油风, sofa 的 s2(奶油风) 应该击败 s1(现代简约)
        sofa_d = next(d for d in rd.decisions if d.task.category == "sofa")
        assert sofa_d.selected_id == "s2"

    def test_空候选返回major(self):
        tasks = [
            _task("r1", "sofa", style="奶油风"),
            _task("r1", "bed", style="奶油风"),
        ]
        sofa_cands = [_cand("s1", "sofa", "奶油风")]
        bed_cands: list[dict] = []

        result = select_best_by_room_coordination(tasks, [sofa_cands, bed_cands])
        rd = result[0]
        bed_d = next(d for d in rd.decisions if d.task.category == "bed")
        assert bed_d.selected_id is None
        assert bed_d.severity == "major"

    def test_不同房间独立计算目标(self):
        tasks = [
            _task("r1", "sofa", style="奶油风"),
            _task("r2", "sofa", style="现代简约风"),
        ]
        cands = [
            [_cand("s1", "sofa", "奶油风", final=0.7)],
            [_cand("s2", "sofa", "现代简约风", final=0.7)],
        ]
        result = select_best_by_room_coordination(tasks, cands)
        assert len(result) == 2
        assert all(len(rd.decisions) == 1 for rd in result)
        assert all(rd.decisions[0].selected_id is not None for rd in result)
