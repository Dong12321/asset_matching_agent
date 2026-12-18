"""★ 卡点 2 单测: search_vector_rank (Stage 2c - 向量语义排序).

覆盖:
  - 基本返回 (按 payload + score)
  - 空 query 返空
  - 注入 vector_search_fn / hard_filter_fn
  - vector_service 抛异常 → 返空不崩
  - payload_filter 透传给 search_fn
"""
from __future__ import annotations

import pytest

from app.chat.agent.tools.style_match.stage2.search_vector_rank import vector_rank
from tests.fixtures.real_qdrant import (
    make_003prod_pool_payload,
    make_vector_search_result,
)


class TestVectorRank:
    @pytest.mark.asyncio
    async def test_基本返回(self):
        p = make_003prod_pool_payload("sofa", 111, "sofa_001")

        async def fake_search(q, l, t, p_filter):
            return make_vector_search_result([p], [0.85])

        result = await vector_rank(
            query="奶油风 沙发",
            limit=8,
            threshold=0.25,
            vector_search_fn=fake_search,
        )
        assert len(result) == 1
        assert result[0]["payload"]["modelID"] == 111
        assert result[0]["score"] == 0.85

    @pytest.mark.asyncio
    async def test_空query_返空(self):
        result = await vector_rank(query="", limit=8, threshold=0.0)
        assert result == []

    @pytest.mark.asyncio
    async def test_vector抛异常_返空不崩(self):
        async def boom(q, l, t, p_filter):
            raise RuntimeError("vector down")

        result = await vector_rank(
            query="x", limit=8, threshold=0.0,
            vector_search_fn=boom,
        )
        assert result == []

    @pytest.mark.asyncio
    async def test_threshold传给了search_fn(self):
        captured = {}

        async def capture(q, l, t, p_filter):
            captured["query"] = q
            captured["limit"] = l
            captured["threshold"] = t
            captured["payload_filter"] = p_filter
            return []

        await vector_rank(
            query="奶油风", limit=12, threshold=0.35,
            payload_filter={"category": "sofa"},
            vector_search_fn=capture,
        )
        assert captured["query"] == "奶油风"
        assert captured["limit"] == 12
        assert captured["threshold"] == 0.35
        assert captured["payload_filter"] == {"category": "sofa"}

    @pytest.mark.asyncio
    async def test_score_从vector_score字段补(self):
        """★ 防御: vector_service 可能返 score=None (在 vector_score 字段)."""
        p = make_003prod_pool_payload("sofa", 333, "sofa_003")

        async def fake_search(q, l, t, p_filter):
            return [{"payload": p, "vector_score": 0.5}]

        result = await vector_rank(
            query="x", limit=8, threshold=0.0,
            vector_search_fn=fake_search,
        )
        assert result[0]["score"] == 0.5

    @pytest.mark.asyncio
    async def test_score缺失_默认0(self):
        p = make_003prod_pool_payload("sofa", 444, "sofa_004")

        async def fake_search(q, l, t, p_filter):
            return [{"payload": p}]   # 没 score

        result = await vector_rank(
            query="x", limit=8, threshold=0.0,
            vector_search_fn=fake_search,
        )
        assert result[0]["score"] == 0.0
