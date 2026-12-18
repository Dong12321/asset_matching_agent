from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from app.chat.agent.tools.base import BaseTool
from app.database.postgres import AsyncSessionLocal
from app.floor_plan.service import get_floor_plan_session
from app.floor_plan.platform_client import platform_client, poll_task
from app.vector.service import vector_service
from app.vector.payload_service import payload_service


# ===========================================================================
# active_focus 工具函数 (query 路由 / style_match 共用)
# ===========================================================================

def merge_active_focus_rooms(
    current_active_focus: dict[str, Any],
    room_ids: list[str],
) -> dict[str, Any]:
    """合并房间到 active_focus: 保留已有房间的资产映射, 新增房间补空映射.

    Args:
        current_active_focus: 当前 active_focus, 形态 {room_id: {cat: [orig_cat]}}
        room_ids: 要加入的房间 id 列表

    Returns:
        更新后的 active_focus dict
    """
    updated = dict(current_active_focus)
    for rid in room_ids:
        if rid not in updated:
            updated[rid] = {}
    return updated


def active_focus_add_rooms(session: Any, room_ids: list[str]) -> None:
    """直接更新 session.active_focus_json, 无 LLM、无网络、无 DB 查询.

    适用于 query 路由等只需更新用户关注房间列表的场景.
    """
    current: dict[str, Any] = {}
    raw = getattr(session, "active_focus_json", "") or ""
    if raw:
        try:
            loaded = json.loads(raw)
            if isinstance(loaded, dict):
                current = loaded
        except (json.JSONDecodeError, TypeError):
            pass
    updated = merge_active_focus_rooms(current, room_ids)
    session.active_focus_json = json.dumps(updated, ensure_ascii=False)


async def _get_scene_structural_info(session, db: AsyncSession = None) -> dict | None:
    """获取场景结构化数据，优先读缓存，缓存为空则调 API 并缓存

    读取优先级：
    1. scene_structural_info（场景搭建后的缓存）
    2. layout_structural_info（布局识别后的缓存，作为 fallback）
    3. 平台 API（scene_id 对应的 structural_info）

    Args:
        session: FloorPlanSession 数据库对象
        db: 当前数据库会话（用于更新缓存，避免 session 脱离问题）
    """
    import logging
    _logger = logging.getLogger(__name__)

    # 1. 尝试从 scene_structural_info 缓存读取
    if session.scene_structural_info:
        try:
            return json.loads(session.scene_structural_info)
        except json.JSONDecodeError:
            _logger.warning("scene_structural_info cache corrupt, falling back")

    # 2. Fallback: 从 layout_structural_info 缓存读取
    if session.layout_structural_info:
        try:
            data = json.loads(session.layout_structural_info)
            if data and (isinstance(data, dict) and data.get("rooms") or isinstance(data, list) and len(data) > 0):
                _logger.info("using layout_structural_info as fallback (scene_structural_info empty)")
                # 同步到 scene_structural_info 缓存（使用传入的 db session）
                if db:
                    from app.floor_plan.service import update_floor_plan_session
                    await update_floor_plan_session(
                        db, session,
                        scene_structural_info=session.layout_structural_info,
                    )
                return data
        except json.JSONDecodeError:
            _logger.warning("layout_structural_info cache corrupt")

    # 3. 缓存都为空，调 API 获取
    if not session.scene_id:
        _logger.warning("no scene_id, cannot fetch structural_info")
        return None
    try:
        result = await platform_client.get_structural_info(
            session.scene_id, session.scene_version or 1
        )
    except Exception as e:
        _logger.error(f"get_structural_info API failed: {e}")
        return None

    if result.get("code") not in (0, 200):
        _logger.error(f"get_structural_info API returned code={result.get('code')}, msg={result.get('message', '')}")
        return None

    raw = result.get("data", {}).get("structural_info", "")
    if not raw:
        _logger.error(f"get_structural_info returned empty structural_info, data keys={list(result.get('data', {}).keys())}")
        return None

    try:
        structural_info = json.loads(raw)
    except json.JSONDecodeError as e:
        _logger.error(f"structural_info JSON parse failed: {e}")
        return None

    # 4. 写入缓存（使用传入的 db session）
    if db:
        from app.floor_plan.service import update_floor_plan_session
        await update_floor_plan_session(
            db, session,
            scene_structural_info=json.dumps(structural_info, ensure_ascii=False),
        )

    return structural_info


