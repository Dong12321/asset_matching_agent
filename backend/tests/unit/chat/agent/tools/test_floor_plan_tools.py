"""floor_plan_tools helper 函数单测."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.chat.agent.tools.floor_plan_tools import (
    active_focus_add_rooms,
    merge_active_focus_rooms,
)


class TestMergeActiveFocusRooms:
    def test_新增房间补空映射(self):
        current = {"bedroom_0": {"bed": ["Bed_L3"]}}
        result = merge_active_focus_rooms(current, ["study_0"])
        assert result == {
            "bedroom_0": {"bed": ["Bed_L3"]},
            "study_0": {},
        }

    def test_已有房间保留资产映射(self):
        current = {"bedroom_0": {"bed": ["Bed_L3"], "nightstand": ["Nightstand_L3"]}}
        result = merge_active_focus_rooms(current, ["bedroom_0"])
        assert result == current

    def test_混合新增和已有(self):
        current = {"bedroom_0": {"bed": ["Bed_L3"]}}
        result = merge_active_focus_rooms(current, ["bedroom_0", "livingroom_0", "study_0"])
        assert result == {
            "bedroom_0": {"bed": ["Bed_L3"]},
            "livingroom_0": {},
            "study_0": {},
        }

    def test_空current(self):
        result = merge_active_focus_rooms({}, ["bedroom_0"])
        assert result == {"bedroom_0": {}}

    def test_空room_ids不修改(self):
        current = {"bedroom_0": {"bed": ["Bed_L3"]}}
        result = merge_active_focus_rooms(current, [])
        assert result == current


class TestActiveFocusAddRooms:
    def test_更新session(self):
        session = SimpleNamespace(
            active_focus_json=json.dumps({"bedroom_0": {"bed": ["Bed_L3"]}}, ensure_ascii=False)
        )
        active_focus_add_rooms(session, ["study_0"])
        updated = json.loads(session.active_focus_json)
        assert updated == {
            "bedroom_0": {"bed": ["Bed_L3"]},
            "study_0": {},
        }

    def test_空session创建新json(self):
        session = SimpleNamespace(active_focus_json="")
        active_focus_add_rooms(session, ["bedroom_0"])
        updated = json.loads(session.active_focus_json)
        assert updated == {"bedroom_0": {}}

    def test_损坏的json被重置(self):
        session = SimpleNamespace(active_focus_json="not json")
        active_focus_add_rooms(session, ["bedroom_0"])
        updated = json.loads(session.active_focus_json)
        assert updated == {"bedroom_0": {}}
