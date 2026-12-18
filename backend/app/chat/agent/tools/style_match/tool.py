"""★ style_match Tool (v2 编排层) - 串联 4 个 Stage.

对外暴露:
  - StyleMatchTool.execute: 完整 4 阶段 (Stage 1 → 2 → 3 → 4)
  - StyleMatchTool.execute_fixed_replace: 卡点 3 入口 (固定资产替换对照组)

Stage 拆分:
  Stage 1:  stage1.resolve_rooms_and_cats (joint resolve, 唯一路径)
  Stage 2:  stage2.search_per_asset (并行检索)
  Stage 3:  stage3.select_best_per_asset (规则 #1)
  Stage 4:  stage4.apply_replacements (5 步串联: 写布局 + 重建)

★ Stage 1b (parse_conditions 无 LLM 软条件) 已删, 改由 Stage 2 后续重做更完善的 tag filter

注入点 (单测友好):
  - resolve_fn:  替 stage1.resolve_rooms_and_cats.resolve_rooms_and_cats
  - search_fn:   替 stage2.search_per_asset.search_per_asset
  - select_fn:   替 stage3.select_best_per_asset.select_best_per_asset
  - apply_fn:    替 stage4.apply_replacements.apply_replacements
"""
from __future__ import annotations

import json
import logging
from typing import Any

from app.chat.agent.tools.base import BaseTool
from app.config import settings
from app.database.postgres import AsyncSessionLocal
from app.floor_plan.service import get_floor_plan_session, resolve_scene_room_ids
from app.vector.payload_service import payload_service

from .shared.constants import DEFAULT_ROOM_IDS
from .shared.llm_client import safe_print
from .shared.models import AssetTask, FixedReplacement, RoomCatMapping, RoomDecision
from .shared.reference_evidence import evaluate_reference_selection
from .shared.reference_schema import parse_reference_context, strip_reference_context
from .stage1.parse_room_assets_map import parse_room_assets_map
from .stage1.resolve_rooms_and_cats import (
    resolve_rooms,
    resolve_rooms_and_cats,
    strict_struct_to_db_cat,
)
from .stage1_5.generate_search_context import _explicit_style, _find_inherited_style, generate_search_contexts
from .stage2.search_per_asset import search_per_asset
from .stage3.select_best_per_asset import select_best_per_asset
from .stage4.apply_replacements import apply_fixed_replacements, apply_replacements

logger = logging.getLogger(__name__)


# ===========================================================================
# 辅助: 加载 rooms_data + tasks
# ===========================================================================

async def _load_rooms_data(
    db: Any,
    session: Any,
    target_room_ids: list[str],
) -> tuple[list[dict], list[str]]:
    """加载目标房间数据.

    Returns:
        (rooms_data, matched_room_ids)
    """
    rooms_data, _ = await resolve_scene_room_ids(session, db=db)
    available_room_ids = [r.get("_id", "") for r in rooms_data if isinstance(r, dict)]
    matched_room_ids = resolve_rooms(target_room_ids, available_room_ids)
    rooms_data = [r for r in rooms_data if isinstance(r, dict) and r.get("_id", "") in matched_room_ids]
    return rooms_data, matched_room_ids


def _build_room_assets_map(rooms_data: list[dict]) -> RoomCatMapping:
    """从 rooms_data 派生 room_assets_map (不做 Qdrant tag 查询).

    返回形态: {room_id: {qdrant_cat: [original_cat, ...]}}
    保留 original_cat → qdrant_cat 的反映射, 供 Stage 1 输出与任务构建使用.
    """
    ram: RoomCatMapping = {}
    for room in rooms_data:
        rid = room.get("_id", "")
        mapping: dict[str, list[str]] = {}
        for rf in room.get("rule_furniture", []):
            if not isinstance(rf, dict):
                continue
            original_cat = rf.get("category", "")
            db_cat = strict_struct_to_db_cat(original_cat)
            if db_cat:
                mapping.setdefault(db_cat, []).append(original_cat)
        # 去重并排序, 保证输出稳定
        for qcat in mapping:
            mapping[qcat] = sorted(set(mapping[qcat]))
        if mapping:
            ram[rid] = mapping
    return ram


