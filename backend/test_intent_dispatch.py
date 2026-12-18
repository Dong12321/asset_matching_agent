"""
意图路由测试: 验证 engine.execute_stream 的 3 个意图 dispatch 行为.

测试矩阵:
  1. "渲染卧室"     → query, query_type=render → _execute_render_only (不调 style_match)
  2. "我要奶油风"   → style_match, rooms=[] → _execute_style_match 调 style_match
  3. "换掉沙发"     → style_match, rooms=[] → _execute_style_match 调 style_match (单家具, Stage 1 LLM #0 抽 cat)
  4. "客厅有什么"   → query, query_type=assets → _execute_query LLM 自主 (不调 style_match)
  5. "你好"         → chat → _execute_chat

每个 case mock LLM + mock tool_registry, 验证:
  - 调了哪个 engine._execute_* 路径
  - 传给 style_match 的 rooms 是什么
  - 传给 batch_render 的 rooms 是什么
  - 是否会调 style_match

★ 旧: 早期测试还覆盖了 router 抽 categories 走 path A 的场景
  现在 router 不抽 cat, style_match 唯一路径, 该 case 已删
"""
from __future__ import annotations

import asyncio
import json
import sys
from unittest.mock import AsyncMock, MagicMock, patch
from types import SimpleNamespace


# 用户实际 session 的 rooms
USER_ACTUAL_ROOMS = [
    "other_room_0", "bathroom_0", "bathroom_1", "balcony_0", "balcony_1",
    "kitchen_0", "flex_room_0", "bedroom_0", "bedroom_1", "bedroom_2",
    "livingroom_0",
]


def make_fake_route(route: dict):
    """mock route_intent 返回值"""
    async def _fake(user_message, floor_plan_context=""):
        return route
    return _fake


def make_fake_batch_render(image_urls: dict[str, str] | None = None):
    """mock BatchRenderTool.execute"""
    if image_urls is None:
        image_urls = {"bedroom_0": "https://x.com/bedroom.jpg"}
    async def _fake(self, conversation_id, rooms=None, **kwargs):
        return {
            "status": "success",
            "success_count": len(rooms) if rooms else 3,
            "total_count": len(rooms) if rooms else 3,
            "renders": [
                {"room_id": rid, "image_url": url, "success": True}
                for rid, url in image_urls.items()
            ],
            "message": "渲染完成",
        }
    return _fake


def make_fake_style_match():
    """mock StyleMatchTool.execute, 记录调用参数.

    ★ 旧 categories 参数已删, 不用记录.
    """
    recorded = {"called": False, "rooms": None}
    async def _fake(self, style, conversation_id, rooms=None, **kwargs):
        recorded["called"] = True
        recorded["rooms"] = rooms
        return {"status": "success", "message": "ok"}
    return _fake, recorded


def make_fake_llm_stream(content: str):
    """mock agent_llm 流式输出"""
    class FakeChoice:
        def __init__(self, content):
            self.delta = SimpleNamespace(content=content, tool_calls=None)
            self.finish_reason = "stop"
    class FakeChunk:
        def __init__(self, content):
            self.choices = [FakeChoice(content)]
    def _fake_create(**kwargs):
        chunks = [FakeChunk(c) for c in [content]]
        async def _gen():
            for c in chunks:
                yield c
        return _gen()
    return _fake_create


# ============== Case 1: "渲染卧室" → render_only ==============
async def case_1_render_only():
    print("=" * 60)
    print("Case 1: 渲染卧室 -> query + render")
    print("=" * 60)

    fake_route = make_fake_route({
        "intent": "query", "query_type": "render", "rooms": ["bedroom_0"],
        "style": ""
    })

    with patch("app.chat.agent.engine.route_intent", fake_route), \
         patch("app.chat.agent.tools.BatchRenderTool.execute", make_fake_batch_render()), \
         patch("app.chat.agent.engine.agent_llm") as mock_llm:
        mock_llm.model = "qwen3"
        mock_llm.client.chat.completions.create = make_fake_llm_stream("卧室渲染完成! ![卧室](https://x.com/bedroom.jpg)")

        from app.chat.agent.engine import AgentEngine
        engine = AgentEngine()
        events = []
        async for ev in engine.execute_stream(
            messages=[{"role": "user", "content": "渲染卧室"}],
            conversation_id="test-conv-1",
            user_id="test-user",
        ):
            events.append(ev)

    # 验证: 调了 batch_render, 没调 style_match
    tool_calls = [ev["tool_name"] for ev in events if ev.get("type") == "tool_call_start"]
    print(f"tool calls: {tool_calls}")
    assert "batch_render" in tool_calls, f"应该调 batch_render, 实际 {tool_calls}"
    assert "style_match" not in tool_calls, f"不应该调 style_match! 实际 {tool_calls}"
    print("[PASS] Case 1: 渲染XX 走 render_only, 不调 style_match")


# ============== Case 2: "我要奶油风" → style_match 全 furniture ==============
async def case_2_style_match_full():
    print("=" * 60)
    print("Case 2: 我要奶油风 -> style_match, 全家具")
    print("=" * 60)

    fake_route = make_fake_route({
        "intent": "style_match", "style": "奶油风", "rooms": [],
        "query_type": ""
    })
    fake_sm, sm_recorded = make_fake_style_match()

    with patch("app.chat.agent.engine.route_intent", fake_route), \
         patch("app.chat.agent.tools.StyleMatchTool.execute", fake_sm), \
         patch("app.chat.agent.tools.BatchRenderTool.execute", make_fake_batch_render()), \
         patch("app.chat.agent.engine.agent_llm") as mock_llm:
        mock_llm.model = "qwen3"
        mock_llm.client.chat.completions.create = make_fake_llm_stream("搭配完成")

        from app.chat.agent.engine import AgentEngine
        engine = AgentEngine()
        events = []
        async for ev in engine.execute_stream(
            messages=[{"role": "user", "content": "我要奶油风"}],
            conversation_id="test-conv-2",
            user_id="test-user",
        ):
            events.append(ev)

    print(f"style_match recorded: {sm_recorded}")
    assert sm_recorded["called"], "应该调 style_match"
    # ★ 旧: assert sm_recorded["categories"] in (None, [])  (path A 已删)
    print("[PASS] Case 2: 整体搭配走 style_match")