class GetFloorPlanStatusTool(BaseTool):
    """获取当前会话的户型图处理状态"""
    name = "get_floor_plan_status"
    description = "获取当前会话的户型图处理状态，包括是否已上传、布局识别进度、场景搭建进度、已选房间、可用视角等信息"

    async def execute(self, conversation_id: str, **kwargs) -> dict[str, Any]:
        user_id = kwargs.get("user_id", "")
        async with AsyncSessionLocal() as db:
            session = await get_floor_plan_session(db, conversation_id, user_id)
            if not session:
                return {"status": "idle", "message": "尚未开始户型图处理"}

            # 解析房间信息（从 layout_structural_info）
            room_count = 0
            room_names: list[str] = []
            if session.layout_structural_info:
                try:
                    structural_info = json.loads(session.layout_structural_info)
                    if isinstance(structural_info, dict):
                        rooms = structural_info.get("rooms", [])
                    elif isinstance(structural_info, list):
                        rooms = structural_info
                    else:
                        rooms = []
                    room_count = len(rooms)
                    room_names = [r.get("name", "") or r.get("_id", "") for r in rooms if isinstance(r, dict)]
                except Exception:
                    pass

            # 解析可用视角（从 scene_viewports）
            viewports: list[str] = []
            if session.scene_viewports:
                try:
                    vp_data = json.loads(session.scene_viewports)
                    viewports = [v.get("name", "") or v.get("room_id", "") for v in vp_data if isinstance(v, dict)]
                except Exception:
                    pass

            return {
                "status": session.status,
                "scene_id": session.scene_id,
                "layout_id": session.layout_id,
                "scene_version": session.scene_version,
                "room_count": room_count,
                "room_names": room_names,
                "viewports": viewports,
                "message": f"当前状态: {session.status}",
            }


class GetRoomsTool(BaseTool):
    """获取当前户型图的所有房间列表"""
    name = "get_rooms"
    description = "获取当前户型图的所有房间列表，仅返回房间ID和名称"

    async def execute(self, conversation_id: str, **kwargs) -> dict[str, Any]:
        user_id = kwargs.get("user_id", "")
        async with AsyncSessionLocal() as db:
            session = await get_floor_plan_session(db, conversation_id, user_id)
            if not session or not session.scene_id:
                return {"error": "尚未完成场景搭建，无法获取房间列表"}

            structural_info = await _get_scene_structural_info(session, db)
            if not structural_info:
                return {"error": "获取场景结构化数据失败"}

            rooms = structural_info.get("rooms", []) if isinstance(structural_info, dict) else structural_info
            room_list = []
            for room in rooms:
                if not isinstance(room, dict):
                    continue
                room_list.append({
                    "_id": room.get("_id"),
                    "name": room.get("name"),
                })

            return {"rooms": room_list, "count": len(room_list)}


class GetSceneViewportsTool(BaseTool):
    """获取当前场景的可用视角列表"""
    name = "get_scene_viewports"
    description = "获取当前场景的可用视角列表，用于渲染特定房间的图片。返回每个视角的完整配置（name, room_id, type, camera等），渲染时需要使用完整的视角配置对象。"

    async def execute(self, conversation_id: str, **kwargs) -> dict[str, Any]:
        user_id = kwargs.get("user_id", "")
        async with AsyncSessionLocal() as db:
            session = await get_floor_plan_session(db, conversation_id, user_id)
            if not session or not session.scene_id:
                return {"error": "尚未完成场景搭建，无法获取视角列表"}

            # 优先从数据库 scene_viewports 读取（搭建场景时已保存）
            viewports = []
            if session.scene_viewports:
                try:
                    viewports = json.loads(session.scene_viewports)
                except Exception:
                    pass

            # 如果数据库中没有，从平台获取
            if not viewports:
                try:
                    result = await platform_client.get_structural_info(
                        session.scene_id, session.scene_version or 1
                    )
                except Exception as e:
                    return {"error": f"获取视角列表失败: {e}"}

                if result.get("code") not in (0, 200):
                    return {"error": f"平台返回错误: {result.get('message', '')}"}

                data = result.get("data", {})
                # viewports 可能在 data.viewports 或 data.structural_info 解析后
                viewports = data.get("viewports", [])
                if not viewports:
                    raw = data.get("structural_info", "")
                    if raw:
                        try:
                            si = json.loads(raw) if isinstance(raw, str) else raw
                            viewports = si.get("viewports", []) if isinstance(si, dict) else []
                        except Exception:
                            pass

                # 保存到数据库
                if viewports:
                    from app.floor_plan.service import update_floor_plan_session
                    await update_floor_plan_session(
                        db, session,
                        scene_viewports=json.dumps(viewports, ensure_ascii=False)
                    )

            # 返回视角摘要信息（名称、房间、类型）
            viewport_list = []
            for vp in viewports:
                if not isinstance(vp, dict):
                    continue
                viewport_list.append({
                    "name": vp.get("name"),
                    "type": vp.get("type"),
                    "room_id": vp.get("room_id"),
                    "room_name": vp.get("room_name"),
                })

            return {"viewports": viewport_list, "count": len(viewport_list)}


# ★ RenderViewportTool 已删 (单视角名字匹配弃用, 改用 batch_render + rooms 列表)
#   理由: 每个房间有且仅有一个 default viewport, batch_render 内部已经做了 "rooms × 第一个 normal viewport"
#   提供 viewport_name + substring 匹配既冗余又易误匹配 (e.g. "客厅" 不会跟 "客厅-主视角" 之外的同前缀冲突,
#   但"餐厅" 跟"客厅" 共享 "厅" 字). 改用 batch_render(rooms=[...]) 更直接.