def _load_room_display_names_from_session(session: Any) -> dict[str, list[str]]:
    """从平台 viewport 提取 room_id 对应的真实中文显示名。"""
    raw = getattr(session, "scene_viewports", "") or ""
    if not raw:
        return {}
    try:
        viewports = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
    if not isinstance(viewports, list):
        return {}
    result: dict[str, list[str]] = {}
    for viewport in viewports:
        if not isinstance(viewport, dict):
            continue
        room_id = str(viewport.get("room_id") or "").strip()
        name = str(viewport.get("name") or "").strip()
        if room_id and name and name not in result.setdefault(room_id, []):
            result[room_id].append(name)
    return result


async def _build_tasks_from_resolution(
    rooms_data: list[dict],
    matched_by_room: RoomCatMapping,
) -> tuple[list[AssetTask], list[tuple[str, str]]]:
    """根据 Stage 1 输出 (matched_by_room) 精确构建 AssetTask 列表.

    matched_by_room 形态: {room_id: {qdrant_cat: [original_cat, ...]}}
    只构造原始 category 被 Stage 1 选中的资产, 不做 Qdrant tag 查询.

    search_query / search_tags / search_description 由 Stage 1.5 生成.
    """
    tasks: list[AssetTask] = []
    skipped_unknown_cat: list[tuple[str, str]] = []

    for room in rooms_data:
        rid = room.get("_id", "")
        if rid not in matched_by_room:
            continue
        # 收集本轮选中的所有原始 category
        selected_original_cats: set[str] = set()
        for qcat, ocats in matched_by_room[rid].items():
            selected_original_cats.update(ocats)

        for idx, rf in enumerate(room.get("rule_furniture", [])):
            if not isinstance(rf, dict):
                continue
            original_cat = rf.get("category", "")
            raw = rf.get("_id", "")
            if not raw:
                continue
            if original_cat not in selected_original_cats:
                continue
            db_cat = strict_struct_to_db_cat(original_cat)
            if not db_cat:
                skipped_unknown_cat.append((rid, original_cat))
                continue
            tasks.append(AssetTask(
                room_id=rid,
                rule_furniture_index=idx,
                original_category=original_cat,
                category=db_cat,
                old_raw_id=raw,
            ))
    return tasks, skipped_unknown_cat


async def _fetch_full_structural_info(session: Any) -> dict[str, Any] | None:
    """拉一份完整 structural_info (与 ReplaceAssetTool 一致, 写回时保留顶层字段)."""
    from app.floor_plan.platform_client import platform_client
    try:
        struct_resp = await platform_client.get_structural_info(
            session.scene_id, session.scene_version
        )
        if struct_resp.get("code") in (0, 200):
            raw = struct_resp.get("data", {}).get("structural_info", "")
            if raw:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    return parsed
    except Exception as e:
        safe_print(f"[STYLE_MATCH] 拉完整 structural_info 失败: {e}")
    return None


def _load_room_assets_map_from_session(session: Any) -> RoomCatMapping:
    """★ 加载 room_assets_map: 优先用缓存, 缓存空/损坏才重派生.

    Returns:
        {room_id: {qdrant_cat: [original_cat, ...]}}, 失败/无 session 返 {}.
    """
    cached = getattr(session, "room_assets_map_json", "") or ""
    if cached:
        try:
            loaded = json.loads(cached)
            if isinstance(loaded, dict):
                return loaded
        except (json.JSONDecodeError, TypeError):
            safe_print("[STYLE_MATCH] room_assets_map_json 缓存损坏, 重新派生")
    # 缓存空: 尝试从 scene_structural_info 派生
    si_str = getattr(session, "scene_structural_info", "") or ""
    if si_str:
        try:
            si = json.loads(si_str)
            if isinstance(si, dict):
                return parse_room_assets_map(si)
        except (json.JSONDecodeError, TypeError):
            pass
    return {}


def _load_active_focus_from_session(session: Any) -> RoomCatMapping:
    """★ 加载 active_focus: 上一轮 Stage 1 输出的映射 (room_id → {qdrant_cat: [original_cat]})."""
    raw = getattr(session, "active_focus_json", "") or ""
    if not raw:
        return {}
    try:
        loaded = json.loads(raw)
        if isinstance(loaded, dict):
            return loaded
    except (json.JSONDecodeError, TypeError):
        safe_print("[STYLE_MATCH] active_focus_json 缓存损坏, 忽略")
    return {}


def _save_active_focus_to_session(session: Any, active_focus: RoomCatMapping) -> None:
    """★ 把 active_focus 写回 session (DB 持久化, 供下一轮 Stage 1 兜底抽象指代).

    形态: {room_id: {qdrant_cat: [original_cat, ...]}}.
    ★ 旧 selected_room_id 同步投影已删, 调试面板直接读 active_focus_json.
    """
    session.active_focus_json = json.dumps(active_focus, ensure_ascii=False)


