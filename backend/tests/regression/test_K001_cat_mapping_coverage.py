"""K-001 regression: 类别映射表覆盖率 50% → 100%.

修复方: 赵一冉 (T-001)
验收: docs/cat-mapping-v2.md 实际数据填好, 144 cat 100% 覆盖 (有效或 EXCLUDE)

当前状态: SKIP (尚未修复)
"""
from __future__ import annotations

import pytest

from tests.regression.conftest import K_FIXED

pytestmark = [
    pytest.mark.regression,
    pytest.mark.skipif(
        not K_FIXED["K-001"],
        reason="K-001 尚未修复, 详见 docs/cat-mapping-v2.md + project-progress §6.1",
    ),
]


class TestK001CatMappingCoverage:
    """K-001 修复后应满足:"""

    def test_144cat_全覆盖(self):
        """拓源 144 cat 必须全部出现在 cat-mapping-v2.csv, 有效或 EXCLUDE 都行."""
        # TODO (赵一冉): 读 CSV, 统计 tuoyuan_cat 去重数 == 144
        ...

    def test_有效映射率_大于_70_pct(self):
        """EXCLUDE 率 < 30% (v1 是 50%)."""
        # TODO (赵一冉): 读 CSV, EXCLUDE 行数 / 总行数
        ...

    def test_EXCLUDE_行_有_reason(self):
        """EXCLUDE 行必须有 EXCLUDE_REASON 字段."""
        # TODO (赵一冉): 读 CSV, EXCLUDE 行 reason 非空
        ...

    def test_5条model_id_反查_一致(self):
        """任意 5 个 model_id 在 Qdrant payload 的 category 字段 == canonical_cat."""
        # TODO (赵一冉): 走 tests/fixtures/real_qdrant 反查
        ...