class GetRoomAssetsTool(BaseTool):
    """获取指定房间的资产列表。

    【代码层硬约束】本工具不接受"全量"调用 —— room_id 必填且非空，
    禁止 'all' / '*' / None / 空串。LLM 不传 room_id 一律报错并提示
    先调用 get_rooms 工具获取房间 _id。每次调用只返回一个房间的资产。
    """
    name = "get_room_assets"
    description = (
        "获取指定房间的资产列表（包含 asset_id、category、当前打标信息）。"
        "【强制】必须先调用 get_rooms 工具获取房间列表，然后用本工具的 room_id 参数"
        "指定具体房间（例：'bedroom_0'）。本工具不支持全量获取所有房间的资产。"
        "返回字段：assets[].asset_id, scene_category, db_category, current_tags {Hue_category_dominant, Mat_dominant, styleList, ...}。"
    )

    async def execute(self, room_id: str, conversation_id: str, **kwargs) -> dict[str, Any]:
        # ====== 代码层硬约束: room_id 必填 ======
        if room_id is None or not isinstance(room_id, str) or not room_id.strip():
            return {
                "error": "get_room_assets 必须指定 room_id 参数",
                "code": "MISSING_ROOM_ID",
                "hint": "请先调用 get_rooms 工具获取可用房间列表，然后从返回结果中选择一个 room._id 作为 room_id 传入。",
            }
        room_id = room_id.strip()
        if room_id.lower() in ("all", "*", "all_rooms", "all_assets"):
            return {
                "error": f"get_room_assets 不支持全量获取 (room_id='{room_id}' 不合法)",
                "code": "INVALID_ROOM_ID",
                "hint": "请提供具体的房间 _id (如 'bedroom_0' / 'livingroom_0')。",
            }
        # ====== 校验通过, 进入正常流程 ======
        user_id = kwargs.get("user_id", "")
        async with AsyncSessionLocal() as db:
            session = await get_floor_plan_session(db, conversation_id, user_id)
            if not session or not session.scene_id:
                return {"error": "尚未完成场景搭建，无法获取资产信息"}

            structural_info = await _get_scene_structural_info(session, db)
            if not structural_info:
                return {"error": "获取场景结构化数据失败"}

            rooms = structural_info.get("rooms", []) if isinstance(structural_info, dict) else structural_info
            target_room = None
            for room in rooms:
                if isinstance(room, dict) and room.get("_id") == room_id:
                    target_room = room
                    break

            if not target_room:
                available = [r.get("_id", "") for r in rooms if isinstance(r, dict)]
                return {
                    "error": f"未找到房间 {room_id}",
                    "available_rooms": available,
                    "code": "ROOM_NOT_FOUND",
                }

            rule_furniture = target_room.get("rule_furniture", [])
            assets = []
            for rf in rule_furniture:
                if not isinstance(rf, dict):
                    continue
                raw_id = rf.get("_id", "")
                match = re.search(r"_(\d{10,})/", raw_id)
                asset_id = match.group(1) if match else ""
                assets.append({
                    "asset_id": asset_id,
                    "category": rf.get("category", ""),
                })

            return {
                "room_id": room_id,
                "room_name": target_room.get("name", "") or target_room.get("room_type", ""),
                "assets": assets,
                "count": len(assets),
            }


# ====== 内部工具: 仅供 style_match 内部调用, 不在 engine.py 注册, 不暴露给主会话 LLM ======

# 这 7 个 tag 是 _analyze_conditions / 重写描述 / 笛卡尔积选最优 / 风格评估
# 都会用到的核心字段, 来自 tagging/annotation_engine.py 的实际打标输出
INTERNAL_TAG_FIELDS = (
    "Hue_category_dominant",  # 主色调分类 (White_Cream / Beige_Taupe / ...)
    "Hue_dominant",            # 主色调细分
    "Mat_dominant",            # 主材质 (Wood / Metal / Stone / ...)
    "Mat_category_dominant",   # 主材质分类
    "styleList",               # 风格列表 (list 或 str)
    "Tone_Level",              # 色调等级 (Light_Warm / Dark_Warm / ...)
    "Surface_Pattern",         # 表面纹理 (Solid / Marbled / ...)
    "Complexity",              # 复杂度 (Minimal_Clean / ...)
    "Asset_Class",             # 资产大类 (Soft_Furniture / Cabinetry / ...)
)


def _extract_tags(payload: dict[str, Any]) -> dict[str, Any]:
    """从一个 Qdrant payload 中抽取 INTERNAL_TAG_FIELDS"""
    if not payload or not isinstance(payload, dict):
        return {f: "" for f in INTERNAL_TAG_FIELDS}
    return {f: payload.get(f, "") for f in INTERNAL_TAG_FIELDS}


