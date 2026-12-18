"""real_qdrant fixture: 真实 Qdrant payload 工厂 (从 baseline_qdrant.json 拉).

所有工厂的输入字段都是 1:1 对应 Qdrant 实际 payload schema, 不掺幻觉.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

# 真实 baseline 数据 (从 Qdrant:6333 拉的 1000-point 样本)
_BASELINE_PATH = Path(__file__).parent / "baseline_qdrant.json"
_BASELINE_CACHE: dict | None = None


def get_baseline() -> dict:
    """加载真实 baseline (首次加载后缓存)."""
    global _BASELINE_CACHE
    if _BASELINE_CACHE is None:
        with open(_BASELINE_PATH, "r", encoding="utf-8") as f:
            _BASELINE_CACHE = json.load(f)
    return _BASELINE_CACHE


def make_003prod_pool_payload(
    category: str = "sofa",
    model_id: int = 36862902166358096,
    model_name: str = "test_sofa_0001",
    **overrides,
) -> dict[str, Any]:
    """真实 payload 形态工厂."""
    p: dict[str, Any] = {
        "Asset_Class": "Seating",
        "Tone_Level": "Light_Warm",
        "Hue_category_dominant": "Beige_Taupe",
        "Hue_category_accent": "Brown",
        "Hue_dominant": "Beige",
        "Hue_accent": "Walnut",
        "Mat_category_dominant": "Fabric",
        "Mat_category_accent": "Wood",
        "Mat_dominant": "Linen",
        "Mat_accent": "Oak",
        "Mat_Tactility": "Soft_Woven",
        "Complexity": "Minimal_Clean",
        "Surface_Pattern": "Solid",
        "modelID": model_id,
        "modelName": model_name,
        "category": category,
        "styleList": "['奶油风']",
        "spaceIDList": "['1']",
        "spaceList": "['客厅']",
        "size.length": 2400.0,
        "size.width": 950.0,
        "size.height": 850.0,
        "level1_folder": "客厅",
        "level2_folder": "沙发",
        "level3_folder": model_name,
        "folder_path": f"D:/data/{category}/{model_name}",
        "json_filename": f"{model_name}.json",
        "json_path": f"D:/data/{category}/{model_name}/{model_name}.json",
        "json_size": 1024,
        "tagged": True,
        "tag_error": None,
        "Dense_Caption": "A test sofa with beige linen upholstery and oak legs, "
                         "suitable for cream-style living rooms.",
        "filePath": (
            f"/data1/khh/ai_design/NAS/003Prod_Model_test_vrscene/"
            f"GoldenHome_livingroom/{category}/{model_name}/{model_name}.vrscene"
        ),
    }
    p.update(overrides)
    return p


def make_vector_search_result(
    payloads: list[dict[str, Any]],
    scores: list[float] | None = None,
) -> list[dict[str, Any]]:
    """构造 vector_service 返回格式."""
    scores = scores or [0.8] * len(payloads)
    return [
        {"payload": p, "score": s}
        for p, s in zip(payloads, scores)
    ]


def get_rich_real_payload() -> dict[str, Any]:
    """★ 从 baseline 拿 1 份真实 rich payload (golden_sink_000018).

    这个是用户实际在 Qdrant 里有的资产, tag 字段全 (Hue/Mat/Tone/Complexity ...).
    """
    return copy.deepcopy(get_baseline()["rich_payload"])
