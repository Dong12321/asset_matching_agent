"""K-003 regression: LLM 编造 cat 显式 skip.

修复方: 胡磊 (单元已修, 待转 regression)
验收: 真实 LLM 跑过 1 次, 编造 cat 必须在 skipped_unknown_cats 出现

当前状态: SKIP (单元测通过, regression 转测占位)
"""
from __future__ import annotations

import pytest

from tests.regression.conftest import K_FIXED

pytestmark = [
    pytest.mark.regression,
    pytest.mark.asyncio,
    pytest.mark.skipif(
        not K_FIXED["K-003"],
        reason="K-003 单元已修, 待转 regression (06-15 截止)",
    ),
]


class TestK003LlmFabricatedCat:
    """K-003 修复后应满足:"""

    async def test_编造_cat_显式_skip(self, real_llm_caller):
        """用户提 '换沙发和飞行器' (飞行器是 LLM 编造的), 飞行器必须进 skipped."""
        # TODO (胡磊): 走 resolve_rooms_and_cats, 注入 real_llm_caller
        ...

    async def test_编造_cat_不进_检索(self, real_llm_caller):
        """skipped 的 cat 不能进 search_per_asset."""
        # TODO (胡磊): 验 search_per_asset 收到的 cat 列表不含 skipped
        ...