class GetAssetTagsTool(BaseTool):
    """【内部工具】按 asset_id (modelID) 批量查 Qdrant, 返回 7 个核心 tag.

    与 get_room_assets 的区别:
    - get_room_assets 返回"房间内有哪些资产 + 路径信息" (查平台 structural_info)
    - get_asset_tags 返回"某个资产的具体打标" (查 Qdrant payload)

    这个工具仅供 style_match 流水线内部使用, 不在 engine.py 注册, 不暴露给主会话 LLM.
    因为主会话 LLM 拿到这些 tag 也没有意义 (它们是搭配用的, 不是聊天用的).
    """
    name = "get_asset_tags"
    description = (
        "【内部工具】按 asset_id (modelID) 批量查 Qdrant, 返回 7 个核心 tag. "
        "输入 asset_ids: list[str], 返回 {asset_id: {tags...}}. "
        "不在主会话暴露, 仅供 style_match 内部使用."
    )

    async def execute(self, asset_ids: list[str], **kwargs) -> dict[str, Any]:
        # 代码层硬约束: asset_ids 必填且为非空 list
        if not asset_ids or not isinstance(asset_ids, list):
            return {
                "error": "asset_ids 必填且为非空 list",
                "code": "MISSING_ASSET_IDS",
            }
        # 去重
        unique_ids = list({str(aid) for aid in asset_ids if aid})

        # 批量查 Qdrant
        batch_result = payload_service.get_assets_batch(unique_ids)

        # 抽取 tag
        tags_map: dict[str, dict[str, Any]] = {}
        not_found: list[str] = []
        for aid in unique_ids:
            record = batch_result.get(aid)
            if record is None:
                not_found.append(aid)
                tags_map[aid] = {f: "" for f in INTERNAL_TAG_FIELDS}
                continue
            payload = record.get("payload", {}) if isinstance(record, dict) else {}
            tags_map[aid] = _extract_tags(payload)
            # 顺便把 modelName / category 也带上, 方便上层用
            tags_map[aid]["modelName"] = payload.get("modelName", "")
            tags_map[aid]["category"] = payload.get("category", "")

        return {
            "tags": tags_map,
            "count": len(tags_map),
            "not_found": not_found,
        }


class GetRoomAssetsWithTagsTool(BaseTool):
    """【内部工具】一步到位: 给定 room_id, 返回该房间所有资产的 asset_id + 完整 tag.

    组合了 GetRoomAssetsTool (从平台 structural_info 拿资产) +
    GetAssetTagsTool (从 Qdrant 拿 tag), 一次调用省两次 IO.

    同样仅供 style_match 内部使用, 不暴露给主会话.
    """
    name = "get_room_assets_with_tags"
    description = (
        "【内部工具】给定 room_id, 返回该房间所有资产的 asset_id + 7 个核心 tag. "
        "组合了 get_room_assets + get_asset_tags. 内部使用, 不暴露给主会话."
    )

    async def execute(self, room_id: str, conversation_id: str, **kwargs) -> dict[str, Any]:
        # 先调 get_room_assets 的核心逻辑
        if not room_id or not isinstance(room_id, str) or not room_id.strip():
            return {
                "error": "room_id 必填",
                "code": "MISSING_ROOM_ID",
            }
        room_id = room_id.strip()

        user_id = kwargs.get("user_id", "")
        async with AsyncSessionLocal() as db:
            session = await get_floor_plan_session(db, conversation_id, user_id)
            if not session or not session.scene_id:
                return {"error": "尚未完成场景搭建"}

            structural_info = await _get_scene_structural_info(session, db)
            if not structural_info:
                return {"error": "获取场景结构化数据失败"}

            rooms = structural_info.get("rooms", []) if isinstance(structural_info, dict) else structural_info
            target_room = None
            for r in rooms:
                if isinstance(r, dict) and r.get("_id") == room_id:
                    target_room = r
                    break
            if not target_room:
                return {
                    "error": f"未找到房间 {room_id}",
                    "available_rooms": [r.get("_id", "") for r in rooms if isinstance(r, dict)],
                    "code": "ROOM_NOT_FOUND",
                }

            rule_furniture = target_room.get("rule_furniture", [])
            asset_ids: list[str] = []
            scene_categories: dict[str, str] = {}
            for rf in rule_furniture:
                if not isinstance(rf, dict):
                    continue
                raw_id = rf.get("_id", "")
                m = re.search(r"_(\d{10,})/", raw_id)
                if m:
                    aid = m.group(1)
                    asset_ids.append(aid)
                    scene_categories[aid] = rf.get("category", "")

            if not asset_ids:
                return {
                    "room_id": room_id,
                    "room_name": target_room.get("name", "") or target_room.get("room_type", ""),
                    "assets": [],
                    "count": 0,
                }

            # 一次性批量查 Qdrant
            batch = payload_service.get_assets_batch(asset_ids)
            assets_out: list[dict[str, Any]] = []
            for aid in asset_ids:
                record = batch.get(aid)
                payload = record.get("payload", {}) if record else {}
                tags = _extract_tags(payload)
                assets_out.append({
                    "asset_id": aid,
                    "scene_category": scene_categories.get(aid, ""),
                    "db_category": payload.get("category", ""),
                    "current_tags": tags,
                    "modelName": payload.get("modelName", ""),
                })

            return {
                "room_id": room_id,
                "room_name": target_room.get("name", "") or target_room.get("room_type", ""),
                "assets": assets_out,
                "count": len(assets_out),
            }