def _save_room_assets_map_to_session(session: Any, room_assets_map: RoomCatMapping) -> None:
    """★ 把 room_assets_map 写回 session (DB 持久化, 跨调用复用)."""
    session.room_assets_map_json = json.dumps(room_assets_map, ensure_ascii=False)


async def _load_prior_user_turns(db: Any, conversation_id: str, max_turns: int = 5) -> list[str]:
    """★ 加载最近 N 条 user 提问 (新→旧), 仅 user 角色, 不含 assistant 响应.

    用于 Stage 1 推断"上次/上面/它们"等抽象指代.
    """
    from app.chat.service import get_messages
    try:
        msgs = await get_messages(db, conversation_id)
    except Exception as e:
        safe_print(f"[STYLE_MATCH] 加载 prior_user_turns 失败: {e}")
        return []
    user_msgs = [
        m.content for m in msgs
        if getattr(m, "role", "") == "user" and getattr(m, "content", "")
    ]
    return user_msgs[-max_turns:][::-1]   # 新→旧


# ===========================================================================
# Tool 主类
# ===========================================================================

class StyleMatchToolV2(BaseTool):
    """v2 编排: 4 阶段清晰拆分 + 卡点 3 入口.

    execute(): 走完整流水线 (Stage 1-4)
    execute_fixed_replace(): 跳过 Stage 1-3, 直接吃 list 跑 Stage 4 (卡点 3 对照组)
    """

    name = "style_match"
    description = (
        "基于用户条件自动检索家居资产并替换。支持颜色、材质、风格等多维度条件, "
        "支持多房间并发处理, 替换后重建场景。完成后建议调用 batch_render 渲染效果。"
    )

    # -----------------------------------------------------------------------
    # 主入口
    # -----------------------------------------------------------------------
    async def execute(
        self,
        style: str,
        conversation_id: str,
        rooms: list[str] | None = None,
        **kwargs,
    ) -> dict[str, Any]:
        user_id = kwargs.get("user_id", "")
        local_rules = settings.LOCAL_DEMO and (bool(kwargs.get("local_rules")) or not settings.VL_API_KEY)
        reference_driven = bool(kwargs.get("reference_driven")) or bool(
            parse_reference_context(style)
        )
        # 参考图路径必须让 Stage 1 看见全部真实房间及显示名；否则默认的
        # bedroom_0 会在复杂户型中提前把真正卧室过滤掉。
        # rooms 仅在调用方明确传入时作为预过滤；未传房间时加载全部真实房间，
        # 再由唯一的 Stage 1 按用户原话和显示名决定目标。默认三房限制仍由
        # resolve_rooms_and_cats._default_rooms 在“无房间意图”时执行。
        target_room_ids = rooms if rooms and not reference_driven else []

        async with AsyncSessionLocal() as db:
            session = await get_floor_plan_session(db, conversation_id, user_id)
            if not session:
                return {"error": "会话不存在"}
            if not session.scene_id:
                return {"error": f"尚未完成场景搭建 (当前状态: {session.status})"}

            # ==================================================================
            # 加载 rooms 数据 (轻量, 不查 Qdrant tag)
            # ==================================================================
            rooms_data, matched_room_ids = await _load_rooms_data(db, session, target_room_ids)
            if not rooms_data:
                return {
                    "error": "未找到目标房间",
                    "requested_rooms": target_room_ids,
                    "matched_rooms": matched_room_ids,
                }

            # ==================================================================
            # 加载上下文: room_assets_map + active_focus + prior_user_turns
            # ==================================================================
            room_assets_map = _build_room_assets_map(rooms_data)
            room_display_names = _load_room_display_names_from_session(session)
            active_focus = _load_active_focus_from_session(session)
            prior_user_turns = await _load_prior_user_turns(db, conversation_id, max_turns=5)
            safe_print(
                f"[STYLE_MATCH v2] ★ 上下文: "
                f"room_assets_map={len(room_assets_map)} 房间 "
                f"active_focus={list(active_focus.keys())} "
                f"prior_user_turns={len(prior_user_turns)} 条"
            )

            # ==================================================================
            # Stage 1: joint resolve rooms + cats
            # ==================================================================
            resolve_res = await resolve_rooms_and_cats(
                user_input=style,
                available_room_ids=matched_room_ids,
                prior_user_turns=prior_user_turns,
                room_assets_map=room_assets_map,
                active_focus=active_focus,
                room_display_names=room_display_names,
                local_rules=local_rules,
            )
            pipeline_trace: dict[str, Any] = {
                "schema_version": "A3-pipeline-v1",
                "reference_understanding": parse_reference_context(style),
                "room_display_names": room_display_names,
                "stage1": resolve_res.summary(),
                "local_rules": local_rules,
            }
            if resolve_res.skipped_unknown_cats:
                safe_print(
                    f"[STYLE_MATCH v2] 跳过 {len(resolve_res.skipped_unknown_cats)} 个未知 cat: "
                    f"{resolve_res.skipped_unknown_cats[:10]}"
                )

            # 写回 active_focus (下一轮 Stage 1 兜底抽象指代)
            if resolve_res.matched_by_room:
                _save_active_focus_to_session(session, resolve_res.matched_by_room)
                await db.commit()
            # 同步 room_assets_map 缓存
            if not getattr(session, "room_assets_map_json", ""):
                _save_room_assets_map_to_session(session, room_assets_map)

            picked_rooms = resolve_res.matched_room_ids
            if not picked_rooms:
                return {
                    "error": "没有识别到需要替换的房间或资产",
                    "detail": "系统无法从您的描述中定位到可替换的房间/家具",
                    "pipeline_trace": pipeline_trace,
                }

            # ==================================================================
            # Stage 1 → Stage 2 衔接: 根据 Stage 1 输出精确构建 AssetTask
            # ==================================================================
            tasks, skipped_unknown_cat = await _build_tasks_from_resolution(
                rooms_data, resolve_res.matched_by_room
            )
            safe_print(
                f"[STYLE_MATCH v2] Stage 1 → Stage 2: {len(tasks)} 个 task "
                f"(room={len(picked_rooms)})"
            )
            if not tasks:
                return {
                    "error": f"{'、'.join(picked_rooms or [])} 中没有可被替换的资产",
                    "detail": "系统理解的目标房间在当前户型图里没有可被风格替换的资产（可能是 cat 映射未覆盖）",
                    "picked_rooms": picked_rooms,
                    "skipped_unknown_cat": skipped_unknown_cat[:20],
                    "pipeline_trace": pipeline_trace,
                }

            # ==================================================================
            # Stage 1.5: 为每个 AssetTask 生成搜索上下文
            # ==================================================================
            safe_print(f"[STYLE_MATCH v2] Stage 1.5: 为 {len(tasks)} 个 asset 生成搜索上下文...")
            tasks = await generate_search_contexts(
                tasks,
                style,
                prior_user_turns=prior_user_turns,
                local_rules=local_rules,
            )
            pipeline_trace["stage1_5"] = [
                {
                    "room_id": task.room_id,
                    "category": task.category,
                    "search_query": task.search_query,
                    "search_tags": task.search_tags,
                }
                for task in tasks
            ]
            safe_print(
                f"[STYLE_MATCH v2] Stage 1.5 完成: "
                f"avg_tags={sum(len(t.search_tags) for t in tasks) / len(tasks):.1f}"
            )

            # ==================================================================
            # Stage 2: per-asset 检索 (并行)
            # ==================================================================
            safe_print(f"[STYLE_MATCH v2] Stage 2: per-asset 并发检索 ({len(tasks)} 个)...")
            search_options = {}
            explicit_style = ""
            if settings.LOCAL_DEMO:
                required = {"has_product_image": True}
                text = strip_reference_context(style)
                explicit_style = _explicit_style(text) or _find_inherited_style(text, prior_user_turns)[0] or ""
                if explicit_style:
                    required["styleList"] = explicit_style
                search_options["required_filters"] = required
            if settings.LOCAL_DEMO and pipeline_trace["reference_understanding"]:
                text = strip_reference_context(style)
                weights = {"styleList": 3.0}
                if any(cue in text for cue in ("颜色", "色调", "配色")):
                    weights["Hue_category_dominant"] = 6.0
                if "材质" in text:
                    weights["Mat_category_dominant"] = 5.0
                search_options["field_weights"] = weights
            candidates_per_task = await search_per_asset(tasks, **search_options)
            if settings.LOCAL_DEMO:
                candidates_per_task = [
                    [candidate for candidate in candidates if candidate.get("payload", {}).get("filePath") != task.old_raw_id]
                    for task, candidates in zip(tasks, candidates_per_task)
                ]
            for t, cands in zip(tasks, candidates_per_task):
                t.candidates = cands
                safe_print(f"  task cat={t.category!r} → {len(cands)} 候选")
            pipeline_trace["stage2"] = [
                {
                    "room_id": task.room_id,
                    "category": task.category,
                    "candidate_count": len(candidates),
                    "candidate_model_ids": [str(c["modelID"]) for c in candidates if c.get("modelID")],
                }
                for task, candidates in zip(tasks, candidates_per_task)
            ]

            # ==================================================================
            # Stage 3: 选优 (v2 规则 #1)
            # ==================================================================
            safe_print(f"[STYLE_MATCH v2] Stage 3: 选优 ({len(tasks)} 个)...")
            room_decisions = await select_best_per_asset(
                tasks, candidates_per_task, use_llm=False
            )
            n_picked = sum(
                1 for rd in room_decisions for d in rd.decisions if d.selected_id
            )
            n_total = sum(len(rd.decisions) for rd in room_decisions)
            safe_print(f"[STYLE_MATCH v2] Stage 3: 选中 {n_picked}/{n_total}")
            pipeline_trace["final_plan"] = [
                {
                    "room_id": room_decision.room_id,
                    "category": decision.task.category,
                    "original_asset_id": decision.task.old_raw_id,
                    "selected_model_id": decision.selected_id,
                    "selected_name": (decision.selected_payload or {}).get("modelName", ""),
                    "decision_reason": decision.decision_reason,
                }
                for room_decision in room_decisions
                for decision in room_decision.decisions
            ]
            pipeline_trace["reference_evidence"] = evaluate_reference_selection(
                pipeline_trace.get("reference_understanding"), room_decisions
            )
            if settings.LOCAL_DEMO:
                from app.local_demo import furniture_name

                missing = [
                    f"{room['room_id']}的{furniture_name(room['category'])}"
                    for room in pipeline_trace["final_plan"] if not room["selected_model_id"]
                ]
                if missing:
                    style_note = f"「{explicit_style}」" if explicit_style else ""
                    pipeline_trace["missing_product_note"] = (
                        f"{'、'.join(dict.fromkeys(missing))}：未找到其他符合条件的{style_note}同类带图资产，保留原家具。"
                    )
                if not n_picked:
                    return {
                        "status": "no_change", "replacements": [],
                        "message": pipeline_trace.get("missing_product_note", "没有可替换的带图资产。"),
                        "pipeline_trace": pipeline_trace,
                    }

            # ==================================================================
            # Stage 4: 应用
            # ==================================================================
            safe_print(f"[STYLE_MATCH v2] Stage 4: 写布局 + 重建场景...")
            full_si = await _fetch_full_structural_info(session)
            apply_result = await apply_replacements(
                session, db, full_si, rooms_data, room_decisions
            )
            apply_result["pipeline_trace"] = pipeline_trace
            return apply_result

    # -----------------------------------------------------------------------
    # ★ 卡点 3 入口: 固定资产替换 (对照组)
    # -----------------------------------------------------------------------
    async def execute_fixed_replace(
        self,
        conversation_id: str,
        fixed: list[FixedReplacement],
        user_id: str = "",
    ) -> dict[str, Any]:
        """★ 卡点 3: 跳过 Stage 1-3, 直接吃 list 跑 Stage 4.

        用来定位"是检索环节错还是渲染环节错".
        成功 → Stage 2 是瓶颈; 失败 → 渲染/平台是瓶颈.
        """
        if not fixed:
            return {"error": "fixed 列表为空"}
        target_room_ids = list({fr.room_id for fr in fixed})
        async with AsyncSessionLocal() as db:
            session = await get_floor_plan_session(db, conversation_id, user_id)
            if not session:
                return {"error": "会话不存在"}
            if not session.scene_id:
                return {"error": f"尚未完成场景搭建 (当前状态: {session.status})"}

            rooms_data, _matched_room_ids = await _load_rooms_data(
                db, session, target_room_ids
            )
            if not rooms_data:
                return {"error": "未找到目标房间", "requested_rooms": target_room_ids}

            full_si = await _fetch_full_structural_info(session)
            safe_print(
                f"[STYLE_MATCH v2] execute_fixed_replace: "
                f"{len(fixed)} 个固定资产 → {len(rooms_data)} 个房间"
            )
            return await apply_fixed_replacements(
                session, db, full_si, rooms_data, fixed
            )


# 向后兼容别名
StyleMatchTool = StyleMatchToolV2
