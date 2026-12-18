"""★ Stage 3 房间级搭配模块.

把同一房间内多个待替换资产视为一个整体,
在选择每个资产的最终候选时, 不仅看个体分数, 还看它与房间整体目标的协调程度.

v1 算法:
  1. 按 room_id 汇总 task + candidates
  2. 计算房间目标: 对每个维度(styleList/Hue/Mat)取该房间 task 中出现最频繁的值
  3. 对每个候选计算 room_coordination_score
  4. 综合分 = 0.6 * 个体 final_score + 0.4 * room_coordination_score
  5. 每个资产选综合分最高的候选
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from ..shared.models import AssetDecision, AssetTask, RoomDecision
from ..stage2.scoring import _field_values


# 房间协调维度权重
_ROOM_COORD_FIELDS = ["styleList", "Hue_category_dominant", "Mat_category_dominant"]
_ROOM_COORD_WEIGHTS = {
    "styleList": 0.5,
    "Hue_category_dominant": 0.3,
    "Mat_category_dominant": 0.2,
}


def _compute_room_targets(tasks: list[AssetTask]) -> dict[str, str | None]:
    """从房间所有 task 的 search_tags 中提取最常见目标值."""
    targets: dict[str, str | None] = {}
    for field in _ROOM_COORD_FIELDS:
        values = [t.search_tags.get(field) for t in tasks if t.search_tags and t.search_tags.get(field)]
        if values:
            targets[field] = Counter(values).most_common(1)[0][0]
        else:
            targets[field] = None
    return targets


def _room_coordination_score(candidate: dict[str, Any], room_targets: dict[str, str | None]) -> float:
    """计算单个候选与房间目标的协调分 [0, 1]."""
    payload = candidate.get("payload", {}) or {}
    total_weight = 0.0
    matched_weight = 0.0
    for field, target in room_targets.items():
        if target is None:
            continue
        w = _ROOM_COORD_WEIGHTS.get(field, 0.1)
        total_weight += w
        actual_values = _field_values(payload.get(field))
        if str(target) in actual_values:
            matched_weight += w
    return matched_weight / total_weight if total_weight > 0 else 0.0


def _select_best_for_asset(
    room_id: str,
    task: AssetTask,
    cands: list[dict],
    room_targets: dict[str, str | None],
) -> AssetDecision:
    """在房间协调目标下, 为一个资产选出最终候选."""
    if not cands:
        d = AssetDecision(task=task, candidates=cands)
        d.decision_reason = "候选集为空，无法决策"
        d.severity = "major"
        return d

    scored: list[tuple[float, dict]] = []
    for c in cands:
        individual = float(c.get("final_score", 0.0))
        coord = _room_coordination_score(c, room_targets)
        combined = 0.6 * individual + 0.4 * coord
        scored.append((combined, c))

    scored.sort(key=lambda x: x[0], reverse=True)
    top_score, top = scored[0]

    # 硬过滤 category
    payload = top.get("payload", {}) or {}
    if payload.get("category") != task.category:
        cat_matched = [
            (s, c) for s, c in scored
            if (c.get("payload", {}) or {}).get("category") == task.category
        ]
        if cat_matched:
            top_score, top = cat_matched[0]
        else:
            d = AssetDecision(task=task, candidates=cands)
            d.selected_id = None
            d.decision_reason = f"无 cat={task.category} 的候选 (room={room_id})"
            d.severity = "major"
            return d

    d = AssetDecision(task=task, candidates=cands)
    d.selected_id = str(top.get("modelID", ""))
    d.selected_payload = top.get("payload", {}) or {}
    d.decision_reason = (
        f"房间级搭配选择 (room={room_id}, combined={top_score:.3f}, "
        f"final={top.get('final_score', 0):.3f}, coord={_room_coordination_score(top, room_targets):.3f})"
    )
    d.severity = "none"
    return d


def select_best_by_room_coordination(
    tasks: list[AssetTask],
    candidates_per_task: list[list[dict]],
) -> list[RoomDecision]:
    """按房间协调选择最终候选.

    Args:
        tasks: 与 candidates_per_task 一一对应
        candidates_per_task: 每个 task 的候选列表

    Returns:
        list[RoomDecision], 按 room_id 排序
    """
    # 按房间分组
    room_groups: dict[str, list[tuple[AssetTask, list[dict]]]] = defaultdict(list)
    for task, cands in zip(tasks, candidates_per_task):
        room_groups[task.room_id].append((task, cands))

    room_decisions: list[RoomDecision] = []
    for room_id in sorted(room_groups.keys()):
        items = room_groups[room_id]
        non_empty_tasks = [task for task, _ in items]
        room_targets = _compute_room_targets(non_empty_tasks)

        decisions: list[AssetDecision] = []
        for task, cands in items:
            d = _select_best_for_asset(room_id, task, cands, room_targets)
            decisions.append(d)

        room_decisions.append(RoomDecision(room_id=room_id, decisions=decisions))

    return room_decisions