class QueryRenderTaskTool(BaseTool):
    """查询渲染任务状态"""
    name = "query_render_task"
    description = "查询指定渲染任务的状态和结果"

    async def execute(self, task_id: str, **kwargs) -> dict[str, Any]:
        try:
            result = await platform_client.query_viewport_render(task_id)
        except Exception as e:
            return {"error": f"查询渲染任务失败: {e}"}

        task_status = result.get("task_status")
        task_result = result.get("task_result", {})
        data = task_result.get("data", {}) if isinstance(task_result, dict) else {}

        return {
            "task_id": task_id,
            "task_status": task_status,
            "image_url": data.get("result_img_url", "") if isinstance(data, dict) else "",
            "room_name": data.get("room_name", "") if isinstance(data, dict) else "",
            "message": "渲染完成" if task_status == 3 else ("渲染失败" if task_status == 4 else "渲染中"),
        }


class SearchAssetsTool(BaseTool):
    """检索资产库中的资产"""
    name = "search_assets"
    description = (
        "检索资产库中的资产。支持两种方式：\n"
        "1. 条件过滤检索（推荐）：提供 filters 参数，如 {\"category\": \"tv\", \"styleList\": [\"法式风\"]}\n"
        "2. 语义检索：提供 query 参数（如\"白色电视柜\"），会基于语义相似度检索\n"
        "可用过滤字段：category（分类，如\"卫浴/浴室柜\"）、styleList（风格）、spaceList（空间）、"
        "Asset_Class（资产大类，如Cabinetry/Seating/Tables）、Tone_Level（色调等级）、"
        "Hue_category_dominant（主色调分类）、Mat_category_dominant（主材质分类）、"
        "Surface_Pattern（表面纹理）、Complexity（复杂度）\n"
        "filters 参数格式示例：{\"category\": \"卫浴/浴室柜\", \"styleList\": \"法式中古风\"}"
    )

    async def execute(
        self,
        query: str = "",
        filters: dict[str, Any] | None = None,
        limit: int = 10,
        **kwargs,
    ) -> dict[str, Any]:
        # 解析 filters
        parsed_filters: dict[str, Any] = {}
        if filters and isinstance(filters, dict):
            parsed_filters = filters

        # 如果没有 query，或者 query 为空字符串，使用纯过滤检索
        if not query or not query.strip():
            result = payload_service.search(filters=parsed_filters, limit=limit)
            results = result.get("items", [])
            items = [_extract_asset_summary(r) for r in results]
            return {"results": items, "count": len(items), "mode": "filter"}

        # 如果有 query，优先尝试语义检索（向量搜索）
        loop = asyncio.get_event_loop()
        try:
            results = await loop.run_in_executor(
                None,
                lambda: vector_service.search(
                    query=query,
                    filters=parsed_filters,
                    limit=limit,
                ),
            )
            mode = "semantic"
        except Exception as e:
            # 语义检索失败，降级为过滤检索
            result = payload_service.search(filters=parsed_filters, limit=limit)
            results = result.get("items", [])
            mode = "filter_fallback"

        items = [_extract_asset_summary(r) for r in results]
        return {"results": items, "count": len(items), "mode": mode}


def _extract_asset_summary(r: Any) -> dict[str, Any]:
    """从 Qdrant record (dict / object) 抽取 summary.

    适用于 payload_service.search (dict) 和 vector_service.search (dict/object 两种都可能).
    size 字段做"size.length / size_length" 双兜底, 因为 Qdrant payload 两种 key 风格都有.
    """
    if isinstance(r, dict):
        payload = r.get("payload", r)
    else:
        payload = getattr(r, "payload", {}) or {}
    return {
        "modelID": payload.get("modelID"),
        "modelName": payload.get("modelName"),
        "category": payload.get("category"),
        "styleList": payload.get("styleList"),
        "spaceList": payload.get("spaceList"),
        "size": {
            "length": payload.get("size.length") or payload.get("size_length"),
            "width": payload.get("size.width") or payload.get("size_width"),
            "height": payload.get("size.height") or payload.get("size_height"),
        },
    }


