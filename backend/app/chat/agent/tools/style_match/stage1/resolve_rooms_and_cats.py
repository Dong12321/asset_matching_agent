"""★ 卡点 1: resolve_rooms_and_cats (joint room + category resolver).

问题: 旧逻辑里 rooms 和 categories 走两个独立 LLM call, 互相不通信,
      "卧室换奶油风沙发" 这种 case LLM 选 room 时不知道 user 要换 sofa.

解决: 一个 LLM call 同时返回 (target_room_ids, target_categories),
      然后做严格 1:1 映射到 Qdrant 144 cat 集合.
      任何无法映射的 cat 显式进入 skipped_unknown_cats, 后续 Stage 跳过.

可测试要点:
- cn room hint 解析 (卧室 → bedroom_0)
- 严格 cat 映射 (struct cat → Qdrant cat, 没命中就跳过)
- LLM 失败 / LLM 编造 cat / LLM 返回 ["all"] 都有显式行为
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from ..shared.constants import (
    ALL_CATEGORIES,
    DEFAULT_ROOM_IDS,
    ROOM_CN_HINTS,
    STRUCT_CAT_TO_DB_CAT,
)
from ..shared.llm_client import llm_json, safe_print
from app.config import settings

from ..shared.models import ResolveResult, RoomCatMapping
from ..shared.reference_schema import (
    REFERENCE_CATEGORY_COMPATIBILITY,
    explicit_furniture_mentions,
    parse_reference_context,
    strip_reference_context,
    text_has_explicit_furniture,
)

logger = logging.getLogger(__name__)


# ===========================================================================
# 房间解析: 中文 hint + 后缀 (卧室1 → bedroom_0)
# ===========================================================================

def resolve_room_cn_to_id(
    cn_keyword: str,
    available_rooms: list[str],
    room_display_names: dict[str, list[str] | str] | None = None,
) -> str | None:
    """中文/拼音 hint → room id.

    算法:
      1) ROOM_CN_HINTS 拿到前缀列表 (e.g. "卧室" → ["bedroom", "master_bedroom", ...])
      2) 在 available_rooms 里找第一个以这个前缀开头的
      3) 后缀 (1/2/3) → idx (0/1/2), 取第 idx 个匹配
    """
    if not cn_keyword or not available_rooms:
        return None
    cn = cn_keyword.strip()
    generic_bedroom = cn in {"卧室", "卧式"}
    display_names: dict[str, list[str]] = {}
    for room_id, raw_names in (room_display_names or {}).items():
        values = raw_names if isinstance(raw_names, list) else [raw_names]
        display_names[room_id] = [
            str(name).strip() for name in values if str(name).strip()
        ]

    # 平台 room_id 只有 bedroom_0/1 等技术编号，真实语义在 viewport.name 中。
    # 先使用显示名定位，避免把“主卧”固定解释成可能实际为儿童房的 bedroom_0。
    exact_display_matches: list[str] = []
    if not generic_bedroom:
        for rid in available_rooms:
            for name in display_names.get(rid, []):
                if cn == name or cn in name or name in cn:
                    exact_display_matches.append(rid)
                    break
    if exact_display_matches:
        return exact_display_matches[0]

    def _ordinary_bedrooms() -> list[str]:
        candidates: list[tuple[int, int, str]] = []
        for order, rid in enumerate(available_rooms):
            names = display_names.get(rid, [])
            if not (rid.lower().startswith("bedroom") or any("卧室" in name for name in names)):
                continue
            if any(any(marker in name for marker in ("儿童", "小孩", "婴儿")) for name in names):
                continue
            number = 999
            for name in names:
                match = re.search(r"卧室\s*(\d+)", name)
                if match:
                    number = int(match.group(1))
                    break
            candidates.append((number, order, rid))
        return [rid for _, _, rid in sorted(candidates)]

    if generic_bedroom and display_names:
        ordinary = _ordinary_bedrooms()
        if ordinary:
            return "bedroom_0" if "bedroom_0" in ordinary else ordinary[0]
    if display_names and "主卧" in cn:
        ordinary = _ordinary_bedrooms()
        if ordinary:
            return ordinary[0]
    if display_names and "次卧" in cn:
        ordinary = _ordinary_bedrooms()
        if ordinary:
            return ordinary[1] if len(ordinary) > 1 else ordinary[0]
    # 1) hint 查前缀
    prefixes: list[str] = []
    for k, vs in ROOM_CN_HINTS.items():
        if k in cn:
            prefixes.extend(vs)
    if not prefixes:
        return None
    # 2) 在 available 里找匹配
    matched: list[str] = []
    for rid in available_rooms:
        rid_low = rid.lower()
        for p in prefixes:
            if rid_low.startswith(p.lower()):
                matched.append(rid)
                break
    if not matched:
        return None
    # 3) 后缀: 卧室1/2/3 (1-based, 符合口语习惯: "卧室1" = 第一个卧室 = idx 0)
    m = re.search(r"([一二三四五六七八九十\d])\s*$", cn)
    if m:
        ch = m.group(1)
        idx_map = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
        n = idx_map.get(ch, int(ch) if ch.isdigit() else 1)
        idx = n - 1  # 1-based → 0-based
        if 0 <= idx < len(matched):
            return matched[idx]
    return matched[0]


def resolve_rooms(
    target_room_ids: list[str],
    available_room_ids: list[str],
) -> list[str]:
    """Stage 1 之前先做的精确化: 把 user 提到的 room id 限定到当前 scene.

    - target_room_ids 里有: 保留
    - 模糊匹配 (e.g. user 说 "bedroom", 实际 scene 是 "bedroom_0"): 保留
    - 完全不在 available 的: 丢掉
    - target_room_ids 为空: 返 available 的所有 (整体搭配)
    """
    if not target_room_ids:
        return list(available_room_ids)
    if not available_room_ids:
        return []
    out: list[str] = []
    for tr in target_room_ids:
        tr_low = tr.lower()
        exact = next((room for room in available_room_ids if room.lower() == tr_low), None)
        if exact:
            out.append(exact)
            continue
        for ar in available_room_ids:
            ar_low = ar.lower()
            if ar_low == tr_low or ar_low.startswith(tr_low + "_") or tr_low.startswith(ar_low + "_"):
                out.append(ar)
                break
            # 模糊: bedroom_0 / Bedroom0
            base = re.sub(r"_\d+$", "", ar_low)
            if tr_low == base or tr_low.startswith(base):
                out.append(ar)
                break
    return list(dict.fromkeys(out))   # 去重保序


def _default_rooms(available_room_ids: list[str]) -> list[str]:
    """★ 默认搭配房间集: 限 3 个 (客厅/卧室/厨房), 与 available 取交集.

    业务约束: 用户不强调空间时, 一次性操作所有房间会很夸张,
              所以限定到默认渲染的 3 个房间 (DEFAULT_ROOM_IDS).
    防御: 如果交集为空 (这 3 个一个都不在 available), 才退化到全 available.
    """
    if not available_room_ids:
        return []
    intersected = [r for r in DEFAULT_ROOM_IDS if r in available_room_ids]
    if intersected:
        return intersected
    # 防御性兜底: 默认 3 个都不在, 走全 available (避免返 0 房间)
    return list(available_room_ids)


def _extract_room_hints(
    user_input: str,
    available_room_ids: list[str],
    room_display_names: dict[str, list[str] | str] | None = None,
) -> list[str]:
    """从用户输入里提取明确的中文房间指代, 转成可用 room_id.

    用于 LLM 失效/返空时的第二层兜底: 如果用户明确说了"卧室换...",
    即使 LLM 没识别出来, 也能用 hint 房间兜底.
    """
    if not user_input or not available_room_ids:
        return []
    hints: list[str] = []
    seen: set[str] = set()
    for cn_keyword, _ in ROOM_CN_HINTS.items():
        if cn_keyword not in user_input:
            continue
        # “厨房不要动”是排除条件，不是目标房间；否则 LLM 失败兜底时
        # 会把明确要求保留的房间也加入搭配范围。
        if re.search(
            rf"{re.escape(cn_keyword)}[^，。；,;]{{0,8}}(?:"
            r"(?:不要|不用|别|无需|不需要)[^，。；,;]{0,6}(?:动|改|换|调整|处理)"
            r"|(?:保持|维持)[^，。；,;]{0,4}(?:不变|原样))",
            user_input,
        ):
            continue
        matched_keyword = cn_keyword
        numbered = re.search(
            rf"{re.escape(cn_keyword)}\s*[一二三四五六七八九十\d]+",
            user_input,
        )
        if numbered:
            matched_keyword = numbered.group(0)
        rid = resolve_room_cn_to_id(
            matched_keyword, available_room_ids, room_display_names=room_display_names
        )
        if rid and rid not in seen:
            hints.append(rid)
            seen.add(rid)
    return hints


def _explicit_room_category_requirements(
    user_text: str,
    available_room_ids: list[str],
    active_focus: RoomCatMapping,
    room_display_names: dict[str, list[str] | str] | None = None,
) -> dict[str, list[str]]:
    """把当前句明确写出的家具按语序绑定到房间，作为 LLM 结果的硬边界。"""
    requirements: dict[str, list[str]] = {}
    unscoped: list[str] = []
    context_rooms: list[str] = []
    for clause in re.split(r"[，。；：,;:]", user_text or ""):
        furniture = [
            (position, category)
            for position, category in explicit_furniture_mentions(clause)
            if not _is_negated_furniture_mention(clause, position)
        ]
        room_events: list[tuple[int, str]] = []
        occupied: list[tuple[int, int]] = []
        for keyword in sorted(ROOM_CN_HINTS, key=len, reverse=True):
            for match in re.finditer(re.escape(keyword), clause):
                span = (match.start(), match.end())
                if any(span[0] < end and span[1] > start for start, end in occupied):
                    continue
                word = re.match(r"\s*\d+", clause[span[1]:]) if keyword in {"卧室", "卧式"} else None
                room_id = resolve_room_cn_to_id(
                    keyword + word[0] if word else keyword,
                    available_room_ids,
                    room_display_names=room_display_names,
                )
                if room_id:
                    occupied.append(span)
                    room_events.append((span[0], room_id))

        if not furniture:
            if room_events:
                context_rooms = list(dict.fromkeys(room_id for _, room_id in room_events))
            continue

        pending_rooms: list[str] = []
        current_rooms: list[str] = []
        events = [(pos, 0, room_id) for pos, room_id in room_events]
        events += [(pos, 1, category) for pos, category in furniture]
        for _, event_type, value in sorted(events):
            if event_type == 0:
                if value not in pending_rooms:
                    pending_rooms.append(value)
                continue
            targets = pending_rooms or current_rooms or context_rooms
            if not targets:
                unscoped.append(value)
                continue
            current_rooms = list(targets)
            pending_rooms = []
            for room_id in current_rooms:
                requirements.setdefault(room_id, [])
                if value not in requirements[room_id]:
                    requirements[room_id].append(value)

        if pending_rooms:
            context_rooms = list(pending_rooms)
        elif current_rooms:
            context_rooms = list(current_rooms)

    if unscoped and active_focus:
        for room_id in active_focus:
            if room_id not in available_room_ids:
                continue
            requirements.setdefault(room_id, [])
            for category in unscoped:
                if category not in requirements[room_id]:
                    requirements[room_id].append(category)
    return requirements


def _is_negated_furniture_mention(text: str, position: int) -> bool:
    """判断家具词是否处在“不改/保留”语境中。

    只拦截明确的操作否定，例如“床不用再动”“不要换沙发”。
    “沙发和地毯别太跳”属于风格约束，不能误判为禁改。
    """
    if not text:
        return False
    operation_negation = re.compile(
        r"(?:不要|不用|别|无需|不需要|保持|保留|维持)"
        r"\s*(?:再)?(?:动|换|改|调整|处理|替换|变)"
    )
    if re.match(r"[^，。；,;]{0,6}(?:保持|保留|维持)(?:刚才|原样|不变)", text[position:]):
        return True
    for match in operation_negation.finditer(text):
        # 否定词紧跟在家具词之后: “床不用再动”
        if 0 <= match.start() - position <= 8:
            return True
        # 否定词在家具词之前: “不要换沙发”
        if 0 <= position - match.end() <= 4:
            return True
    return False


def _expand_all_keyword(
    cats: list[str],
    room_id: str,
    room_assets_map: RoomCatMapping,
) -> list[str]:
    """若 LLM 返回 'all'/'全部' 等关键字, 展开为该房间全部可用 qdrant cat."""
    if not cats:
        return []
    expanded: list[str] = []
    all_keywords = {"all", "全部", "所有", "everything", "all_categories"}
    all_kw_lower = {k.lower() for k in all_keywords}
    room_allowed = list(room_assets_map.get(room_id, {}).keys())
    for c in cats:
        if c.lower() in all_kw_lower:
            expanded.extend(room_allowed)
        else:
            expanded.append(c)
    return list(dict.fromkeys(expanded))


# ===========================================================================
# 严格 cat 映射: 1:1 严格, 不做模糊
# ===========================================================================

def strict_struct_to_db_cat(struct_cat: str) -> str | None:
    """structural_info 里的 cat 字符串 → Qdrant 144 cat 之一. 找不到返 None.

    兼容 identity mapping: 若 struct_cat 本身已是合法 Qdrant cat, 直接返回.
    """
    if not struct_cat:
        return None
    s = struct_cat.strip()
    if not s:
        return None
    # 1) 精确命中映射表
    if s in STRUCT_CAT_TO_DB_CAT:
        return STRUCT_CAT_TO_DB_CAT[s]
    # 2) 大小写不敏感命中映射表
    s_low = s.lower()
    for k, v in STRUCT_CAT_TO_DB_CAT.items():
        if k.lower() == s_low:
            return v
    # 3) identity: struct_cat 本身已是合法 Qdrant cat
    if s in ALL_CATEGORIES or (settings.LOCAL_DEMO and s == "local_side_table"):
        return s
    # 4) 大小写不敏感 identity
    for c in ALL_CATEGORIES:
        if c.lower() == s_low:
            return c
    return None


# ===========================================================================
# LLM #0: joint resolve (rooms + cats 一次返回)
# ===========================================================================

_JOINT_RESOLVE_PROMPT = """你是家装助手. 根据用户的当前需求 + 最近对话上下文, 推断要重新搭配的房间和资产.

