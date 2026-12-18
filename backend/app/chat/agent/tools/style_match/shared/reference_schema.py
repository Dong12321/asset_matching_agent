"""A3 参考图结构化结果、标准化和跨阶段文本协议。

该模块不调用模型，保证 State 0、Stage 1 和 Stage 1.5 使用同一套字段和值域。
"""
from __future__ import annotations

import json
import re
from typing import Any

from app.config import settings


SCHEMA_VERSION = "A3-v1"
REFERENCE_CONTEXT_PREFIX = "[参考图结构化特征]"

ALLOWED_STYLES = (
    "奶油风", "现代简约风", "法式中古风", "轻奢风", "北欧风",
    "原木风", "新中式风", "极简风", "侘寂风", "工业风",
)
ALLOWED_COLORS = (
    "White_Cream", "Beige_Taupe", "Brown", "Grey", "Blue", "Green",
    "Yellow_Orange", "Pink_Purple", "Red_Burgundy", "Black", "Metallic",
    "Transparent", "Neutral", "White",
)
ALLOWED_MATERIALS = (
    "Wood", "Metal", "Stone", "Glass_Acrylic", "Leather", "Fabric",
    "Plastic", "Rattan", "Coating_Base", "Ceramic", "Other",
)

# 视觉模型给出的核心品类与当前房间资产库的可替代等价类。
# 顺序代表优先级；只在标准品类本身不存在时使用。
REFERENCE_CATEGORY_COMPATIBILITY = {
    "storage_cabinet": ("book_cabinet", "wardrobe", "nightstand"),
    "table": ("desk", "tea_table", "dinning_table"),
}

_STYLE_ALIASES = {
    "奶油": "奶油风", "现代": "现代简约风", "现代简约": "现代简约风",
    "简约": "现代简约风", "法式中古": "法式中古风", "中古": "法式中古风",
    "轻奢": "轻奢风", "北欧": "北欧风", "原木": "原木风",
    "新中式": "新中式风", "中式": "新中式风", "极简": "极简风",
    "侘寂": "侘寂风", "工业": "工业风",
}

_COLOR_ALIASES = {
    "奶油白": "White_Cream", "奶白": "White_Cream", "米白": "White_Cream",
    "cream": "White_Cream", "white_cream": "White_Cream",
    "米色": "Beige_Taupe", "米灰": "Beige_Taupe", "卡其": "Beige_Taupe",
    "beige": "Beige_Taupe", "taupe": "Beige_Taupe",
    "棕": "Brown", "褐": "Brown", "brown": "Brown", "木色": "Brown",
    "灰": "Grey", "grey": "Grey", "gray": "Grey",
    "蓝": "Blue", "blue": "Blue", "绿": "Green", "green": "Green",
    "黄": "Yellow_Orange", "橙": "Yellow_Orange", "yellow": "Yellow_Orange",
    "orange": "Yellow_Orange", "粉": "Pink_Purple", "紫": "Pink_Purple",
    "pink": "Pink_Purple", "purple": "Pink_Purple", "红": "Red_Burgundy",
    "酒红": "Red_Burgundy", "red": "Red_Burgundy", "burgundy": "Red_Burgundy",
    "黑": "Black", "black": "Black", "金属色": "Metallic", "金色": "Metallic",
    "银色": "Metallic", "metallic": "Metallic", "透明": "Transparent",
    "transparent": "Transparent", "中性色": "Neutral", "neutral": "Neutral",
    "纯白": "White", "white": "White",
}