class ReplaceAssetTool(BaseTool):
    """替换场景中的资产并写入平台"""
    name = "replace_asset"
    description = (
        "替换场景中指定房间的某个资产。"
        "需要提供：room_id（房间ID）、new_model_id（新资产的modelID，来自search_assets结果）。"
        "old_asset_id 可选，提供旧资产的assetId进行精确匹配；"
        "如果不提供old_asset_id，则通过 category 在该房间中查找匹配的资产进行替换。"
        "工具会自动修改 structural_info 中的 rule_furniture._id 路径，"
        "调用平台写入接口保存，重建场景，并自动渲染默认3房（auto_render=True）。"
        "如果想一次替换多个资产后再一起渲染，可设 auto_render=False，最后手动调 batch_render。"
    )

    async def execute(
        self,
        room_id: str,
        new_model_id: str,
        old_asset_id: str = "",
        category: str = "",
        auto_render: bool = True,
        **kwargs,
    ) -> dict[str, Any]:
        conversation_id = kwargs.get("conversation_id", "")
        user_id = kwargs.get("user_id", "")

        async with AsyncSessionLocal() as db:
            session = await get_floor_plan_session(db, conversation_id, user_id)
            if not session or not session.scene_id:
                return {"error": "尚未完成场景搭建，无法替换资产"}

            scene_id = session.scene_id
            scene_version = session.scene_version or 1
            layout_id = session.layout_id or ""

            # 1. 从缓存获取 structural_info
            structural_info = await _get_scene_structural_info(session, db)
            if not structural_info:
                return {"error": "获取场景结构化数据失败，请确认场景已搭建完成"}

            # 2. 找到目标房间和资产，执行替换
            rooms = structural_info.get("rooms", []) if isinstance(structural_info, dict) else structural_info
            target_room = None
            target_asset_index = None
            old_raw_id = ""

            for room in rooms:
                if not isinstance(room, dict):
                    continue
                if room.get("_id") != room_id:
                    continue
                target_room = room
                rule_furniture = room.get("rule_furniture", [])

                # 优先通过 assetId 精确匹配
                if old_asset_id:
                    for i, rf in enumerate(rule_furniture):
                        if not isinstance(rf, dict):
                            continue
                        raw_id = rf.get("_id", "")
                        match = re.search(r"_(\d{10,})/", raw_id)
                        if match and match.group(1) == old_asset_id:
                            target_asset_index = i
                            old_raw_id = raw_id
                            break

                # 如果 assetId 未匹配，通过 category 模糊匹配
                if target_asset_index is None and category:
                    for i, rf in enumerate(rule_furniture):
                        if not isinstance(rf, dict):
                            continue
                        rf_cat = rf.get("category", "")
                        # 精确匹配或包含匹配
                        if rf_cat == category or category in rf_cat or rf_cat in category:
                            target_asset_index = i
                            old_raw_id = rf.get("_id", "")
                            break
                break

            if target_room is None:
                return {"error": f"未找到房间: {room_id}"}
            if target_asset_index is None:
                # 列出该房间所有可用资产帮助定位
                available = []
                for rf in target_room.get("rule_furniture", []):
                    if isinstance(rf, dict):
                        raw_id = rf.get("_id", "")
                        match = re.search(r"_(\d{10,})/", raw_id)
                        available.append(f"category={rf.get('category', '')}, assetId={match.group(1) if match else ''}")
                return {
                    "error": f"在房间 {room_id} 中未找到匹配的资产",
                    "available_assets": available,
                    "hint": "请使用 get_rooms 工具查看每个房间的资产列表，获取 assetId 或 category",
                }

            # 3. 构造新的 _id 路径
            # 平台 _id 格式: /Z/003Prod_Model_test_vrscene/{level1}/{level2}/{level3}/{level3}.vrscene
            # payload 中有 level1_folder, level2_folder, level3_folder 可直接拼接
            new_asset_payload = payload_service.get_asset(new_model_id)
            if not new_asset_payload:
                return {"error": f"在资产库中未找到 modelID: {new_model_id}"}

            new_payload = new_asset_payload.get("payload", {})
            new_path = _build_vrscene_id(new_payload.get("filePath", ""))
            if not new_path:
                return {"error": f"无法从资产 {new_model_id} 的 payload 构建平台路径，缺少 filePath"}

            # 4. 修改 structural_info
            target_room["rule_furniture"][target_asset_index]["_id"] = new_path

            # 5. 调用写入接口（同步返回，无需轮询）
            modified_structural_info_str = json.dumps(structural_info, ensure_ascii=False)

            try:
                write_result = await platform_client.write_layout_result(
                    structural_info=modified_structural_info_str,
                )
            except Exception as e:
                return {"error": f"写入布局结果失败: {e}"}

            if write_result.get("code") not in (0, 200):
                return {
                    "error": f"平台写入返回错误: {write_result.get('message', '')}",
                    "code": write_result.get("code"),
                }

            new_layout_id = write_result.get("layout_id", "")

            # 6. 更新数据库中的 layout_id 和 structural_info 缓存
            from app.floor_plan.service import update_floor_plan_session
            await update_floor_plan_session(
                db,
                session,
                layout_id=new_layout_id,
                scene_structural_info=json.dumps(structural_info, ensure_ascii=False),
            )

            base_result: dict[str, Any] = {
                "status": "success",
                "room_id": room_id,
                "old_asset_id": old_asset_id,
                "new_model_id": new_model_id,
                "old_path": old_raw_id,
                "new_path": new_path,
                "new_layout_id": new_layout_id,
            }

            # 7. ★ auto_render=True 默认串 build_scene + batch_render
            #    LLM 不需要再主动调 build_scene / batch_render, 1 次调用搞定替换+重建+渲染
            if not auto_render:
                base_result["message"] = (
                    f"已将房间 {room_id} 中的资产替换为 {new_model_id}，布局已写入平台。"
                    f"新 layout_id: {new_layout_id}。auto_render=False, 暂不重建场景。"
                )
                base_result["auto_render"] = False
                return base_result

            # 7a. 重建场景
            try:
                build_task_id = await platform_client.submit_build_scene(
                    layout_id=new_layout_id,
                    design_style=session.design_style or 0,
                )
            except Exception as e:
                base_result["build_scene_error"] = f"提交场景搭建失败: {e}"
                base_result["message"] = (
                    f"资产替换成功(layout_id: {new_layout_id})，但提交 build_scene 失败: {e}。"
                    f"请手动调用 build_scene 工具。"
                )
                return base_result

            try:
                build_poll = await poll_task(
                    platform_client, "build_scene", build_task_id,
                    max_retries=120, interval=5,
                )
            except Exception as e:
                base_result["build_scene_error"] = f"场景搭建失败: {e}"
                base_result["message"] = (
                    f"资产替换成功，build_scene 任务 {build_task_id} 搭建失败: {e}。"
                )
                return base_result

            build_data = build_poll.get("task_result", {}).get("data", {}) \
                if isinstance(build_poll, dict) else {}
            new_scene_id = build_data.get("scene_id", "") if isinstance(build_data, dict) else ""
            new_scene_version = build_data.get("scene_version", 1) if isinstance(build_data, dict) else 1
            new_viewports = build_data.get("viewports", []) if isinstance(build_data, dict) else []

            if not new_scene_id:
                base_result["build_scene_error"] = "场景搭建完成但未返回 scene_id"
                base_result["message"] = "资产替换成功，但 build_scene 未返回 scene_id，请手动检查。"
                return base_result

            # 7b. 拉取最新 scene_structural_info, 同步 DB + 派生缓存
            new_scene_structural_info: str | None = None
            try:
                refresh = await platform_client.get_structural_info(
                    new_scene_id, new_scene_version
                )
                if refresh.get("code") in (0, 200):
                    raw = refresh.get("data", {}).get("structural_info", "")
                    if raw:
                        new_scene_structural_info = raw
            except Exception:
                pass

            update_kwargs: dict[str, Any] = dict(
                scene_id=new_scene_id,
                scene_version=new_scene_version,
                scene_viewports=json.dumps(new_viewports, ensure_ascii=False) if new_viewports else session.scene_viewports,
                status="scene_done",
            )
            if new_scene_structural_info:
                update_kwargs["scene_structural_info"] = new_scene_structural_info
            await update_floor_plan_session(db, session, **update_kwargs)

            # 7c. ★ 同步派生缓存: room_assets_map + active_focus (只删不增)
            try:
                from app.floor_plan.service import sync_session_after_scene_rebuild
                await sync_session_after_scene_rebuild(
                    db, session, new_scene_structural_info or session.scene_structural_info or ""
                )
            except Exception as e:
                print(f"[REPLACE_ASSET] sync_session_after_scene_rebuild failed: {e}", flush=True)

            # 7d. ★ 立即渲染默认 3 房, 同时把 image_urls 写进 latest_render_images
            render_result: dict[str, Any] = {"rendered": False}
            try:
                from app.chat.agent.tools.batch_render import BatchRenderTool
                render_tool = BatchRenderTool()
                render_result = await render_tool.execute(
                    conversation_id=conversation_id,
                    user_id=user_id,
                )
                # 把成功渲染的 image_url 写入 latest_render_images (供 chat 用)
                if render_result.get("status") == "success":
                    image_urls = [
                        r["image_url"] for r in render_result.get("renders", [])
                        if r.get("success") and r.get("image_url")
                    ][:3]
                    if image_urls:
                        await update_floor_plan_session(
                            db, session,
                            latest_render_images=json.dumps(image_urls, ensure_ascii=False),
                        )
            except Exception as e:
                print(f"[REPLACE_ASSET] batch_render failed: {e}", flush=True)
                render_result = {"rendered": False, "error": str(e)}

            base_result["auto_render"] = True
            base_result["new_scene_id"] = new_scene_id
            base_result["new_scene_version"] = new_scene_version
            base_result["render"] = render_result
            base_result["message"] = (
                f"已将房间 {room_id} 中的资产替换为 {new_model_id}，"
                f"布局写入 (layout_id: {new_layout_id})，场景重建完成 (scene_id: {new_scene_id})，"
                f"渲染 {render_result.get('success_count', 0)}/{render_result.get('total_count', 0)} 张。"
            )
            return base_result


