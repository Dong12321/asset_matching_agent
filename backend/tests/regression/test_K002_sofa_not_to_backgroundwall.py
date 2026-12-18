"""K-002 regression: sofa 漂移到 Sofas_BackgroundWall.

修复方: 赵一冉 (T-004) - strict_struct_to_db_cat 加守卫
       + Qdrant 检索时强过滤 *BackgroundWall
验收: tests/regression/test_K002_*.py 全过

当前状态: SKIP (尚未修复)
"""
from __future__ import annotations

import pytest

from tests.regression.conftest import K_FIXED

pytestmark = [
    pytest.mark.regression,
    pytest.mark.skipif(
        not K_FIXED["K-002"],
        reason="K-002 尚未修复, 详见 project-progress §6.2",
    ),
]


class TestK002SofaNotToBackgroundwall:
    """K-002 修复后应满足:"""

    def test_sofa_alias_不包含_BackgroundWall(self):
        """sofa 类的 alias 集合不允许含 *BackgroundWall*."""
        # TODO (赵一冉): 调 strict_struct_to_db_cat, 验证
        ...

    def test_检索结果_无_BackgroundWall_混入(self):
        """sofa 类检索, 命中的 payload.name 不应含 BackgroundWall."""
        # TODO (赵一冉): 走 real Qdrant 检索, 验 payload
        ...

    def test_守卫_抛出_明确异常(self):
        """sofa 尝试映射到 sofas_backgroundwall, strict_struct_to_db_cat 应明确拒绝."""
        # TODO (赵一冉): 测 strict_struct_to_db_cat('Sofas_BackgroundWall', expected='sofa')
        ...