_MATERIAL_ALIASES = {
    "木": "Wood", "木质": "Wood", "原木": "Wood", "wood": "Wood",
    "金属": "Metal", "metal": "Metal", "不锈钢": "Metal",
    "石": "Stone", "石材": "Stone", "大理石": "Stone", "stone": "Stone",
    "玻璃": "Glass_Acrylic", "亚克力": "Glass_Acrylic", "glass": "Glass_Acrylic",
    "皮": "Leather", "皮革": "Leather", "真皮": "Leather", "leather": "Leather",
    "布": "Fabric", "布艺": "Fabric", "织物": "Fabric", "fabric": "Fabric",
    "塑料": "Plastic", "plastic": "Plastic", "藤": "Rattan", "藤编": "Rattan",
    "rattan": "Rattan", "涂层": "Coating_Base", "烤漆": "Coating_Base",
    "陶瓷": "Ceramic", "ceramic": "Ceramic",
}

_CATEGORY_ALIASES = {
    "sofa": "sofa", "沙发": "sofa", "couch": "sofa",
    "多人沙发": "sofa", "单人沙发": "separate_sofa", "沙发背景墙": "sofas_backgroundwall",
    "bed": "bed", "床": "bed",
    "carpet": "carpet", "rug": "carpet", "地毯": "carpet",
    "dining_table": "dinning_table", "dinning_table": "dinning_table", "餐桌": "dinning_table",
    "coffee_table": "tea_table", "tea_table": "tea_table", "茶几": "tea_table", "边几": "tea_table",
    "chair": "chair", "椅子": "chair", "座椅": "chair", "餐椅": "chair",
    "玄关柜": "entrance_cabinet",
    "nightstand": "nightstand", "床头柜": "nightstand",
    "desk": "desk", "书桌": "desk", "办公桌": "desk",
    "cabinet": "storage_cabinet", "storage_cabinet": "storage_cabinet", "储物柜": "storage_cabinet",
    "bookshelf": "book_cabinet", "book_cabinet": "book_cabinet", "书柜": "book_cabinet",
    "wardrobe": "wardrobe", "衣柜": "wardrobe",
    "浴室柜": "卫浴/浴室柜", "洗手台": "卫浴/浴室柜", "bath_vanity": "卫浴/浴室柜",
    "马桶": "卫浴/马桶", "马桶套组": "卫浴/马桶套组", "浴缸": "卫浴/浴缸",
    "淋浴房": "卫浴/淋浴房", "淋浴房地垫": "卫浴/淋浴房地垫",
    "lighting": "lighting", "light": "lighting", "灯": "lighting", "灯具": "lighting",
    "curtain": "curtain", "窗帘": "curtain",
    "tv": "tv", "电视": "tv",
    # 独立桌类在当前资产库中优先落到 desk；餐桌/茶几有更长别名，会先命中。
    "table": "desk", "桌子": "desk",
}

_ROOM_ALIASES = {
    "livingroom": "livingroom", "living_room": "livingroom", "客厅": "livingroom",
    "bedroom": "bedroom", "卧室": "bedroom", "主卧": "bedroom",
    "diningroom": "diningroom", "dining_room": "diningroom", "餐厅": "diningroom",
    "study": "study", "office": "study", "书房": "study",
    "kitchen": "kitchen", "厨房": "kitchen",
    "bathroom": "bathroom", "浴室": "bathroom", "卫生间": "bathroom",
    "unknown": "unknown", "不确定": "unknown", "": "unknown",
}


def _clean_text(value: Any, max_len: int = 300) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()[:max_len]


def _as_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [_clean_text(item, 80) for item in value if _clean_text(item, 80)]
    text = _clean_text(value, 200)
    if not text:
        return []
    return [part.strip() for part in re.split(r"[,，、/;；|]", text) if part.strip()]


def _normalise_one(value: Any, allowed: tuple[str, ...], aliases: dict[str, str]) -> str:
    text = _clean_text(value, 80)
    if not text:
        return ""
    if text in allowed:
        return text
    low = text.lower().replace("-", "_").strip()
    for canonical in allowed:
        if low == canonical.lower():
            return canonical
    if low in aliases:
        return aliases[low]
    # 长文本中优先匹配更长别名，避免“奶油白”先被“白”截获。
    for alias in sorted(aliases, key=len, reverse=True):
        if alias.lower() in low:
            return aliases[alias]
    return ""