class BuildSceneTool(BaseTool):
    """基于 layout_id 重建场景，获取新的 scene_id"""
    name = "build_scene"
    description = (
        "基于 layout_id 重建场景，获取新的 scene_id 和视角列表。"
        "替换资产后必须调用此工具重建场景，否则渲染仍使用旧场景。"
        "工具会等待场景搭建完成后返回结果（约1-2分钟）。"
    )

    async def execute(self, conversation_id: str, **kwargs) -> dict[str, Any]:
        user_id = kwargs.get("user_id", "")
        async with AsyncSessionLocal() as db:
            session = await get_floor_plan_session(db, conversation_id, user_id)
            if not session:
                return {"error": "未找到会话"}

            layout_id = session.layout_id
            if not layout_id:
                return {"error": "当前会话没有 layout_id，请先完成布局识别或资产替换"}

            design_style = session.design_style or 0

            # 1. 提交场景搭建
            try:
                build_task_id = await platform_client.submit_build_scene(
                    layout_id=layout_id,
                    design_style=design_style,
                )
            except Exception as e:
                return {"error": f"提交场景搭建失败: {e}"}

            # 2. 轮询等待完成
            try:
                build_poll_result = await poll_task(
                    platform_client,
                    "build_scene",
                    build_task_id,
                    max_retries=120,
                    interval=5,
                )
            except Exception as e:
                return {"error": f"场景搭建失败: {e}"}

            # 3. 提取结果
            build_task_result = build_poll_result.get("task_result", {})
            build_data = build_task_result.get("data", {}) if isinstance(build_task_result, dict) else {}
            new_scene_id = build_data.get("scene_id", "")
            new_scene_version = build_data.get("scene_version", 1)
            new_viewports = build_data.get("viewports", [])

            if not new_scene_id:
                return {"error": "场景搭建完成但未返回 scene_id"}

            # 4. ★ 用新的 scene_id 重新拉取 structural_info 并写入缓存
            #    原因: 场景重建后, 平台上的 rule_furniture._id 可能被分配了新的
            #    asset_id 编号 (不同于 replace_asset 时写入的), 后续 get_room_assets
            #    必须以最新场景为准, 否则会把旧 asset_id 错认为"还在场上"
            new_scene_structural_info: str | None = None
            try:
                refresh_result = await platform_client.get_structural_info(
                    new_scene_id, new_scene_version
                )
                if refresh_result.get("code") in (0, 200):
                    raw = refresh_result.get("data", {}).get("structural_info", "")
                    if raw:
                        new_scene_structural_info = raw
            except Exception as e:
                # 刷新失败不能阻断 build_scene 本身, 但要明确告诉调用方
                print(f"[BUILD_SCENE] structural_info refresh failed: {e}", flush=True)

            # 5. 更新数据库 (scene_id/version/viewports 强制更新, structural_info 优先用新拉的,
            #    拉失败则兜底保留旧的 scene_structural_info)
            from app.floor_plan.service import (
                update_floor_plan_session,
                sync_session_after_scene_rebuild,
            )
            update_kwargs: dict[str, Any] = dict(
                scene_id=new_scene_id,
                scene_version=new_scene_version,
                scene_viewports=json.dumps(new_viewports, ensure_ascii=False) if new_viewports else session.scene_viewports,
                status="scene_done",
            )
            if new_scene_structural_info:
                update_kwargs["scene_structural_info"] = new_scene_structural_info
            await update_floor_plan_session(db, session, **update_kwargs)

            # 5b. ★ 场景重建后, 同步派生缓存: room_assets_map + active_focus (只删不增)
            try:
                await sync_session_after_scene_rebuild(
                    db, session, new_scene_structural_info or session.scene_structural_info or ""
                )
            except Exception as e:
                print(f"[BUILD_SCENE] sync_session_after_scene_rebuild failed: {e}", flush=True)

            viewport_names = [v.get("name", "") for v in new_viewports] if new_viewports else []
            msg_parts = [
                f"场景重建完成。新 Scene ID: {new_scene_id}（版本 {new_scene_version}）",
                f"可用视角: {', '.join(viewport_names) if viewport_names else '无'}",
            ]
            if new_scene_structural_info:
                msg_parts.append("scene_structural_info 已刷新")
            else:
                msg_parts.append("⚠️ scene_structural_info 刷新失败, 仍用旧缓存, 建议重新跑一次")

            return {
                "status": "success",
                "scene_id": new_scene_id,
                "scene_version": new_scene_version,
                "layout_id": layout_id,
                "viewports": viewport_names,
                "structural_info_refreshed": bool(new_scene_structural_info),
                "message": "。".join(msg_parts) + "。现在可以调用 render_viewport 渲染查看效果。",
            }


def _build_vrscene_id(filePath: str) -> str:
    """data 体系 filePath → Qdrant 平台 _id。

    规则:
      1. 固定根替换: /data1/khh/ai_design/NAS/003Prod_Model_test_vrscene/
         => /Z/003Prod_Model_test_vrscene/, 中段保持
      2. 后缀兜底: 若源端是 .max, 统一转成 .vrscene
    """
    if not filePath or "003Prod_Model_test_vrscene" not in filePath:
        return ""
    path = filePath.replace(
        "/data1/khh/ai_design/NAS/003Prod_Model_test_vrscene/",
        "/Z/003Prod_Model_test_vrscene/",
    )
    # 统一后缀为 .vrscene
    if "." in path:
        path = path.rsplit(".", 1)[0] + ".vrscene"
    return path
