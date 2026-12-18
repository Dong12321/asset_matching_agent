from app.chat.agent.tools.style_match.shared.models import (
    AssetDecision,
    AssetTask,
    RoomDecision,
)
from app.chat.agent.tools.style_match.shared.reference_evidence import (
    evaluate_reference_selection,
)


def _decision(category: str, payload: dict, selected_id: str = "100") -> RoomDecision:
    task = AssetTask(
        room_id="livingroom_0",
        rule_furniture_index=0,
        original_category=category,
        category=category,
        old_raw_id="old",
    )
    return RoomDecision(
        room_id="livingroom_0",
        decisions=[AssetDecision(
            task=task,
            selected_id=selected_id,
            selected_payload=payload,
        )],
    )


def test_核心品类可作为参考图关键视觉约束证据():
    evidence = evaluate_reference_selection(
        {"furniture_type": "sofa", "style": "现代简约风"},
        [_decision("sofa", {"category": "sofa", "styleList": "工业风"})],
    )
    assert evidence["automatic_key_visual_hit"] is True
    assert evidence["hit_dimensions"] == ["core_category"]
    assert evidence["manual_review_status"] == "pending"


def test_风格颜色材质命中均可复算():
    evidence = evaluate_reference_selection(
        {
            "furniture_type": "tea_table",
            "style": "北欧风",
            "dominant_colors": ["Blue"],
            "dominant_materials": ["Wood"],
        },
        [_decision("tea_table", {
            "category": "tea_table",
            "styleList": "['北欧风']",
            "Hue_category_dominant": "Blue",
            "Mat_category_dominant": "Wood",
        })],
    )
    assert set(evidence["hit_dimensions"]) == {
        "core_category", "style", "main_color", "material"
    }


def test_兼容品类也能形成核心品类证据():
    evidence = evaluate_reference_selection(
        {"furniture_type": "storage_cabinet"},
        [_decision("book_cabinet", {"category": "book_cabinet"})],
    )
    assert evidence["automatic_key_visual_hit"] is True
    assert evidence["hit_dimensions"] == ["core_category"]


def test_无选中资产不能计视觉约束命中():
    evidence = evaluate_reference_selection(
        {"furniture_type": "sofa", "dominant_colors": ["Blue"]},
        [_decision("sofa", {"category": "sofa"}, selected_id="")],
    )
    assert evidence["automatic_key_visual_hit"] is False
    assert evidence["selected_assets"] == []


def test_没有参考图时不适用():
    evidence = evaluate_reference_selection(None, [])
    assert evidence["applicable"] is False
    assert evidence["manual_review_status"] == "not_applicable"
