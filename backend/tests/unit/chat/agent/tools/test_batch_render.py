"""batch_render 工具单测."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.chat.agent.tools.batch_render import _active_room_ids_from_session


class TestActiveRoomIdsFromSession:
    def test_从active_focus_json解析房间列表(self):
        session = SimpleNamespace(
            active_focus_json=json.dumps({
                "bedroom_0": {"bed": ["Bed_L3"]},
                "livingroom_0": {"sofa": ["Sofa_L3"]},
            }, ensure_ascii=False)
        )
        assert _active_room_ids_from_session(session) == ["bedroom_0", "livingroom_0"]

    def test_active_focus为空返回空(self):
        session = SimpleNamespace(active_focus_json="")
        assert _active_room_ids_from_session(session) == []

    def test_active_focus损坏返回空(self):
        session = SimpleNamespace(active_focus_json="not json")
        assert _active_room_ids_from_session(session) == []
