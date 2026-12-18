"""★ Stage 2 单测: multi_path_search + scoring.

覆盖:
  - 标签召回 + 向量召回合并去重
  - 综合分数排序
  - 候选截断到 MAX_CANDIDATES_PER_ASSET
  - 无候选时返空
"""
from __future__ import annotations

import pytest

from app.chat.agent.tools.style_match.shared.constants import MAX_CANDIDATES_PER_ASSET
from app.chat.agent.tools.style_match.shared.models import AssetTask
from app.chat.agent.tools.style_match.stage2.multi_path_search import multi_path_search
from app.chat.agent.tools.style_match.stage2.scoring import (
    compute_dimension_match_score,
    compute_final_score,
    normalize_scores,
)


def _task(search_tags: dict | None = None) -> AssetTask:
    return AssetTask(
        room_id="livingroom_0",
        rule_furniture_index=0,
        original_category="sofa",
        category="sofa",
        old_raw_id="/Z/003Prod/Old/x/old.vrscene",
        search_query="奶油风 sofa",
        search_tags=search_tags or {"styleList": "奶油风"},
    )


def _payload(model_id: str, **fields) -> dict:
    return {"modelID": model_id, "modelName": f"x{model_id}", "category": "sofa", **fields}


class TestScoring:
    def test_normalize_scores_正常范围(self):
        assert normalize_scores([0.1, 0.5, 0.9]) == [0.0, 0.5, 1.0]

    def test_normalize_scores_全部相同(self):
        assert normalize_scores([0.5, 0.5, 0.5]) == [0.0, 0.0, 0.0]

    def test_compute_dimension_match_score_全命中(self):
        payload = _payload("1", styleList="奶油风", Hue_category_dominant="White_Cream")
        tags = {"styleList": "奶油风", "Hue_category_dominant": "White_Cream"}
        assert compute_dimension_match_score(payload, tags) == 1.0

    def test_compute_dimension_match_score_部分命中(self):
        payload = _payload("1", styleList="奶油风", Hue_category_dominant="Black")
        tags = {"styleList": "奶油风", "Hue_category_dominant": "White_Cream"}
        assert compute_dimension_match_score(payload, tags) == 0.5

    def test_compute_dimension_match_score_带权重(self):
        payload = _payload("1", styleList="奶油风", Hue_category_dominant="Black")
        tags = {"styleList": "奶油风", "Hue_category_dominant": "White_Cream"}
        weights = {"styleList": 2.0, "Hue_category_dominant": 1.0}
        # styleList 命中 (2), Hue 未命中 (0), 总权 3 → 2/3
        assert compute_dimension_match_score(payload, tags, weights) == pytest.approx(2 / 3)

    def test_compute_final_score(self):
        assert compute_final_score(0.8, 0.5, alpha=0.6, beta=0.4) == pytest.approx(0.68)


