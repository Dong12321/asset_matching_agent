from __future__ import annotations

from app.chat.agent.tools.style_match.shared.reference_schema import (
    format_reference_context,
    has_reference_retrieval_features,
    normalise_reference_understanding,
    parse_reference_context,
    strip_reference_context,
    text_dimension_overrides,
)


def test_aliases_are_normalised_to_qdrant_values():
    result = normalise_reference_understanding({
        "furniture_type": "coffee_table",
        "room_guess": "客厅",
        "style": "现代简约",
        "dominant_colors": ["奶油白", "灰色"],
        "dominant_materials": ["原木", "玻璃"],
        "shape_keywords": ["rounded"],
        "confidence": 0.91,
    })

    assert result["status"] == "success"
    assert result["furniture_type"] == "tea_table"
    assert result["room_guess"] == "livingroom"
    assert result["style"] == "现代简约风"
    assert result["dominant_colors"] == ["White_Cream", "Grey"]
    assert result["dominant_materials"] == ["Wood", "Glass_Acrylic"]


def test_context_round_trip_is_machine_readable():
    understanding = normalise_reference_understanding({
        "furniture_type": "sofa",
        "room_guess": "livingroom",
        "style": "奶油风",
        "dominant_colors": ["White_Cream"],
        "dominant_materials": ["Fabric"],
        "confidence": 0.88,
    })
    query = "把客厅按这个感觉调整\n\n" + format_reference_context(understanding)

    parsed = parse_reference_context(query)
    assert parsed is not None
    assert parsed["furniture_type"] == "sofa"
    assert parsed["style"] == "奶油风"
    assert strip_reference_context(query) == "把客厅按这个感觉调整"
    assert has_reference_retrieval_features(parsed)


def test_only_category_is_not_enough_to_drive_retrieval():
    result = normalise_reference_understanding({
        "furniture_type": "sofa",
        "confidence": 0.8,
    })
    assert result["status"] == "partial"
    assert not has_reference_retrieval_features(result)


def test_text_override_dimensions_are_detected():
    assert text_dimension_overrides("保留图里的造型，但改成北欧风、蓝色、木质") == {
        "styleList", "Hue_category_dominant", "Mat_category_dominant"
    }


def test_failure_result_is_still_traceable():
    result = normalise_reference_understanding(
        None, error_code="vision_model_error", error_message="timeout"
    )
    assert result["schema_version"] == "A3-v1"
    assert result["status"] == "failed"
    assert result["error_code"] == "vision_model_error"
    assert format_reference_context(result) == ""
