"""★ 卡点 2 单测: search_tag_filter (Stage 2b - payload 精确匹配).

覆盖:
  - 基本 filter 命中
  - 空 filters 也能跑
  - search 抛异常 → 返空 list
  - 注入自定义 payload_search_fn / hard_filter_fn
"""
from __future__ import annotations

from app.chat.agent.tools.style_match.stage2.search_tag_filter import tag_filter
from tests.fixtures.real_qdrant import make_003prod_pool_payload


def _result(payloads: list) -> dict:
    return {"items": [{"payload": p} for p in payloads]}


class TestTagFilter:
    def test_基本命中(self):
        """search 返 1 条 → tag_filter 返 1 条."""
        p = make_003prod_pool_payload("sofa", 111, "sofa_001")
        result = tag_filter(
            category="sofa",
            filters={"Hue_dominant": "Beige"},
            limit=8,
            payload_search_fn=lambda f, l: _result([p]),
        )
        assert len(result) == 1
        assert result[0]["modelID"] == "111"
        assert result[0]["modelName"] == "sofa_001"

    def test_空category_返空(self):
        result = tag_filter(category="", filters={}, limit=8)
        assert result == []

    def test_search抛异常_返空不崩(self):
        def boom(f, l):
            raise RuntimeError("qdrant down")
        result = tag_filter(
            category="sofa", filters={}, limit=8,
            payload_search_fn=boom,
        )
        assert result == []

    def test_filters_注入到search(self):
        """filters 应该被传到 payload_search_fn."""
        captured = {}

        def capture(filt, lim):
            captured["filters"] = filt
            captured["limit"] = lim
            return {"items": []}

        tag_filter(
            category="sofa",
            filters={"Hue_dominant": "Beige", "Mat_dominant": "Linen"},
            limit=10,
            payload_search_fn=capture,
        )
        assert captured["limit"] == 10
        assert captured["filters"]["category"] == "sofa"
        assert captured["filters"]["Hue_dominant"] == "Beige"
        assert captured["filters"]["Mat_dominant"] == "Linen"

    def test_自定义hard_filter(self):
        """注入的 hard_filter 应该生效."""
        p = make_003prod_pool_payload("sofa", 777, "sofa_007")

        # 自定义: 只放行 modelID 含 "777"
        def only_777(payload):
            return "777" in str(payload.get("modelID", ""))

        result = tag_filter(
            category="sofa", filters={}, limit=8,
            payload_search_fn=lambda f, l: _result([p]),
            hard_filter_fn=only_777,
        )
        assert len(result) == 1

        # 现在试 hard_filter 拒
        def only_999(payload):
            return "999" in str(payload.get("modelID", ""))
        result = tag_filter(
            category="sofa", filters={}, limit=8,
            payload_search_fn=lambda f, l: _result([p]),
            hard_filter_fn=only_999,
        )
        assert result == []

    def test_payload里没modelID_被跳过(self):
        """★ 防御: payload 无 modelID (key 缺失 / 显式空) 应该跳过."""
        good = make_003prod_pool_payload("sofa", 888, "sofa_008")
        no_key = make_003prod_pool_payload("sofa", 889, "sofa_009")
        del no_key["modelID"]        # 缺 key
        empty_mid = make_003prod_pool_payload("sofa", 890, "sofa_010")
        empty_mid["modelID"] = ""    # 空串
        result = tag_filter(
            category="sofa", filters={}, limit=8,
            payload_search_fn=lambda f, l: _result([good, no_key, empty_mid]),
        )
        # 只有 good 保留
        assert len(result) == 1
        assert result[0]["modelID"] == "888"

    def test_search返非dict_不崩(self):
        result = tag_filter(
            category="sofa", filters={}, limit=8,
            payload_search_fn=lambda f, l: "not a dict",
        )
        assert result == []
