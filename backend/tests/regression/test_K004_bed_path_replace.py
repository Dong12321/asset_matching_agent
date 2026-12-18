"""K-004 regression: 路径替换 + bed 漂移.

修复方: 赵一冉 (T-002 路径确认 + T-005 写路径替换回归测)
       + Qdrant 检索时强过滤 *BackgroundWall
验收: 路径替换后能渲染成功 + bed 检索不混入 bed_BackgroundWall

当前状态: SKIP (尚未修复)
"""
from __future__ import annotations

import pytest

from tests.regression.conftest import K_FIXED

pytestmark = [
    pytest.mark.regression,
    pytest.mark.skipif(
        not K_FIXED["K-004"],
        reason="K-004 尚未修复, 详见 docs/path-replace-diff.md + project-progress §6.4",
    ),
]


class TestK004BedPathReplace:
    """K-004 修复后应满足:"""

    def test_路径替换_后缀_正确(self):
        """拓源 filePath (.max) → 平台 _id (.v), 替换后能渲染."""
        # TODO (赵一冉): 走 path_converter_fn, 验 3 个采样数据
        ...

    def test_bed_检索_无_BackgroundWall(self):
        """bed 类检索, 命中的 payload.name 不应含 bed_BackgroundWall."""
        # TODO (赵一冉): 走 real Qdrant
        ...

    def test_真实_layout_替换_成功(self):
        """用 1 个真实 layout_id, 替换 1 个 bed, 验新 scene_id 可用."""
        # TODO (赵一冉): 端到端, 走 apply_fixed_replace
        #  注意: 平台 client 需 mock
        ...
