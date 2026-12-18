"""regression 套件 conftest.

策略:
  - regression 测试默认跑 (跟 unit 同)
  - 但**占位测** (K-001~K-004 还没修好) 用 @pytest.mark.skip
  - 修好后, 子模块文件改实现
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

# 强制 UTF-8 (Windows 默认 cp936/GBK)
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
os.environ.setdefault("PYTHONUTF8", "1")

# backend 根
_BACKEND_ROOT = Path(__file__).resolve().parents[2]
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))


# ===========================================================================
# 卡点修复状态
# ===========================================================================

K_FIXED = {
    "K-001": False,  # 类别映射表覆盖率, 赵一冉 T-001
    "K-002": False,  # sofa ↔ BackgroundWall 漂移, 赵一冉 T-004
    "K-003": False,  # LLM 编造 cat, 胡磊, 单元已修, 待转 regression
    "K-004": False,  # 路径替换 + bed 漂移, 赵一冉 T-002/T-005
}


def _k_xfail_marker(k_id: str):
    """卡点修好后用 xfail, 没修用 skip."""
    if K_FIXED.get(k_id, False):
        return pytest.mark.xfail(reason=f"{k_id} 修复中, 期望失败", strict=False)
    return pytest.mark.skip(reason=f"{k_id} 尚未修复, 详见 docs/project-progress.md §6")
