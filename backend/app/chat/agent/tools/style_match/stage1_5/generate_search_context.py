"""★ Stage 1.5: 为每个 AssetTask 生成搜索上下文.

输入: 用户 query + AssetTask(category/original_category/room_id)
输出: 填充后的 AssetTask(search_query / search_tags / search_description)

约束:
  - search_description 必须是英文
  - search_tags 最多 3 个维度
  - 并发 20
"""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field

from app.chat.agent.llm import agent_llm
from app.config import settings

from ..shared.models import AssetTask
from ..shared.reference_schema import (
    parse_reference_context,
    strip_reference_context,
    text_dimension_overrides,
)

logger = logging.getLogger(__name__)

_LLM_SEMAPHORE = asyncio.Semaphore(20)

# 可选的检索维度及允许值(与 Qdrant payload / 打标字段对齐)
# 允许值来自 assets_payload_export.jsonl 实际统计 + 打标提示词
_AVAILABLE_SEARCH_FIELDS = {
    "styleList": ["奶油风", "现代简约风", "法式中古风", "轻奢风", "北欧风", "原木风", "新中式风", "极简风", "侘寂风", "工业风"],
    "Hue_category_dominant": ["White_Cream", "Beige_Taupe", "Brown", "Grey", "Blue", "Green", "Yellow_Orange", "Pink_Purple", "Red_Burgundy", "Black", "Metallic", "Transparent", "Neutral", "White"],
    "Mat_category_dominant": ["Wood", "Metal", "Stone", "Glass_Acrylic", "Leather", "Fabric", "Plastic", "Rattan", "Coating_Base", "Ceramic", "Other"],
    "Mat_Tactility": ["Smooth_Sleek", "Rough_Raw", "Soft_Plush", "Hard_Cold"],
    "Surface_Pattern": ["Solid", "Texture_Only", "Geometric", "Organic", "Fluted", "Striped", "Checkered", "Marbled", "Gradient", "Mixed", "Repetitive_Grid"],
    "Line_Style": ["Rectilinear", "Curvilinear", "Biomorphic"],
    "Corner_Type": ["Sharp", "Rounded", "Soft_Wrapped"],
    "Form_Support": ["Grounded", "Leggy", "Cantilever", "Pedestal"],
    "Visual_Mass": ["Airy_Slim", "Standard", "Chubby_Block", "Monolithic"],
    "Facade_Visibility": ["Solid_Concealed", "Glass_Display", "Open_Shelving", "Mixed"],
    "Panel_Style": ["Flat_Smooth", "Molded_Framed", "Slatted_Fluted", "Reeded", "Fluted"],
    "Handle_Style": ["Handleless", "Minimal_Pull", "Ornate_Hardware", "Integrated_Recessed"],
    "Light_Interaction": ["Opaque", "Translucent", "Reflective", "Emissive"],
    "Artistic_Form": ["Geometric_Strict", "Fluid_Organic", "Cultural_Vintage", "Natural_Raw", "Biomorphic"],
    "Application_Area": ["Wall", "Floor", "Ceiling", "Door_Window", "Partition"],
    "Texture_Scale": ["Seamless_Fine", "Large_Vein", "Repetitive_Grid"],
    "Spatial_Effect": ["Expanding", "Enclosing", "Neutral"],
}

# 字段优先级: 严格限制最多 3 个, 优先 style + 颜色 + 材质
_FIELD_PRIORITY = ["styleList", "Hue_category_dominant", "Mat_category_dominant"]

# 只有当前句明确要求承接上下文时才继承历史风格，避免普通新需求被旧风格污染。
_STYLE_REFERENCE_CUES = (
    "刚才", "上次", "之前", "前面", "那个风格", "这种风格",
    "同样风格", "照着", "照刚才", "沿用", "保持风格", "也跟上",
    "它", "它们", "那里", "那边",
)

# 用户明确表达空间/体量要求时，这些字段应优先于模型习惯补出的泛化风格标签。
_SPATIAL_TAG_HINTS: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("拥挤", "显宽敞", "更宽敞", "不压空间", "空间显大", "空间更大", "通透"),
     "Spatial_Effect", "Expanding"),
    (("轻盈", "轻薄", "不厚重", "别太厚重", "不要太厚重", "减少厚重"),
     "Visual_Mass", "Airy_Slim"),
    (("细腿", "高脚", "离地"), "Form_Support", "Leggy"),
    (("悬浮", "悬挑"), "Form_Support", "Cantilever"),
)