【最近 5 轮用户提问】(新 → 旧, 越靠前越新; 不含 assistant 响应, 因为 user 提问已足够推断意图)
{prior_user_turns_text}

【上一轮聚焦状态 (active_focus)】
- 形态: room_id → [cat, ...]
- 含义: 上一轮 Stage 1 输出的"用户在改哪些房间哪些类别"
- 作用: 处理"上面那两个房间"/"它们"/"再来一次" 等抽象指代
{active_focus_text}

【当前 scene 实际房间 id + 该房间已有资产 (★ 只能从这里选)】
{room_assets_map_text}

【用户当前这条提问】(★ 主依据)
{user_input}

输出严格 JSON (★ 注意: 所有 {{ }} 是 JSON 字面量, 不要替换):
{{
  "matched": {{
    "<room_id>": ["<cat1>", "<cat2>"],
    ...
  }},
  "reasoning": "简短解释: 1) 用户提到了哪些房间 2) 哪些 cat 是 1:1 选中的 3) 抽象指代怎么解析的"
}}

★ 核心规则:
1) 房间 id 必须从"实际房间 id"里精确选, 不编造
2) cat 必须从该房间"已有资产"里精确选, 不编造 (不存在的家具不用换)
3) "上面提到"/"那两个"/"它们" → 优先用 active_focus
4) "再来一次"/"沿用上次" → 沿用 active_focus 里的 cat
5) "全部搭配"/"整体重置" → 限默认 3 个房间 (客厅/卧室/厨房) 各自输出**该房间全部 cat**; 其他房间不进 matched
6) 用户说"客厅全部"/"卧室所有家具" → 该房间 cat 可用 ["all"] 表示, 系统会自动展开为该房间全部 cat
7) 没任何 cat 命中 → 返 {{}}, rooms 都不进 matched
8) 当前提问没提的房间, 一律不进 matched (其他 cat 不动)
"""


def _format_room_assets_map_text(
    ram: RoomCatMapping,
    room_display_names: dict[str, list[str] | str] | None = None,
) -> str:
    """把 room_assets_map 序列化成 LLM 可读的文本 (显示 qdrant cat 列表)."""
    if not ram:
        return "(无 / 房间还没建好)"
    lines: list[str] = []
    for rid, mapping in ram.items():
        cats = list(mapping.keys())
        raw_names = (room_display_names or {}).get(rid, [])
        names = raw_names if isinstance(raw_names, list) else [raw_names]
        clean_names = [str(name).strip() for name in names if str(name).strip()]
        label = f"（显示名：{'/'.join(clean_names)}）" if clean_names else ""
        lines.append(f"- {rid}{label}: {cats if cats else '(空)'}")
    return "\n".join(lines)


def _format_active_focus_text(active_focus: RoomCatMapping) -> str:
    """把 active_focus 序列化成 LLM 可读的文本."""
    if not active_focus:
        return "(无, 首次对话或上轮未涉及)"
    lines = []
    for rid, mapping in active_focus.items():
        cats = list(mapping.keys())
        lines.append(f"- {rid}: {cats}")
    return "\n".join(lines)


async def _llm_joint_resolve_with_context(
    user_input: str,
    prior_user_turns: list[str],
    room_assets_map: RoomCatMapping,
    active_focus: RoomCatMapping,
    room_display_names: dict[str, list[str] | str] | None = None,
    llm_caller: Any | None = None,
) -> dict | None:
    """★ 上下文增强版: 带 prior turns + room_assets_map + active_focus.

    返回: {"matched": {room_id: [cat, ...]}, "reasoning": str} | None
    """
    # 序列化 prior_user_turns (业务约束: 最多 5 条, 取最新的前 5)
    if prior_user_turns:
        turns_text = "\n".join(
            f"{i}. {t}" for i, t in enumerate(prior_user_turns[:5], 1)
        )
    else:
        turns_text = "(无历史提问)"

    active_focus_text = _format_active_focus_text(active_focus)
    room_assets_map_text = _format_room_assets_map_text(
        room_assets_map, room_display_names=room_display_names
    )

    prompt = _JOINT_RESOLVE_PROMPT.format(
        user_input=user_input or "(空)",
        prior_user_turns_text=turns_text,
        active_focus_text=active_focus_text,
        room_assets_map_text=room_assets_map_text,
    )
    return await llm_json(prompt, temperature=0.1, max_tokens=1024, llm_caller=llm_caller)


# ===========================================================================
# 联合入口
# ===========================================================================

async def resolve_rooms_and_cats(
    user_input: str,
    available_room_ids: list[str],
    llm_caller: Any | None = None,
    *,
    prior_user_turns: list[str] | None = None,
    room_assets_map: RoomCatMapping | None = None,
    active_focus: RoomCatMapping | None = None,
    room_display_names: dict[str, list[str] | str] | None = None,
    local_rules: bool = False,
) -> ResolveResult:
    """★ 卡点 1 主入口: joint resolve rooms + cats.

    流程:
      1) LLM #0 (上下文增强版) → {matched: {room_id: [cat, ...]}, reasoning}
      2) 房间: 限定到 available_room_ids (模糊匹配)
      3) cat: 限定到该房间 room_assets_map[room_id] 内的 qdrant cat (严格 1:1)
      4) 失败/空 → 走 fallback (默认 3 房间 + 该房间全部 cat)

    上下文参数:
      prior_user_turns:  最近 5 条 user 提问 (新→旧), 帮 LLM 推断连续意图
      room_assets_map:   {room_id: {qdrant_cat: [original_cat, ...]}}, 限定 cat 范围, 避免幻觉
      active_focus:      上一轮 (room_id → {qdrant_cat: [original_cat, ...]}), 兜底抽象指代

    ★ 形态: 返回 matched_by_room (主), matched_room_ids (扁平视图)
    """
    result = ResolveResult(user_input=user_input)
    result.prior_user_turns = list(prior_user_turns or [])
    result.room_assets_map = dict(room_assets_map or {})
    result.active_focus = dict(active_focus or {})

    available_room_ids = list(available_room_ids or [])
    ram = result.room_assets_map  # alias
    room_display_names = dict(room_display_names or {})
    reference = parse_reference_context(user_input)
    user_text = strip_reference_context(user_input)
    reference_cat = str((reference or {}).get("furniture_type") or "")
    reference_is_core_constraint = bool(
        reference_cat and not text_has_explicit_furniture(user_text)
    )
    focus = result.active_focus
    if settings.LOCAL_DEMO and not reference:
        prior_turns = [turn for turn in result.prior_user_turns if turn.strip() != user_text.strip()]
        for turn in (prior_turns[:1] if focus else prior_turns):
            clicked = re.match(r'^我选中了房间"([a-zA-Z0-9_-]+)"', turn)
            if clicked and clicked[1] in ram:
                focus = {clicked[1]: ram[clicked[1]]}
                break
    explicit_requirements = _explicit_room_category_requirements(
        user_text,
        available_room_ids,
        focus,
        room_display_names=room_display_names,
    )
    if settings.LOCAL_DEMO and not reference and not explicit_requirements and result.active_focus:
        if not text_has_explicit_furniture(user_text) and re.match(r"^(?:它们|它再|这两件|这两个|再柔和)", user_text):
            explicit_requirements = {rid: list(cats) for rid, cats in result.active_focus.items() if rid in ram}
    if settings.LOCAL_DEMO and not reference and not text_has_explicit_furniture(user_text):
        if re.search(r"(?:不用|不要|不必|不需要)全换", user_text):
            for rid in _extract_room_hints(user_text, available_room_ids, room_display_names):
                focal = next((cat for cat in ("sofa", "bed", "dinning_table", "desk", "lighting", "carpet")
                              if cat in ram.get(rid, {})), None)
                if focal:
                    explicit_requirements[rid] = [focal]

    def _apply_explicit(requirements: dict[str, list[str]]) -> None:
        exact: RoomCatMapping = {}
        for rid, categories in requirements.items():
            room_mapping = ram.get(rid, {})
            if not room_mapping:
                continue
            selected = [category for category in categories if category in room_mapping]
            if selected:
                exact[rid] = {category: list(room_mapping[category]) for category in selected}
            else:
                result.skipped_unknown_cats.extend((rid, category) for category in categories)
        result.matched_by_room = exact

    if settings.LOCAL_DEMO and (local_rules or not settings.VL_API_KEY) and llm_caller is None:
        requirements = explicit_requirements
        if not requirements and not text_has_explicit_furniture(user_text) and any(
            cue in user_text for cue in ("它们", "它再", "沿用上次", "再柔和")
        ):
            requirements = {rid: list(cats) for rid, cats in result.active_focus.items() if rid in ram}
        _apply_explicit(requirements)
        result.fallback = True
        _populate_flat_views(result)
        return result

    def _apply_fallback(room_ids: list[str], reason: str) -> None:
        """把指定房间的全部可用 cat 写入 matched_by_room (保留映射关系)."""
        safe_print(f"[RESOLVE] {reason}, fallback rooms={room_ids}")
        for rid in room_ids:
            mapping = ram.get(rid, {})
            if mapping:
                result.matched_by_room[rid] = dict(mapping)

    def _hint_fallback(reason: str) -> None:
        """优先按用户输入里的房间 hint 兜底; 没有 hint 才用默认 3 房."""
        hinted = _extract_room_hints(
            user_input or "", available_room_ids, room_display_names=room_display_names
        )
        fallback_rooms = hinted or _default_rooms(available_room_ids)
        if reference_is_core_constraint:
            compatible_categories = (
                reference_cat,
                *REFERENCE_CATEGORY_COMPATIBILITY.get(reference_cat, ()),
            )
            for rid in fallback_rooms:
                mapping = ram.get(rid, {})
                matched_category = next(
                    (category for category in compatible_categories if category in mapping),
                    "",
                )
                if matched_category:
                    result.matched_by_room[rid] = {
                        matched_category: list(mapping[matched_category])
                    }
                else:
                    result.skipped_unknown_cats.append((rid, reference_cat))
            safe_print(
                f"[RESOLVE] {reason} (reference-safe fallback), "
                f"rooms={fallback_rooms} category={reference_cat!r}"
            )
        elif hinted:
            _apply_fallback(hinted, reason + " (hint fallback)")
        else:
            _apply_fallback(fallback_rooms, reason + " (default fallback)")
        result.fallback = True

    # 0) 简单场景: input 为空 → 默认房间 (而非全部)
    if not user_input or not user_input.strip():
        _apply_fallback(_default_rooms(available_room_ids), "user_input 为空")
        result.fallback = True
        _populate_flat_views(result)
        return result

    # 1) 走 LLM #0 (上下文增强版, 走新的 prompt)
    raw = await _llm_joint_resolve_with_context(
        user_input=user_input,
        prior_user_turns=result.prior_user_turns,
        room_assets_map=result.room_assets_map,
        active_focus=result.active_focus,
        room_display_names=room_display_names,
        llm_caller=llm_caller,
    )
    result.llm_raw = raw
    if not raw:
        if explicit_requirements:
            _apply_explicit(explicit_requirements)
            result.fallback = True
        else:
            _hint_fallback("LLM #0 失败")
        _populate_flat_views(result)
        return result

    matched_raw: dict[str, list[str]] = raw.get("matched") or {}

    # 2) 房间 + cat: 严格限定
    if not matched_raw:
        if explicit_requirements:
            _apply_explicit(explicit_requirements)
            result.fallback = True
        else:
            _hint_fallback("LLM #0 matched 空")
        _populate_flat_views(result)
        return result

    # A3：若用户没有在文字中指定其他家具，则参考图核心品类是硬约束。
    # 这避免“上传一张沙发图”被LLM扩展成整屋全部资产；若用户明确说了
    # “地毯按图中风格”，则尊重文字，只改地毯。
    if reference_is_core_constraint:
        constrained: dict[str, list[str]] = {}
        for rid in matched_raw:
            resolved_rid = rid
            if resolved_rid not in available_room_ids:
                resolved = resolve_rooms([resolved_rid], available_room_ids)
                resolved_rid = resolved[0] if resolved else ""
            room_categories = ram.get(resolved_rid, {}) if resolved_rid else {}
            compatible_categories = (
                reference_cat,
                *REFERENCE_CATEGORY_COMPATIBILITY.get(reference_cat, ()),
            )
            matched_reference_cat = next(
                (category for category in compatible_categories if category in room_categories),
                "",
            )
            if resolved_rid and matched_reference_cat:
                constrained[resolved_rid] = [matched_reference_cat]
        if constrained:
            matched_raw = constrained
            safe_print(
                f"[RESOLVE] reference core category enforced: {reference_cat!r} "
                f"rooms={list(constrained)}"
            )
        else:
            # 核心品类在用户指定房间中不存在时，不允许退化成“整个房间全换”。
            # 上层会返回可理解的无匹配提示，等待用户改目标房间或明确其他家具。
            for rid in matched_raw:
                result.skipped_unknown_cats.append((rid, reference_cat))
            safe_print(
                f"[RESOLVE] reference core category unavailable: {reference_cat!r}; "
                "stop instead of expanding to whole room"
            )
            _populate_flat_views(result)
            return result

    # 当前句明确点名房间时，它的约束优先于历史上下文。LLM 可以借历史解析
    # “它们/刚才”，但不能把当前句没有点名的旧房间重新带进来。
    explicit_room_hints = set(
        _extract_room_hints(
            user_input, available_room_ids, room_display_names=room_display_names
        )
    )

    # “那里/那个房间”只能回指上一轮当前焦点，不能让更早历史房间重新进入。
    # LLM 有时会把 prior_user_turns 中出现过的所有房间都解释为“那里”；这里用
    # active_focus 做确定性收口，同时保留 LLM 从当前句解析出的家具类别。
    active_room_reference_cues = ("那里", "那边", "那个房间", "该房间", "这个房间")
    refers_to_active_room = bool(
        not explicit_room_hints
        and result.active_focus
        and any(cue in user_text for cue in active_room_reference_cues)
    )
    if refers_to_active_room:
        requested_categories = list(dict.fromkeys(
            category
            for categories in matched_raw.values()
            for category in (categories or [])
        ))
        matched_raw = {
            room_id: list(requested_categories)
            for room_id in result.active_focus
            if room_id in available_room_ids
        }
        safe_print(
            "[RESOLVE] room deictic reference constrained to active_focus: "
            f"rooms={list(matched_raw)}"
        )

    for rid, cats in matched_raw.items():
        if rid not in available_room_ids:
            # 兜底: 模糊匹配一次
            resolved = resolve_rooms([rid], available_room_ids)
            if not resolved:
                safe_print(f"[RESOLVE] LLM #0 room {rid!r} 不在 available, 跳过")
                continue
            rid = resolved[0]

        if explicit_room_hints and rid not in explicit_room_hints:
            safe_print(
                f"[RESOLVE] room={rid!r} 未被当前句明确点名, "
                f"按当前房间约束跳过"
            )
            continue

        # 该房间可用的 qdrant cat (mapping 的 keys)
        room_mapping = ram.get(rid, {})
        room_allowed_qcats = set(room_mapping.keys())
        if not room_allowed_qcats:
            safe_print(f"[RESOLVE] room {rid!r} 在 room_assets_map 里是空, 跳过")
            continue

        # 展开 "all" 关键字为该房间全部可用 qdrant cat
        expanded_cats = _expand_all_keyword(list(cats or []), rid, ram)

        selected_qcats: list[str] = []
        for c in expanded_cats:
            if c in room_allowed_qcats:
                selected_qcats.append(c)
            else:
                # 尝试 struct → db 映射兜底
                mapped = strict_struct_to_db_cat(c)
                if mapped and mapped in room_allowed_qcats:
                    selected_qcats.append(mapped)
                else:
                    result.skipped_unknown_cats.append((rid, c))
                    safe_print(f"[RESOLVE] room={rid} cat={c!r} 不可用, 跳过")

        if selected_qcats:
            deduped = list(dict.fromkeys(selected_qcats))
            result.matched_by_room[rid] = {
                qcat: list(room_mapping[qcat]) for qcat in deduped if qcat in room_mapping
            }

    if explicit_requirements:
        _apply_explicit(explicit_requirements)
        safe_print(f"[RESOLVE] explicit furniture boundary applied: {explicit_requirements}")

    if not result.matched_by_room and not explicit_requirements:
        # 没有任何 room 命中, 兜底
        _hint_fallback("LLM #0 完全没命中")

    _populate_flat_views(result)

    safe_print(
        f"[RESOLVE] matched_by_room={result.matched_by_room} "
        f"skipped={len(result.skipped_unknown_cats)} "
        f"fallback={result.fallback}"
    )
    return result


def _populate_flat_views(result: ResolveResult) -> None:
    """★ 同步 matched_by_room → matched_room_ids (扁平视图)."""
    result.matched_room_ids = sorted(result.matched_by_room.keys())
