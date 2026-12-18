from __future__ import annotations

from app.chat.agent.engine import (
    AgentEngine,
    _extract_last_user_images,
    _has_independent_text_constraints,
    _text_has_room_constraint,
)
from app.chat.agent.tools.style_match.shared.reference_schema import (
    normalise_reference_understanding,
)


def _image(url: str) -> dict:
    return {"type": "image_url", "image_url": {"url": url}}


def test_extracts_at_most_three_images_from_last_user_turn():
    messages = [
        {"role": "user", "content": [_image("old")]},
        {"role": "assistant", "content": "ok"},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "按这些图搭配"},
                _image("1"), _image("2"), _image("3"), _image("4"),
            ],
        },
    ]
    assert [item["image_url"]["url"] for item in _extract_last_user_images(messages)] == [
        "1", "2", "3"
    ]


def test_text_fallback_requires_independent_constraints():
    assert not _has_independent_text_constraints("按参考图搭配客厅")
    assert _has_independent_text_constraints("按参考图搭配客厅，但改成北欧风蓝色木质")
    assert _has_independent_text_constraints("客厅想显得更轻盈宽敞")
    assert _text_has_room_constraint("把主卧按图中感觉搭配")
    assert not _text_has_room_constraint("按图中感觉搭配")


async def test_failed_reference_without_text_constraints_stops_safely(monkeypatch):
    import app.chat.agent.engine as engine_module

    async def failed_understanding(_images):
        return normalise_reference_understanding(
            None, error_code="vision_model_error", error_message="timeout"
        )

    monkeypatch.setattr(engine_module, "understand_reference_images", failed_understanding)
    monkeypatch.setattr(AgentEngine, "_persist_reference_understanding", lambda *args, **kwargs: _false())
    engine = AgentEngine()
    messages = [{"role": "user", "content": [
        {"type": "text", "text": "按参考图搭配客厅"}, _image("data:image/png;base64,eA==")
    ]}]

    events = [event async for event in engine.execute_stream(messages, "conv", "user")]
    assert any(event["type"] == "reference_image_understanding" for event in events)
    assert events[-1]["type"] == "complete"
    assert "没有执行搭配" in events[-1]["content"]
    assert not any(event.get("type") == "tool_call_start" for event in events)


async def _false() -> bool:
    return False


async def test_local_text_keeps_working_when_configured_model_denies_request(monkeypatch):
    import app.chat.agent.engine as engine_module

    async def model_denied(*args):
        return {"intent": "chat", "model_unavailable": True}

    async def style_match(self, messages, conversation_id, user_id, route, text):
        assert route["local_rules"] is True
        assert text == "把客厅地毯换成奶油风"
        yield {"type": "complete", "content": "本地规则"}

    monkeypatch.setattr(engine_module.settings, "LOCAL_DEMO", True)
    monkeypatch.setattr(engine_module.settings, "VL_API_KEY", "configured-for-test")
    monkeypatch.setattr(engine_module, "route_intent", model_denied)
    monkeypatch.setattr(AgentEngine, "_execute_style_match", style_match)

    messages = [{"role": "user", "content": "把客厅地毯换成奶油风"}]
    events = [event async for event in AgentEngine().execute_stream(messages, "conv", "user")]
    assert events[-1]["content"] == "本地规则"


async def test_local_unavailable_vision_does_not_replace_from_unread_reference(monkeypatch):
    import app.chat.agent.engine as engine_module

    async def failed_understanding(_images):
        return normalise_reference_understanding(
            None, error_code="all_reference_images_failed", error_message="vision_model_error",
        )

    monkeypatch.setattr(engine_module.settings, "LOCAL_DEMO", True)
    monkeypatch.setattr(engine_module.settings, "VL_API_KEY", "configured-for-test")
    monkeypatch.setattr(engine_module, "understand_reference_images", failed_understanding)
    monkeypatch.setattr(AgentEngine, "_persist_reference_understanding", lambda *args: _false())
    messages = [{"role": "user", "content": [
        {"type": "text", "text": "茶几按参考图的造型，改成北欧风"}, _image("data:image/png;base64,eA=="),
    ]}]
    events = [event async for event in AgentEngine().execute_stream(messages, "conv", "user")]
    assert "视觉模型不可用" in events[-1]["content"]
    assert not any(event["type"] == "tool_call_start" for event in events)