_ATMOSPHERE_TAG_HINTS: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (("安静", "沉稳", "别太跳", "不张扬", "低调"), "Hue_category_dominant", "Neutral"),
    (("安静", "沉稳", "别太跳", "不张扬", "低调"), "Surface_Pattern", "Solid"),
    (("颜色别太深", "别太深", "浅一点", "浅色"), "Hue_category_dominant", "Beige_Taupe"),
    (("柔和", "温和"), "Corner_Type", "Rounded"),
)


@dataclass
class SearchContext:
    search_query: str = ""
    search_tags: dict[str, str] = field(default_factory=dict)
    search_description: str = ""


def _explicit_style(text: str) -> str | None:
    """返回文本里最后出现的合法风格，后出现的表达视为更接近当前意图。"""
    if settings.LOCAL_DEMO:
        for alias in ("奶柔风", "更奶油一点", "奶油感"):
            text = text.replace(alias, "奶油风")
        for alias in ("侘寂感",):
            text = text.replace(alias, "侘寂风")
    matches = [
        (text.rfind(style), style)
        for style in _AVAILABLE_SEARCH_FIELDS["styleList"]
        if style in text
    ]
    return max(matches, default=(-1, None))[1]


def _find_inherited_style(
    user_query: str,
    prior_user_turns: list[str] | None,
) -> tuple[str | None, str]:
    """解析“刚才那个风格”等引用，返回继承风格及其来源句。"""
    # 参考图JSON中的style不是用户显式输入，不能阻断“刚才那个风格”的判断。
    query = strip_reference_context(user_query).strip()
    if _explicit_style(query) or not any(cue in query for cue in _STYLE_REFERENCE_CUES):
        return None, ""

    skipped_current = False
    for turn in prior_user_turns or []:
        text = (turn or "").strip()
        if not text:
            continue
        # 生产链路的消息查询可能包含刚保存的当前句，只跳过第一条相同项。
        if not skipped_current and text == query:
            skipped_current = True
            continue
        style = _explicit_style(text)
        if style:
            return style, text
    return None, ""


def _apply_semantic_hints(
    ctx: SearchContext,
    task: AssetTask,
    user_query: str,
    inherited_style: str | None,
) -> SearchContext:
    """对用户文字和参考图的明确语义做可复现的标签约束。

    优先级：用户文字/多轮指代 > 参考图结构字段 > LLM自由生成。
    """
    explicit_hints: dict[str, str] = {}
    user_text = strip_reference_context(user_query)
    current_style = _explicit_style(user_text)
    if current_style or inherited_style:
        explicit_hints["styleList"] = current_style or inherited_style
    if settings.LOCAL_DEMO:
        for phrase, field, value in (
            ("蓝色", "Hue_category_dominant", "Blue"),
            ("绿色", "Hue_category_dominant", "Green"),
            ("木质", "Mat_category_dominant", "Wood"),
            ("布艺", "Mat_category_dominant", "Fabric"),
        ):
            if phrase in user_text:
                explicit_hints[field] = value

    for cues, field_name, field_value in _SPATIAL_TAG_HINTS:
        if any(cue in user_text for cue in cues):
            explicit_hints[field_name] = field_value
    for cues, field_name, field_value in _ATMOSPHERE_TAG_HINTS:
        if any(cue in user_text for cue in cues):
            explicit_hints[field_name] = field_value

    reference = parse_reference_context(user_query)
    overrides = text_dimension_overrides(user_text)
    reference_hints: dict[str, str] = {}
    if reference:
        if reference.get("style") and "styleList" not in overrides and not inherited_style:
            reference_hints["styleList"] = str(reference["style"])
        colors = reference.get("dominant_colors") or []
        if colors and "Hue_category_dominant" not in overrides:
            reference_hints["Hue_category_dominant"] = str(colors[0])
        materials = reference.get("dominant_materials") or []
        if materials and "Mat_category_dominant" not in overrides:
            reference_hints["Mat_category_dominant"] = str(materials[0])

    if not explicit_hints and not reference_hints:
        return ctx

    # 用户显式语义优先，其次参考图，再保留LLM标签，总数不超过3。
    merged = dict(explicit_hints)
    for key, value in reference_hints.items():
        if key not in merged and len(merged) < 3:
            merged[key] = value
    for key, value in ctx.search_tags.items():
        if (
            key == "styleList"
            and explicit_hints
            and "styleList" not in explicit_hints
            and "styleList" not in reference_hints
        ):
            continue
        if key not in merged and len(merged) < 3:
            merged[key] = value
    ctx.search_tags = dict(list(merged.items())[:3])

    if (
        explicit_hints
        and "styleList" not in explicit_hints
        and "styleList" not in reference_hints
    ):
        for style in _AVAILABLE_SEARCH_FIELDS["styleList"]:
            ctx.search_query = ctx.search_query.replace(style, "")
        ctx.search_query = " ".join(ctx.search_query.split()).strip("，, ")

    if inherited_style:
        query = ctx.search_query
        for style in _AVAILABLE_SEARCH_FIELDS["styleList"]:
            if style != inherited_style:
                query = query.replace(style, inherited_style)
        if inherited_style not in query:
            query = f"{inherited_style}{task.category} {query}".strip()
        ctx.search_query = query

    # 确保参考图关键特征不仅进入payload filter，也进入向量检索短句。
    if reference_hints:
        additions = [str(value) for value in reference_hints.values() if str(value) not in ctx.search_query]
        if additions:
            ctx.search_query = f"{' '.join(additions)} {task.category} {ctx.search_query}".strip()

    return ctx