def _normalise_many(value: Any, allowed: tuple[str, ...], aliases: dict[str, str], limit: int = 3) -> tuple[list[str], list[str]]:
    output: list[str] = []
    unknown: list[str] = []
    for item in _as_list(value):
        normalised = _normalise_one(item, allowed, aliases)
        if normalised and normalised not in output:
            output.append(normalised)
        elif not normalised:
            unknown.append(item)
    return output[:limit], unknown[:5]


def normalise_reference_understanding(
    raw: dict[str, Any] | None,
    *,
    error_code: str = "",
    error_message: str = "",
) -> dict[str, Any]:
    """把任意模型JSON规范成稳定的 A3-v1 结构。"""
    raw = raw if isinstance(raw, dict) else {}
    warnings: list[str] = []

    furniture_type = _normalise_one(
        raw.get("furniture_type") or raw.get("core_category"),
        tuple(dict.fromkeys(_CATEGORY_ALIASES.values())),
        _CATEGORY_ALIASES,
    )
    raw_room = _clean_text(raw.get("room_guess"), 80).lower()
    room_guess = _ROOM_ALIASES.get(raw_room, "unknown")
    if raw_room and room_guess == "unknown" and raw_room != "unknown":
        warnings.append(f"unrecognised_room:{raw_room}")

    style = _normalise_one(raw.get("style"), ALLOWED_STYLES, _STYLE_ALIASES)
    colors, unknown_colors = _normalise_many(
        raw.get("dominant_colors"), ALLOWED_COLORS, _COLOR_ALIASES, limit=3
    )
    materials, unknown_materials = _normalise_many(
        raw.get("dominant_materials"), ALLOWED_MATERIALS, _MATERIAL_ALIASES, limit=3
    )
    if unknown_colors:
        warnings.append("unrecognised_colors:" + ",".join(unknown_colors))
    if unknown_materials:
        warnings.append("unrecognised_materials:" + ",".join(unknown_materials))

    shape_keywords = _as_list(raw.get("shape_keywords") or raw.get("form_features"))[:5]
    atmosphere = _as_list(raw.get("atmosphere"))[:5]
    description = _clean_text(raw.get("description"), 500)

    signal_count = sum(bool(v) for v in (furniture_type, style, colors, materials, shape_keywords, atmosphere))
    raw_confidence = raw.get("confidence")
    try:
        confidence = max(0.0, min(1.0, float(raw_confidence)))
    except (TypeError, ValueError):
        confidence = 0.75 if signal_count >= 4 else (0.55 if signal_count >= 2 else 0.0)

    if error_code:
        status = "failed"
        confidence = 0.0
    elif signal_count == 0 or confidence < 0.2:
        status = "failed"
        error_code = error_code or "no_usable_features"
    elif confidence < 0.55 or signal_count < 2:
        status = "partial"
        warnings.append("low_confidence_or_sparse_features")
    else:
        status = "success"

    return {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "confidence": round(confidence, 3),
        "furniture_type": furniture_type,
        "room_guess": room_guess,
        "style": style,
        "dominant_colors": colors,
        "dominant_materials": materials,
        "shape_keywords": shape_keywords,
        "atmosphere": atmosphere,
        "description": description,
        "warnings": list(dict.fromkeys(warnings)),
        "error_code": error_code,
        "error_message": _clean_text(error_message, 200),
    }


def is_usable_reference(understanding: dict[str, Any] | None) -> bool:
    return bool(
        isinstance(understanding, dict)
        and understanding.get("status") in {"success", "partial"}
        and any(
            understanding.get(field)
            for field in (
                "furniture_type", "style", "dominant_colors", "dominant_materials",
                "shape_keywords", "atmosphere",
            )
        )
    )


