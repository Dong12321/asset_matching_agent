import json

from app.chat.agent.tools.style_match.tool import (
    _build_room_assets_map,
    _load_room_display_names_from_session,
)


class _Session:
    scene_viewports = json.dumps([
        {"room_id": "livingroom_0", "name": "客厅"},
        {"room_id": "livingroom_0", "name": "餐厅"},
        {"room_id": "bedroom_0", "name": "儿童房1"},
        {"room_id": "bedroom_1", "name": "卧室1"},
        {"room_id": "flex_room_0", "name": "书房1"},
    ], ensure_ascii=False)


def test_真实平台客厅核心资产全部进入可检索映射():
    rooms = [{
        "_id": "livingroom_0",
        "rule_furniture": [
            {"category": "living_room_multi_person_sofa", "_id": "sofa-id"},
            {"category": "living_room_side_table", "_id": "table-id"},
            {"category": "31_Sofas_BackgroundWall", "_id": "wall-id"},
            {"category": "Carpet", "_id": "carpet-id"},
        ],
    }]
    mapping = _build_room_assets_map(rooms)["livingroom_0"]
    assert mapping["sofa"] == ["living_room_multi_person_sofa"]
    assert mapping["tea_table"] == ["living_room_side_table"]
    assert mapping["sofas_backgroundwall"] == ["31_Sofas_BackgroundWall"]
    assert mapping["carpet"] == ["Carpet"]


def test_平台视角显示名按房间去重聚合():
    assert _load_room_display_names_from_session(_Session()) == {
        "livingroom_0": ["客厅", "餐厅"],
        "bedroom_0": ["儿童房1"],
        "bedroom_1": ["卧室1"],
        "flex_room_0": ["书房1"],
    }
