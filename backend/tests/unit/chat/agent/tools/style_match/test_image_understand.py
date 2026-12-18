from __future__ import annotations

from app.chat.agent.tools.style_match.shared.image_understand import (
    merge_reference_understandings,
    understand_reference_image,
)
from app.chat.agent.tools.style_match.shared.reference_schema import (
    normalise_reference_understanding,
)


def test_multi_image_merge_keeps_primary_category_and_deduplicates_features():
    first = normalise_reference_understanding({
        "furniture_type": "sofa",
        "room_guess": "livingroom",
        "style": "奶油风",
        "dominant_colors": ["White_Cream"],
        "dominant_materials": ["Fabric"],
        "confidence": 0.9,
    })
    second = normalise_reference_understanding({
        "furniture_type": "carpet",
        "room_guess": "livingroom",
        "style": "奶油风",
        "dominant_colors": ["White_Cream", "Beige_Taupe"],
        "dominant_materials": ["Fabric"],
        "confidence": 0.8,
    })

    merged = merge_reference_understandings([first, second])
    assert merged["furniture_type"] == "sofa"
    assert merged["dominant_colors"] == ["White_Cream", "Beige_Taupe"]
    assert merged["image_count"] == 2
    assert merged["usable_image_count"] == 2


async def test_missing_image_url_returns_standard_failure():
    result = await understand_reference_image({"type": "image_url", "image_url": {}})
    assert result["schema_version"] == "A3-v1"
    assert result["status"] == "failed"
    assert result["error_code"] == "missing_image_url"