class TestMultiPathSearch:
    @pytest.mark.asyncio
    async def test_无候选时返空(self):
        import importlib
        mod = importlib.import_module("app.chat.agent.tools.style_match.stage2.multi_path_search")
        real_vector = mod.vector_rank
        real_tag = mod.tag_filter

        async def fake_vector(*a, **kw):
            return []

        def fake_tag(*a, **kw):
            return []

        mod.vector_rank = fake_vector
        mod.tag_filter = fake_tag
        try:
            out = await multi_path_search(_task())
        finally:
            mod.vector_rank = real_vector
            mod.tag_filter = real_tag
        assert out == []

    @pytest.mark.asyncio
    async def test_精确标签无召回时使用同品类向量兜底并留痕(self):
        import importlib
        mod = importlib.import_module("app.chat.agent.tools.style_match.stage2.multi_path_search")
        real_vector = mod.vector_rank
        real_tag = mod.tag_filter

        async def fake_vector(*a, **kw):
            assert kw["payload_filter"] == {"category": "sofa"}
            return [{"payload": _payload("near", styleList="原木风"), "score": 0.73}]

        def fake_tag(*a, **kw):
            return []

        mod.vector_rank = fake_vector
        mod.tag_filter = fake_tag
        try:
            out = await multi_path_search(_task({"styleList": "现代简约风"}))
        finally:
            mod.vector_rank = real_vector
            mod.tag_filter = real_tag

        assert [item["modelID"] for item in out] == ["near"]
        assert out[0]["exact_tag_match"] is False
        assert out[0]["fallback_reason"] == "no_exact_tag_candidate"

    @pytest.mark.asyncio
    async def test_多路合并去重_向量不引入新候选(self):
        import importlib
        mod = importlib.import_module("app.chat.agent.tools.style_match.stage2.multi_path_search")
        real_vector = mod.vector_rank
        real_tag = mod.tag_filter

        async def fake_vector(*a, **kw):
            return [
                {"payload": _payload("1", styleList="奶油风"), "score": 0.9},
                {"payload": _payload("2", styleList="现代简约风"), "score": 0.8},
            ]

        def fake_tag(category, filters, limit):
            field = list(filters.keys())[0]
            if field == "styleList":
                return [{"modelID": "1", "modelName": "x1", "payload": _payload("1", styleList="奶油风"), "tags": "", "source_round": 1}]
            if field == "Hue_category_dominant":
                return [
                    {"modelID": "1", "modelName": "x1", "payload": _payload("1", Hue_category_dominant="White_Cream"), "tags": "", "source_round": 1},
                    {"modelID": "3", "modelName": "x3", "payload": _payload("3", Hue_category_dominant="White_Cream"), "tags": "", "source_round": 1},
                ]
            return []

        mod.vector_rank = fake_vector
        mod.tag_filter = fake_tag
        try:
            task = _task({"styleList": "奶油风", "Hue_category_dominant": "White_Cream"})
            out = await multi_path_search(task)
        finally:
            mod.vector_rank = real_vector
            mod.tag_filter = real_tag

        ids = [c["modelID"] for c in out]
        assert "1" in ids  # 两路标签都命中
        assert "3" in ids  # 仅 Hue 路命中
        assert "2" not in ids  # 仅向量, 不应被召回
        assert len(ids) == len(set(ids))  # 无重复

    @pytest.mark.asyncio
    async def test_按综合分数排序(self):
        import importlib
        mod = importlib.import_module("app.chat.agent.tools.style_match.stage2.multi_path_search")
        real_vector = mod.vector_rank
        real_tag = mod.tag_filter

        async def fake_vector(*a, **kw):
            return [
                {"payload": _payload("low_vec", styleList="现代简约风"), "score": 0.3},
                {"payload": _payload("high_vec", styleList="奶油风"), "score": 0.9},
            ]

        def fake_tag(category, filters, limit):
            field = list(filters.keys())[0]
            if field == "styleList":
                return [
                    {"modelID": "low_vec", "modelName": "xlow_vec", "payload": _payload("low_vec", styleList="现代简约风"), "tags": "", "source_round": 1},
                    {"modelID": "high_vec", "modelName": "xhigh_vec", "payload": _payload("high_vec", styleList="奶油风"), "tags": "", "source_round": 1},
                ]
            return []

        mod.vector_rank = fake_vector
        mod.tag_filter = fake_tag
        try:
            task = _task({"styleList": "奶油风"})
            out = await multi_path_search(task)
        finally:
            mod.vector_rank = real_vector
            mod.tag_filter = real_tag

        # high_vec 风格命中且向量分高, 应该排第一
        assert out[0]["modelID"] == "high_vec"
        assert out[0]["final_score"] > out[1]["final_score"]

    @pytest.mark.asyncio
    async def test_截断到MAX(self):
        import importlib
        mod = importlib.import_module("app.chat.agent.tools.style_match.stage2.multi_path_search")
        real_vector = mod.vector_rank
        real_tag = mod.tag_filter

        async def fake_vector(*a, **kw):
            return [
                {"payload": _payload(str(i), styleList="奶油风"), "score": 0.5 + i * 0.01}
                for i in range(100)
            ]

        def fake_tag(category, filters, limit):
            return [
                {"modelID": str(i), "modelName": f"x{i}", "payload": _payload(str(i), styleList="奶油风"), "tags": "", "source_round": 1}
                for i in range(100)
            ]

        mod.vector_rank = fake_vector
        mod.tag_filter = fake_tag
        try:
            task = _task({"styleList": "奶油风"})
            out = await multi_path_search(task)
        finally:
            mod.vector_rank = real_vector
            mod.tag_filter = real_tag

        assert len(out) == MAX_CANDIDATES_PER_ASSET