# ============== Case 3: "换掉沙发" → style_match 单家具 ==============
async def case_3_style_match_single():
    print("=" * 60)
    print("Case 3: 换掉沙发 -> style_match (Stage 1 LLM #0 自己抽 cat)")
    print("=" * 60)

    # ★ 旧: router 返回 categories=["sofa"] 走 path A
    #   现在 router 不抽 cat, categories 字段已删, Stage 1 LLM #0 自己抽
    fake_route = make_fake_route({
        "intent": "style_match", "style": "换掉沙发", "rooms": [],
        "query_type": ""
    })
    fake_sm, sm_recorded = make_fake_style_match()

    with patch("app.chat.agent.engine.route_intent", fake_route), \
         patch("app.chat.agent.tools.StyleMatchTool.execute", fake_sm), \
         patch("app.chat.agent.tools.BatchRenderTool.execute", make_fake_batch_render()), \
         patch("app.chat.agent.engine.agent_llm") as mock_llm:
        mock_llm.model = "qwen3"
        mock_llm.client.chat.completions.create = make_fake_llm_stream("沙发已换")

        from app.chat.agent.engine import AgentEngine
        engine = AgentEngine()
        events = []
        async for ev in engine.execute_stream(
            messages=[{"role": "user", "content": "换掉沙发"}],
            conversation_id="test-conv-3",
            user_id="test-user",
        ):
            events.append(ev)

    print(f"style_match recorded: {sm_recorded}")
    assert sm_recorded["called"], "应该调 style_match"
    # ★ 旧: assert sm_recorded["categories"] == ["sofa"]  (path A 已删)
    print("[PASS] Case 3: 换掉XX 走 style_match")


# ============== Case 4: "客厅有什么" → query assets ==============
async def case_4_query_assets():
    print("=" * 60)
    print("Case 4: 客厅有什么 -> query, query_type=assets (LLM 自主)")
    print("=" * 60)

    fake_route = make_fake_route({
        "intent": "query", "query_type": "assets", "rooms": ["livingroom_0"],
        "style": ""
    })

    with patch("app.chat.agent.engine.route_intent", fake_route), \
         patch("app.chat.agent.engine.agent_llm") as mock_llm:
        mock_llm.model = "qwen3"
        # query 路径: LLM 看到工具列表, 自己选 get_room_assets 然后 final_answer
        # 这里 mock 一个简单 LLM 直接返回内容
        async def fake_create(**kwargs):
            # 返回 chunk
            for chunk_text in ["客厅有 ", "沙发 ", "茶几 ", "电视"]:
                yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=chunk_text, tool_calls=None), finish_reason="stop")])
        mock_llm.client.chat.completions.create = fake_create

        from app.chat.agent.engine import AgentEngine
        engine = AgentEngine()
        events = []
        async for ev in engine.execute_stream(
            messages=[{"role": "user", "content": "客厅有什么"}],
            conversation_id="test-conv-4",
            user_id="test-user",
        ):
            events.append(ev)

    tool_calls = [ev["tool_name"] for ev in events if ev.get("type") == "tool_call_start"]
    print(f"tool calls: {tool_calls}")
    assert "style_match" not in tool_calls, f"query_assets 路径不应该调 style_match! 实际 {tool_calls}"
    assert "batch_render" not in tool_calls, f"query_assets 路径不应该调 batch_render"
    print("[PASS] Case 4: query_assets 走 LLM 自主, 不调 style_match/batch_render")


# ============== Case 5: "你好" → chat ==============
async def case_5_chat():
    print("=" * 60)
    print("Case 5: 你好 -> chat (纯对话)")
    print("=" * 60)

    fake_route = make_fake_route({
        "intent": "chat", "style": "", "rooms": [], "categories": [], "query_type": ""
    })

    with patch("app.chat.agent.engine.route_intent", fake_route), \
         patch("app.chat.agent.engine.agent_llm") as mock_llm:
        mock_llm.model = "qwen3"
        async def fake_create(**kwargs):
            for chunk_text in ["你", "好", "!"]:
                yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=chunk_text, tool_calls=None), finish_reason="stop")])
        mock_llm.client.chat.completions.create = fake_create

        from app.chat.agent.engine import AgentEngine
        engine = AgentEngine()
        events = []
        async for ev in engine.execute_stream(
            messages=[{"role": "user", "content": "你好"}],
            conversation_id="test-conv-5",
            user_id="test-user",
        ):
            events.append(ev)

    tool_calls = [ev["tool_name"] for ev in events if ev.get("type") == "tool_call_start"]
    print(f"tool calls: {tool_calls}")
    assert len(tool_calls) == 0, f"chat 路径不应该调任何工具! 实际 {tool_calls}"
    print("[PASS] Case 5: chat 走纯 LLM 对话, 不调工具")


async def main():
    await case_1_render_only()
    await case_2_style_match_full()
    await case_3_style_match_single()
    await case_4_query_assets()
    await case_5_chat()
    print("\n" + "=" * 60)
    print("[ALL PASS] 5 个意图 dispatch case 全过!")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
