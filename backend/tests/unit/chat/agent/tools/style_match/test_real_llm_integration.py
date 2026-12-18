"""真实 LLM 回归测试 (regression 套件).

跑通条件: backend/.env 配置了 VL_API_KEY (阿里云 DashScope).
没配置时整个模块自动 skip, 不影响其他测试.

跑法:
    pytest -m regression -v tests/unit/chat/agent/tools/style_match/test_real_llm_integration.py
"""
from __future__ import annotations

import json

import pytest

from app.chat.agent.tools.style_match import resolve_rooms_and_cats
from app.chat.agent.tools.style_match.shared.llm_client import llm_json

# 强制: 没 key 时整个文件 skip
pytestmark = [
    pytest.mark.regression,
    pytest.mark.asyncio,
]

def _require_real_llm(real_llm_caller):
    """fixture guard: real_llm_caller 已自带 skip, 这里只是显式一下."""
    return real_llm_caller

# ===========================================================================
# llm_json 基础连通性
# ===========================================================================

class TestRealLLMConnectivity:
    """先确认 API 通道打通, 后续测试才有意义."""

    async def test_连通性(self, real_llm_caller):
        """调 1 次 hello, 确认能拿到非空 content."""
        content = await real_llm_caller.call("回复一个字: 好", temperature=0.0, max_tokens=10)
        assert isinstance(content, str)
        assert content.strip() != ""
        assert "好" in content or "ok" in content.lower() or len(content) > 0

    async def test_走llm_json_工厂(self, real_llm_caller):
        """走 style_match.llm_json 包装, 确认 extract_json 能剥 markdown fence."""
        prompt = """输出严格 JSON: {"answer": 42}. 只输出 JSON, 不要其他文字."""
        result = await llm_json(
            prompt, temperature=0.0, max_tokens=64, llm_caller=real_llm_caller.call,
        )
        assert isinstance(result, dict)
        # qwen3-vl-plus 通常会回 {"answer": 42}, 容忍 42 数字
        assert result.get("answer") == 42

# ===========================================================================
# Stage 1: resolve_rooms_and_cats (真实 LLM 抽房间 + 类别)
# ===========================================================================

class TestRealResolveRoomsAndCats:
    """真实 LLM 抽 target_rooms / target_categories."""

    def _all_cats(self, result) -> set[str]:
        cats: set[str] = set()
        for mapping in result.matched_by_room.values():
            cats.update(mapping.keys())
        return cats

    async def test_中文输入_客厅换沙发(self, real_llm_caller):
        result = await resolve_rooms_and_cats(
            user_input="帮我把客厅的沙发换成奶油色",
            available_room_ids=["livingroom_0", "bedroom_0", "study_0"],
            llm_caller=real_llm_caller.call,
            room_assets_map={
                "livingroom_0": {"sofa": ["sofa"], "carpet": ["carpet"]},
                "bedroom_0": {"bed": ["bed"]},
            },
        )
        # 至少抽到 livingroom_0
        assert "livingroom_0" in result.matched_room_ids, f"未抽到客厅, 实际: {result.matched_room_ids}"
        # 至少抽到 sofa
        assert "sofa" in self._all_cats(result), f"未抽到 sofa, 实际: {result.matched_by_room}"

    async def test_多房间输入(self, real_llm_caller):
        result = await resolve_rooms_and_cats(
            user_input="客厅和卧室都换一下地毯",
            available_room_ids=["livingroom_0", "bedroom_0", "study_0"],
            llm_caller=real_llm_caller.call,
            room_assets_map={
                "livingroom_0": {"sofa": ["sofa"], "carpet": ["carpet"]},
                "bedroom_0": {"bed": ["bed"], "carpet": ["carpet"]},
            },
        )
        # 应该抽到 2 个房间
        assert "livingroom_0" in result.matched_room_ids
        assert "bedroom_0" in result.matched_room_ids
        # 应该抽到 carpet
        assert "carpet" in self._all_cats(result)

