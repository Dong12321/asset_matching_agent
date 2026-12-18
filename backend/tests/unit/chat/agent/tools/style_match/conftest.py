"""style_match 测试套件共享 fixture.

把 fixtures 路径放进 sys.path (避免 tests/fixtures 找不到),
并提供 style_match 专用 fixture.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

# 把 backend/ 加进 sys.path (项目根)
BACKEND_ROOT = Path(__file__).resolve().parents[4]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


@pytest.fixture
def real_qdrant_baseline():
    """加载真实 baseline_qdrant.json."""
    from tests.fixtures.real_qdrant import get_baseline
    return get_baseline()


@pytest.fixture
def mock_llm():
    """预编程 mock LLM caller."""
    from tests.fixtures.real_llm import MockLLMCaller
    return MockLLMCaller()


@pytest.fixture
def failing_llm():
    """总是失败的 LLM caller."""
    from tests.fixtures.real_llm import FailingLLMCaller
    return FailingLLMCaller()


@pytest.fixture(scope="session")
def real_llm_caller():
    """真实 LLM caller (qwen3-vl-plus).

    - 需要 backend/.env 配置 VL_API_KEY
    - 没 key 自动 skip (CI 跑空, 本地有 key 才执行)
    - session scope 减少重复构造
    """
    from app.config import settings
    if not settings.VL_API_KEY:
        pytest.skip("VL_API_KEY 未配置, 跳过真实 LLM 测试")

    from tests.fixtures.real_llm import RealLLMCaller
    caller = RealLLMCaller()
    print(f"\n[fixture] real_llm_caller: {caller.describe()}")
    return caller
