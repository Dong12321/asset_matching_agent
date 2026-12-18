"""★ Stage 2 单测: search_per_asset / search_one_asset.

重点:
  - 并发执行
  - 候选截断
  - 单个失败不影响其它
  - 空 task 列表
"""
from __future__ import annotations

import pytest

from app.chat.agent.tools.style_match.shared.models import AssetTask
from app.chat.agent.tools.style_match.stage2.search_per_asset import (
    search_one_asset,
    search_per_asset,
)


def _task(cat: str = "sofa") -> AssetTask:
    return AssetTask(
        room_id="livingroom_0",
        rule_furniture_index=0,
        original_category=cat,
        category=cat,
        old_raw_id="/Z/003Prod/Old/x_111/old.vrscene",
        search_query=f"奶油风 {cat}",
        search_tags={"styleList": "奶油风"},
    )


def _cand(model_id: str, category: str = "sofa") -> dict:
    return {
        "modelID": model_id,
        "modelName": f"x{model_id}",
        "payload": {"modelID": model_id, "category": category},
        "tags": "",
        "source_round": 1,
    }


class TestSearchOneAsset:
    @pytest.mark.asyncio
    async def test_正常检索返候选(self):
        import importlib
        mod = importlib.import_module("app.chat.agent.tools.style_match.stage2.search_per_asset")
        real_search = mod.multi_path_search

        async def fake_search(task, **kw):
            return [_cand("1", task.category)]

        mod.multi_path_search = fake_search
        try:
            t = _task()
            out = await search_one_asset(t)
        finally:
            mod.multi_path_search = real_search
        assert len(out) >= 1

    @pytest.mark.asyncio
    async def test_结果透传不做二次截断(self):
        import importlib
        mod = importlib.import_module("app.chat.agent.tools.style_match.stage2.search_per_asset")
        real_search = mod.multi_path_search

        async def fake_search(task, **kw):
            return [_cand(str(i), task.category) for i in range(100)]

        mod.multi_path_search = fake_search
        try:
            t = _task()
            out = await search_one_asset(t)
        finally:
            mod.multi_path_search = real_search
        # 截断由 multi_path_search 负责, search_one_asset 只做透传
        assert len(out) == 100


class TestSearchPerAsset:
    @pytest.mark.asyncio
    async def test_并发跑多个task(self):
        import importlib
        mod = importlib.import_module("app.chat.agent.tools.style_match.stage2.search_per_asset")
        real_search = mod.multi_path_search
        from collections import defaultdict
        hits_per_cat = defaultdict(int)

        async def fake_search(task, **kw):
            hits_per_cat[task.category] += 1
            return [_cand("1", task.category)]

        mod.multi_path_search = fake_search
        try:
            tasks = [_task("sofa"), _task("carpet"), _task("lighting")]
            results = await search_per_asset(tasks)
        finally:
            mod.multi_path_search = real_search
        assert len(results) == 3
        assert all(len(r) == 1 for r in results)
        # 每个 cat 都跑过
        assert set(hits_per_cat.keys()) == {"sofa", "carpet", "lighting"}

    @pytest.mark.asyncio
    async def test_单个失败不影响其它(self):
        import importlib
        mod = importlib.import_module("app.chat.agent.tools.style_match.stage2.search_per_asset")
        real_search = mod.multi_path_search

        async def fake_search(task, **kw):
            if task.category == "bad_cat":
                raise RuntimeError("boom")
            return [_cand("1", task.category)]

        mod.multi_path_search = fake_search
        try:
            tasks = [_task("sofa"), _task("bad_cat"), _task("carpet")]
            results = await search_per_asset(tasks)
        finally:
            mod.multi_path_search = real_search
        assert len(results) == 3
        assert len(results[0]) == 1   # sofa OK
        assert results[1] == []       # bad_cat 失败 → 返空
        assert len(results[2]) == 1   # carpet OK

    @pytest.mark.asyncio
    async def test_空task列表_返空(self):
        results = await search_per_asset([])
        assert results == []
