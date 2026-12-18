"""Stage 3: per-asset 选优.

v2 简化: 不调 LLM #3, 直接取 #1 候选 (硬校验 cat).
保留 LLM 选优接口 select_best_with_llm 供后续 v3 用.

输出: list[RoomDecision], 按 room_id 聚类.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import Any

from app.config import settings

from ..shared.llm_client import llm_json, safe_print
from ..shared.models import AssetDecision, AssetTask, RoomDecision
from .room_coordination import select_best_by_room_coordination

logger = logging.getLogger(__name__)


# ===========================================================================
# v2 简化: 规则取 #1
# ===========================================================================

def select_best_by_rule(task: AssetTask, candidates: list[dict]) -> AssetDecision:
    """v2: 硬过滤 cat + 取 #1.

    Returns:
        AssetDecision, 字段 (selected_id / selected_payload / new_path / reason / severity)
        new_path 留给 apply_replacements 时构造 (需要 build_vrscene_id).
    """
    d = AssetDecision(task=task, candidates=candidates)
    # ★ 硬过滤 1: 只保留 cat 真正匹配的 (防止 Qdrant 数据脏)
    cat_matched = [
        c for c in candidates
        if (c.get("payload", {}) or {}).get("category") == task.category
    ]
    if cat_matched:
        top = cat_matched[0]
        mid = str(top.get("modelID", ""))
        d.selected_id = mid
        d.selected_payload = top.get("payload", {}) or {}
        d.decision_reason = (
            f"规则取 #1 (cat={task.category} 候选 "
            f"{len(cat_matched)}/{len(candidates)}, "
            f"name={top.get('modelName','')})"
        )
        d.severity = "none"
    else:
        d.selected_id = None
        d.decision_reason = (
            f"无 cat={task.category} 的候选 (cands={len(candidates)})"
        )
        d.severity = "major"
    return d


# ===========================================================================
# v3 接口: LLM #3 选优 (保留)
# ===========================================================================

_EVALUATION_PROMPT = """你是家装搭配专家. 根据用户条件, 从候选资产中选 1 个最合适的.

【资产类别】{category}
【用户搜索 query】{search_query}
【搜索标签】{search_tags}

【候选 (共 {n} 个)】
{candidates_text}

输出严格 JSON:
{{
  "selected_model_id": "候选里的 id 字符串",
  "reason": "为什么选它 (中文, 1-2 句)",
  "severity": "none / minor / major"  // major = 兜底; minor = 次优; none = 完美
}}

规则:
- 只能选候选里出现过的 id, 不要编造
- 若所有候选都不合适, 选 #1 + severity=minor, reason 写"次优"
- 输出必须是有效 JSON
"""


async def select_best_with_llm(
    task: AssetTask,
    candidates: list[dict],
    llm_caller: Any | None = None,
) -> AssetDecision:
    """v3: LLM #3 选 1. 当前默认不用, 保留为 v3 升级路径."""
    d = AssetDecision(task=task, candidates=candidates)
    if not candidates:
        d.selected_id = None
        d.decision_reason = "无候选"
        d.severity = "major"
        return d

    search_query = task.search_query or "(无明确 query)"
    search_tags_text = ", ".join(f"{k}={v}" for k, v in task.search_tags.items()) if task.search_tags else "(无标签)"

    cand_lines = []
    for i, c in enumerate(candidates[:6]):
        cand_lines.append(
            f"{i+1}. [id={c['modelID']}] {c.get('modelName','')} | {c.get('tags','')}"
        )
    candidates_text = "\n".join(cand_lines)

    prompt = _EVALUATION_PROMPT.format(
        category=task.category,
        search_query=search_query,
        search_tags=search_tags_text,
        n=len(cand_lines),
        candidates_text=candidates_text,
    )
    result = await llm_json(prompt, temperature=0.2, max_tokens=1024, llm_caller=llm_caller)
    if result:
        mid = result.get("selected_model_id")
        reason = result.get("reason", "")
        severity = result.get("severity", "none")
        if mid and severity != "major":
            d.selected_id = str(mid)
            # 找对应 payload
            for c in candidates:
                if str(c.get("modelID", "")) == str(mid):
                    d.selected_payload = c.get("payload", {}) or {}
                    break
            d.decision_reason = reason
            d.severity = severity
            return d

    # 兜底: 规则 #1
    return select_best_by_rule(task, candidates)


def _build_room_decisions(decisions: list[AssetDecision]) -> list[RoomDecision]:
    """把扁平 AssetDecision 列表按 room_id 聚类成 RoomDecision 列表."""
    groups: dict[str, list[AssetDecision]] = defaultdict(list)
    for d in decisions:
        groups[d.task.room_id].append(d)
    return [RoomDecision(room_id=rid, decisions=groups[rid]) for rid in sorted(groups.keys())]


# ===========================================================================
# Stage 3 入口
# ===========================================================================

async def select_best_per_asset(
    tasks: list[AssetTask],
    candidates_per_task: list[list[dict]],
    use_llm: bool = False,
    llm_caller: Any | None = None,
    room_coordination: bool | None = None,
) -> list[RoomDecision]:
    """Stage 3 编排: 对每个 task 的候选列表选出 AssetDecision, 并按房间聚类.

    Args:
        tasks: Stage 1 输出的 AssetTask 列表
        candidates_per_task: 每个 task 对应的候选列表 (与 tasks 一一对应)
        use_llm: True 时调 LLM #3; False 时规则取 #1
        llm_caller: 测试注入
        room_coordination: True=按房间协调选择; False/None=按 .env 开关决定

    Returns:
        list[RoomDecision], 按 room_id 排序
    """
    if room_coordination is None:
        room_coordination = settings.STYLE_MATCH_ROOM_COORDINATION

    if room_coordination:
        return select_best_by_room_coordination(tasks, candidates_per_task)

    decisions: list[AssetDecision] = []
    for task, cands in zip(tasks, candidates_per_task):
        if use_llm:
            d = await select_best_with_llm(task, cands, llm_caller=llm_caller)
        else:
            d = select_best_by_rule(task, cands)
        decisions.append(d)

    return _build_room_decisions(decisions)
