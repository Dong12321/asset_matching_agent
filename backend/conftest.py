"""backend 根 conftest.

★ pytest 启动时, conftest.py 在 import 测试模块之前执行.
  这里必须先把 backend/ 加到 sys.path + 强制 UTF-8, 否则
  `from app.chat.agent.tools.style_match import ...` 找不到
  且中文测试名在 Windows cp936 下会被搞乱.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# 强制 UTF-8 (Windows 默认 cp936/GBK 会让 pytest assertion rewriter 读测试源文件炸)
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
os.environ.setdefault("PYTHONUTF8", "1")

# backend 根
_BACKEND_ROOT = Path(__file__).resolve().parent
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))


# ============================================================================
# 全局 fixture
# ============================================================================

import pytest


@pytest.fixture(scope="session")
def backend_root() -> Path:
    """backend 根目录绝对路径."""
    return _BACKEND_ROOT


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    return _BACKEND_ROOT / "tests" / "fixtures"