def _build_prompt(
    task: AssetTask,
    user_query: str,
    inherited_style: str | None = None,
    inherited_from: str = "",
) -> str:
    """构造生成搜索上下文的 prompt."""
    fields_text = json.dumps(_AVAILABLE_SEARCH_FIELDS, ensure_ascii=False, indent=2)
    priority_text = ", ".join(_FIELD_PRIORITY)

    inherited_block = (
        f"- 当前句引用了历史风格，必须继承 `{inherited_style}`。\n"
        f"- 风格来源句：{inherited_from}\n"
        f"- 不得擅自改成其他风格。"
        if inherited_style
        else "- 当前句没有需要继承的明确历史风格，以当前需求为准。"
    )

    return f"""你是一位家居资产检索专家. 请为【当前待替换资产】生成它应该被替换成的目标样子的搜索上下文.

## 最高优先级约束 (必须遵守)
- **当前资产类别 (Qdrant category): {task.category}**
- **用户 query 只是为了给这个 {task.category} 资产指定风格/要求, 不是让你为 query 里提到的其它资产生成描述.**
- **你的所有输出必须严格围绕 {task.category} 这一类资产展开.**

例如:
- 如果 query 说"把餐厅灯换成法式中古风", 但当前资产类别是 sofa, 你必须描述一张"法式中古风沙发", 而不是灯具.
- 如果 query 说"卧室床要奶油风", 但当前资产类别是 nightstand, 你必须描述一个"奶油风床头柜", 而不是床.

## 用户原始需求 (仅作为风格参考)
{user_query}

## 多轮语义上下文
{inherited_block}

## 待替换资产信息
- 资产类别: {task.category}
- 原始类别: {task.original_category}
- 所在房间: {task.room_id}

## 可用检索维度 (必须从以下字段中选择, 值也必须在对应枚举中)
{fields_text}

## 输出要求 (纯 JSON, 不要 Markdown)
{{
  "search_query": "用于向量检索的短句, 中文, 围绕 {task.category} 的风格和特征, 20字以内",
  "search_tags": {{
    "styleList": "奶油风",
    "Hue_category_dominant": "White_Cream",
    "Mat_category_dominant": "Fabric"
  }},
  "search_description": "英文, 100~200词, 用于生成embedding. 描述当前这个 {task.category} 在指定风格下的视觉特征、材质、形态和氛围. 不要出现'适合搭配'、'放在客厅'等上下文关联语句."
}}

注意: search_tags 是 Qdrant 的精准 payload 过滤条件. 维度越多, 能同时满足的资产越少, 空召回概率越高. 因此请严格控制数量.

## 约束
1. **输出必须只针对当前资产类别 {task.category}, 严禁为 query 中提到的其它资产类别生成描述.**
2. **search_tags 最多 3 个维度**。一般优先选择: {priority_text}；但用户明确说“轻盈/不厚重/不拥挤/显宽敞/不压空间”时，必须优先输出 Visual_Mass、Form_Support 或 Spatial_Effect，不得用无关的默认风格标签挤占位置
3. 只选择用户需求中明确提到的维度; 没有明确提到的不要硬填, tags 数量可以少于 3 个
4. search_description 必须是英文
5. 所有字段值必须来自上面的枚举列表
6. 如果用户需求无法映射到任何维度, search_tags 可以为空
"""