def has_reference_retrieval_features(understanding: dict[str, Any] | None) -> bool:
    """是否包含足以驱动向量检索/标签过滤的视觉特征。

    只有品类或房间猜测不能说明“要搭成什么样”，因此不应直接修改场景。
    """
    return bool(
        is_usable_reference(understanding)
        and any(
            understanding.get(field)
            for field in (
                "style", "dominant_colors", "dominant_materials",
                "shape_keywords", "atmosphere",
            )
        )
    )


def format_reference_context(understanding: dict[str, Any]) -> str:
    """生成可被后续阶段无损解析的单行JSON协议，绝不只依赖自由描述。"""
    if not is_usable_reference(understanding):
        return ""
    payload = {
        key: understanding.get(key)
        for key in (
            "schema_version", "confidence", "furniture_type", "room_guess", "style",
            "dominant_colors", "dominant_materials", "shape_keywords", "atmosphere",
            "description",
        )
    }
    return f"{REFERENCE_CONTEXT_PREFIX} {json.dumps(payload, ensure_ascii=False, separators=(',', ':'))}"


def parse_reference_context(text: str) -> dict[str, Any] | None:
    """从拼接后的用户query中读回参考图JSON，解析失败返回None。"""
    if not text or REFERENCE_CONTEXT_PREFIX not in text:
        return None
    tail = text.split(REFERENCE_CONTEXT_PREFIX, 1)[1].lstrip()
    try:
        payload, _ = json.JSONDecoder().raw_decode(tail)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None
    normalised = normalise_reference_understanding(payload)
    return normalised if is_usable_reference(normalised) else None


def strip_reference_context(text: str) -> str:
    """仅保留用户原始文字，用于判断文字约束是否覆盖参考图。"""
    if not text or REFERENCE_CONTEXT_PREFIX not in text:
        return text or ""
    return text.split(REFERENCE_CONTEXT_PREFIX, 1)[0].strip()


def text_has_explicit_furniture(text: str) -> bool:
    return bool(explicit_furniture_mentions(text))


def explicit_furniture_mentions(text: str) -> list[tuple[int, str]]:
    """返回用户文字中明确点名的家具及其起始位置，长别名优先。"""
    low = (text or "").lower()
    matches: list[tuple[int, int, str]] = []
    aliases = _CATEGORY_ALIASES
    if settings.LOCAL_DEMO:
        aliases = {**aliases, "电视墙": "tv", "电视背景墙": "tv", "边几": "local_side_table",
                   "餐边柜": "dinning_board", "吊灯": "lighting"}
    for alias in sorted(aliases, key=len, reverse=True):
        token = alias.lower()
        pattern = re.escape(token)
        if token.replace("_", "").isalnum():
            pattern = rf"(?<![a-z0-9_]){pattern}(?![a-z0-9_])"
        for match in re.finditer(pattern, low):
            matches.append((match.start(), match.end(), aliases[alias]))

    selected: list[tuple[int, int, str]] = []
    for start, end, category in sorted(matches, key=lambda item: (item[0], -(item[1] - item[0]))):
        if any(start < used_end and end > used_start for used_start, used_end, _ in selected):
            continue
        selected.append((start, end, category))
    if settings.LOCAL_DEMO:
        for match in re.finditer("餐桌椅", low):
            selected.append((match.start() + 2, match.end(), "chair"))
    return [(start, category) for start, _, category in sorted(selected)]


def text_dimension_overrides(text: str) -> set[str]:
    """识别用户文字中显式给出的风格/颜色/材质维度。"""
    low = (text or "").lower()
    fields: set[str] = set()
    if any(style in text for style in ALLOWED_STYLES) or any(alias in low for alias in _STYLE_ALIASES):
        fields.add("styleList")
    if any(color.lower() in low for color in ALLOWED_COLORS) or any(alias in low for alias in _COLOR_ALIASES):
        fields.add("Hue_category_dominant")
    if any(material.lower() in low for material in ALLOWED_MATERIALS) or any(alias in low for alias in _MATERIAL_ALIASES):
        fields.add("Mat_category_dominant")
    return fields
