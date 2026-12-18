"""State 0：参考图视觉理解。

每张图只调用一次VL模型；返回值始终是 reference_schema.A3-v1 结构，失败也可追溯。
"""
from __future__ import annotations

import asyncio
import base64
import io
import re
from typing import Any

from PIL import Image

from app.chat.agent.llm import agent_llm
from app.chat.agent.tools.style_match.shared.llm_client import extract_json
from app.chat.agent.tools.style_match.shared.reference_schema import (
    ALLOWED_COLORS,
    ALLOWED_MATERIALS,
    ALLOWED_STYLES,
    format_reference_context,
    is_usable_reference,
    normalise_reference_understanding,
)


_MAX_IMAGE_DIMENSION = 1024
_JPEG_QUALITY = 85
_MAX_REFERENCE_IMAGES = 3


_UNDERSTAND_PROMPT = f"""你是一位家居视觉理解专家。分析参考图片，并输出可直接用于资产检索的结构化特征。

优先识别画面中最核心、最显眼的一件可替换家具；如果是整体空间图，也要给出最核心家具和整体风格特征。

严格输出JSON，不要Markdown或额外文字：
{{
  "furniture_type": "核心资产类别，如 sofa/bed/carpet/dining_table/coffee_table/chair/nightstand/desk/cabinet/bookshelf/wardrobe/lighting/curtain/bath_vanity（浴室柜）；无法判断用空字符串",
  "room_guess": "livingroom/bedroom/diningroom/study/kitchen/bathroom/unknown",
  "style": "必须从 {list(ALLOWED_STYLES)} 选择一个；无法判断用空字符串",
  "dominant_colors": "数组，必须从 {list(ALLOWED_COLORS)} 选择，最多3个",
  "dominant_materials": "数组，必须从 {list(ALLOWED_MATERIALS)} 选择，最多3个",
  "shape_keywords": ["造型关键词，最多5个，如 rounded/rectilinear/leggy/low_profile"],
  "atmosphere": ["氛围关键词，最多5个，如 warm/calm/natural"],
  "confidence": "0到1的小数，表示上述视觉判断的总体置信度",
  "description": "中文80到150字，客观描述核心资产、风格、颜色、材质、造型和氛围"
}}

不要根据常识补全图片中不可见的信息；不确定字段留空并降低confidence。
"""


def _compress_image_data_url(
    data_url: str,
    max_dim: int = _MAX_IMAGE_DIMENSION,
    quality: int = _JPEG_QUALITY,
) -> str:
    if not data_url.startswith("data:"):
        return data_url
    match = re.match(r"data:([^;]+);base64,(.*)", data_url, re.DOTALL)
    if not match:
        return data_url
    try:
        raw = base64.b64decode(match.group(2), validate=True)
        img = Image.open(io.BytesIO(raw))
        img.load()
    except Exception:
        return data_url

    if img.mode not in ("RGB", "L"):
        # 透明图以白底合成，避免直接转RGB得到黑色背景干扰主色判断。
        if "A" in img.getbands():
            rgba = img.convert("RGBA")
            background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            background.alpha_composite(rgba)
            img = background.convert("RGB")
        else:
            img = img.convert("RGB")
    elif img.mode == "L":
        img = img.convert("RGB")

    w, h = img.size
    if max(w, h) > max_dim:
        ratio = max_dim / max(w, h)
        img = img.resize((max(1, int(w * ratio)), max(1, int(h * ratio))), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=True)
    compressed = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{compressed}"


def _extract_image_url(reference_image: dict[str, Any]) -> str:
    image_url = reference_image.get("image_url") if isinstance(reference_image, dict) else None
    if isinstance(image_url, dict):
        return str(image_url.get("url", ""))
    if isinstance(image_url, str):
        return image_url
    return ""


def _build_multimodal_content(reference_image: dict[str, Any]) -> list[dict[str, Any]]:
    url = _extract_image_url(reference_image)
    if url.startswith("data:"):
        url = _compress_image_data_url(url)
    return [
        {"type": "text", "text": _UNDERSTAND_PROMPT},
        {"type": "image_url", "image_url": {"url": url}},
    ]


async def understand_reference_image(reference_image: dict[str, Any]) -> dict[str, Any]:
    """理解单张参考图；任何失败均返回带 error_code 的标准结构。"""
    if not reference_image or not _extract_image_url(reference_image):
        return normalise_reference_understanding(
            None, error_code="missing_image_url", error_message="参考图缺少可读取的URL"
        )
    try:
        response = await agent_llm.async_client.chat.completions.create(
            model=agent_llm.model,
            messages=[
                {"role": "system", "content": "你是家居视觉理解专家，只输出合法JSON。"},
                {"role": "user", "content": _build_multimodal_content(reference_image)},
            ],
            temperature=0.1,
            max_tokens=700,
            timeout=75.0,
        )
        content = response.choices[0].message.content or ""
        parsed = extract_json(content)
        if not isinstance(parsed, dict):
            return normalise_reference_understanding(
                None, error_code="invalid_model_json", error_message="视觉模型未返回合法JSON"
            )
        return normalise_reference_understanding(parsed)
    except Exception as exc:
        return normalise_reference_understanding(
            None,
            error_code="vision_model_error",
            error_message=f"{type(exc).__name__}: {exc}",
        )


def merge_reference_understandings(items: list[dict[str, Any]]) -> dict[str, Any]:
    """合并最多3张图：第一张可用图提供核心品类，多图特征按顺序去重。"""
    usable = [item for item in items if is_usable_reference(item)]
    if not usable:
        errors = [item.get("error_code", "unknown") for item in items if isinstance(item, dict)]
        return normalise_reference_understanding(
            None,
            error_code="all_reference_images_failed",
            error_message=",".join(errors) or "没有可用参考图",
        )

    primary = usable[0]
    merged_raw: dict[str, Any] = {
        "furniture_type": primary.get("furniture_type", ""),
        "room_guess": primary.get("room_guess", "unknown"),
        "style": primary.get("style", ""),
        "dominant_colors": [],
        "dominant_materials": [],
        "shape_keywords": [],
        "atmosphere": [],
        "confidence": sum(float(item.get("confidence", 0)) for item in usable) / len(usable),
        "description": "；".join(item.get("description", "") for item in usable if item.get("description"))[:500],
    }
    for field in ("dominant_colors", "dominant_materials", "shape_keywords", "atmosphere"):
        values: list[str] = []
        for item in usable:
            for value in item.get(field, []) or []:
                if value not in values:
                    values.append(value)
        merged_raw[field] = values[:5]

    merged = normalise_reference_understanding(merged_raw)
    merged["image_count"] = len(items)
    merged["usable_image_count"] = len(usable)
    merged["items"] = items
    return merged


async def understand_reference_images(
    reference_images: list[dict[str, Any]],
) -> dict[str, Any]:
    selected = list(reference_images or [])[:_MAX_REFERENCE_IMAGES]
    if not selected:
        return normalise_reference_understanding(
            None, error_code="no_reference_images", error_message="未提供参考图"
        )
    items = await asyncio.gather(*(understand_reference_image(image) for image in selected))
    return merge_reference_understandings(list(items))


def format_reference_image_description(understanding: dict[str, Any]) -> str:
    """兼容旧调用名；现在返回无损、机器可解析的结构化上下文。"""
    return format_reference_context(understanding)