def _parse_response(content: str) -> SearchContext:
    """解析 LLM 返回的 JSON."""
    text = content.strip()
    text = text.replace("```json", "").replace("```", "").strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        # 尝试提取 JSON 对象
        import re
        match = re.search(r"\{[\\s\\S]*\}", text, re.DOTALL)
        if not match:
            raise ValueError(f"无法解析 JSON: {text[:200]}")
        data = json.loads(match.group(0))

    tags = data.get("search_tags", {})
    if not isinstance(tags, dict):
        tags = {}

    # 过滤掉不在允许值中的 tag
    validated_tags: dict[str, str] = {}
    for k, v in tags.items():
        allowed = _AVAILABLE_SEARCH_FIELDS.get(k)
        if allowed is None:
            continue
        if str(v) not in allowed:
            continue
        validated_tags[k] = str(v)

    # 最多 3 个
    validated_tags = dict(list(validated_tags.items())[:3])

    return SearchContext(
        search_query=str(data.get("search_query", "")),
        search_tags=validated_tags,
        search_description=str(data.get("search_description", "")),
    )


async def _generate_one(
    task: AssetTask,
    user_query: str,
    inherited_style: str | None = None,
    inherited_from: str = "",
) -> SearchContext:
    """单个 task 调用 LLM 生成搜索上下文."""
    if settings.LOCAL_DEMO and not settings.VL_API_KEY:
        text = strip_reference_context(user_query)
        tags = {}
        if "奶油" in text and not _explicit_style(text):
            tags = {"styleList": "奶油风", "Hue_category_dominant": "White_Cream"}
        return SearchContext(search_query=f"{text} {task.category}", search_tags=tags)
    async with _LLM_SEMAPHORE:
        prompt_text = _build_prompt(task, user_query, inherited_style, inherited_from)
        response = await agent_llm.async_client.chat.completions.create(
            model=agent_llm.model,
            messages=[
                {"role": "system", "content": "你是一个专业的家居资产检索助手, 只输出合法 JSON."},
                {"role": "user", "content": prompt_text},
            ],
            temperature=0.3,
            max_tokens=512,
        )
        content = response.choices[0].message.content or ""
        return _parse_response(content)


async def generate_search_contexts(
    tasks: list[AssetTask],
    user_query: str,
    prior_user_turns: list[str] | None = None,
    *,
    local_rules: bool = False,
) -> list[AssetTask]:
    """为所有 AssetTask 并发生成搜索上下文.

    Args:
        tasks: Stage 1 输出的 AssetTask 列表
        user_query: 用户原始 query (已包含 State 0 参考图描述)
        prior_user_turns: 最近用户提问 (新→旧)，仅在当前句明确引用历史时继承风格

    Returns:
        填充好 search_query / search_tags / search_description 的 task 列表
    """
    if not tasks:
        return []

    inherited_style, inherited_from = _find_inherited_style(user_query, prior_user_turns)
    if settings.LOCAL_DEMO and local_rules:
        contexts = [SearchContext(search_query=f"{strip_reference_context(user_query)} {task.category}".strip())
                    for task in tasks]
    else:
        coros = [_generate_one(t, user_query, inherited_style, inherited_from) for t in tasks]
        contexts = await asyncio.gather(*coros, return_exceptions=True)

    for task, ctx in zip(tasks, contexts):
        if isinstance(ctx, Exception):
            logger.warning(f"生成搜索上下文失败 (category={task.category}): {ctx}")
            # 即使LLM失败，仍保留确定性的参考图/空间/历史风格约束。
            ctx = SearchContext(
                search_query=f"{strip_reference_context(user_query)} {task.category}".strip(),
                search_tags={},
                search_description="",
            )

        ctx = _apply_semantic_hints(ctx, task, user_query, inherited_style)
        task.search_query = ctx.search_query or f"{user_query} {task.category}".strip()
        task.search_tags = ctx.search_tags
        task.search_description = ctx.search_description

    return tasks
