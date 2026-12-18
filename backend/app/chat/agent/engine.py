from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, AsyncGenerator

from app.chat.agent.llm import agent_llm
from app.config import settings
from app.chat.agent.prompts import SYSTEM_PROMPT, build_tool_definitions
from app.chat.agent.router import route_intent, INTENT_STYLE_MATCH, INTENT_QUERY, INTENT_CHAT
from app.chat.agent.schemas import AgentState, AgentStep, StepType
from app.chat.agent.tools import (
    create_tool_registry,
    GetFloorPlanStatusTool,
    GetRoomsTool,
    GetSceneViewportsTool,
    QueryRenderTaskTool,
    GetRoomAssetsTool,
    SearchAssetsTool,
    ReplaceAssetTool,
    BuildSceneTool,
    StyleMatchTool,
    BatchRenderTool,
)
from app.chat.agent.tools.style_match.shared.image_understand import (
    format_reference_image_description,
    understand_reference_images,
)
from app.chat.agent.tools.style_match.shared.reference_schema import (
    has_reference_retrieval_features,
    is_usable_reference,
    parse_reference_context,
    text_dimension_overrides,
)

logger = logging.getLogger(__name__)

# 匹配渲染结果图片 URL 的模式（volces TOS 域名 + 签名参数）
_RENDER_URL_PATTERN = re.compile(
    r'https?://[^\s\]"\'\)]+volces\.com[^\s\]"\'\)]*X-Amz-Signature=[^\s\]"\'\)]+',
    re.IGNORECASE,
)

# 匹配 LLM 编造的假图片 URL（example.com、placeholder 等非真实域名）
_FAKE_URL_PATTERN = re.compile(
    r'!\[.*?\]\(https?://(?:example\.com|placeholder|fake|dummy)[^\s\)]*\)',
    re.IGNORECASE,
)

# 房间 room_id → 显示名称
_ROOM_DISPLAY_NAMES = {
    "livingroom_0": "客厅",
    "bedroom_0": "主卧",
    "bedroom_1": "次卧",
    "bedroom_2": "书房",
    "kitchen_0": "厨房",
    "diningroom_0": "餐厅",
    "bathroom_0": "卫生间",
    "balcony_0": "阳台",
    "study_0": "书房",
}


def _sanitize_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """清理对话历史：将之前的渲染图片 URL 替换为占位符，防止 LLM 复制旧 URL 编造结果。"""
    sanitized = []
    for msg in messages:
        m = dict(msg)
        role = m.get("role", "")
        if role == "assistant":
            content = m.get("content", "")
            if isinstance(content, str) and _RENDER_URL_PATTERN.search(content):
                content = _RENDER_URL_PATTERN.sub(
                    "[之前的渲染图片已过期，如需查看请重新渲染]", content
                )
                m["content"] = content
        sanitized.append(m)
    return sanitized


def _extract_last_user_message(messages: list[dict[str, Any]]) -> str:
    """从消息列表中提取最后一条用户消息的文本部分.

    兼容多模态格式(OpenAI content list): 只取 type=text 的文本拼接,
    避免把 base64 图片数据 stringify 后塞进路由 prompt.
    """
    for msg in reversed(messages):
        if msg.get("role") == "user":
            content = msg.get("content", "")
            if isinstance(content, list):
                texts = [
                    item.get("text", "")
                    for item in content
                    if isinstance(item, dict) and item.get("type") == "text"
                ]
                return " ".join(texts).strip()
            return content if isinstance(content, str) else str(content)
    return ""


def _extract_last_user_images(
    messages: list[dict[str, Any]], limit: int = 3
) -> list[dict[str, Any]]:
    """提取最后一条用户消息中的参考图，按上传顺序最多返回三张。"""
    for msg in reversed(messages):
        if msg.get("role") == "user":
            content = msg.get("content", "")
            if isinstance(content, list):
                return [
                    item for item in content
                    if isinstance(item, dict) and item.get("type") == "image_url"
                ][:limit]
            return []
    return []


def _extract_last_user_image(messages: list[dict[str, Any]]) -> dict[str, Any] | None:
    """兼容旧测试/调用方：返回最后一条用户消息的第一张图。"""
    images = _extract_last_user_images(messages, limit=1)
    return images[0] if images else None


_REFERENCE_ONLY_WORDS = re.compile(
    r"(按|照|参考|根据|跟|像|和|用|把|将|这个|这种|这样|其中|图中|图片|参考图|效果|风格|搭配|来|做|一下|调整|替换|改成|的|我|想|要|请|帮我|给我|看看|房间|空间|客厅|卧室|主卧|次卧|餐厅|书房|厨房|家具|资产|一套|整体|全部|都|也|，|。|、|！|？|\s)+",
    re.IGNORECASE,
)


def _has_independent_text_constraints(text: str) -> bool:
    """图片失败后，判断文字本身是否仍足以安全驱动搭配。"""
    if text_dimension_overrides(text):
        return True
    # 明确的空间/形态偏好即使没有精确风格标签，也可交给 D2 语义链路处理。
    semantic_cues = (
        "温暖", "温馨", "清爽", "自然", "柔和", "冷淡", "安静", "明亮",
        "轻盈", "厚重", "拥挤", "宽敞", "通透", "低矮", "圆润", "纤细",
    )
    if any(cue in text for cue in semantic_cues):
        return True
    remaining = _REFERENCE_ONLY_WORDS.sub("", text or "")
    return len(remaining.strip()) >= 4


def _text_has_room_constraint(text: str) -> bool:
    low = (text or "").lower()
    room_cues = (
        "客厅", "卧室", "主卧", "次卧", "餐厅", "书房", "厨房", "卫生间", "阳台",
        "livingroom", "bedroom", "diningroom", "study", "kitchen", "bathroom", "balcony",
    )
    return any(cue in low for cue in room_cues)


def _extract_floor_plan_context(messages: list[dict[str, Any]]) -> str:
    """从 system 消息中提取户型图上下文"""
    for msg in messages:
        if msg.get("role") == "system":
            content = msg.get("content", "")
            if isinstance(content, str) and "户型图状态" in content:
                return content
    return ""


class AgentEngine:
    """路由驱动的 Agent 引擎

    流程：
    1. 意图路由：LLM 只负责理解意图+提取参数
    2. 代码根据路由结果决定执行路径：
       - style_match → 代码直接调 style_match + batch_render，LLM 只做 final_answer
       - query → LLM 自主调查询工具
       - chat → LLM 直接回答
    """

    def __init__(self) -> None:
        self.tool_registry = create_tool_registry()
        self.tool_registry.register(GetFloorPlanStatusTool())
        self.tool_registry.register(GetRoomsTool())
        self.tool_registry.register(GetSceneViewportsTool())
        self.tool_registry.register(QueryRenderTaskTool())
        self.tool_registry.register(GetRoomAssetsTool())
        self.tool_registry.register(SearchAssetsTool())
        self.tool_registry.register(ReplaceAssetTool())
        self.tool_registry.register(BuildSceneTool())
        self.tool_registry.register(StyleMatchTool())
        self.tool_registry.register(BatchRenderTool())
        self.tool_definitions = build_tool_definitions()

    async def execute_stream(
        self,
        messages: list[dict[str, Any]],
        conversation_id: str = "",
        user_id: str = "",
    ) -> AsyncGenerator[dict[str, Any], None]:
        """流式执行，路由驱动"""
        yield {"type": "start"}

        messages = _sanitize_messages(messages)

        # 提取用户消息、户型图上下文和参考图
        user_message = _extract_last_user_message(messages)
        original_user_message = user_message
        floor_plan_context = _extract_floor_plan_context(messages)
        reference_images = _extract_last_user_images(messages)
        room_click = re.match(r'^我选中了房间"([a-zA-Z0-9_-]+)"', user_message)
        if settings.LOCAL_DEMO and room_click and not reference_images:
            async for event in self._describe_demo_room(room_click[1], conversation_id, user_id):
                yield event
            return
        reference_understanding: dict[str, Any] | None = None
        reference_effective = False
        vision_unavailable = False

        # ===== State 0: 参考图视觉理解 =====
        # 只调用一次 VL, 把图片描述拼接到 user_message 中,
        # 后续 Stage 1 / 路由 LLM 都基于文本描述工作, 不再重复传 base64 图.
        if reference_images:
            if settings.LOCAL_DEMO and not settings.VL_API_KEY:
                message = "本地演示尚未接入视觉模型，无法识别参考图。请用文字描述，或配置视觉模型后重试。"
                yield {"type": "content_delta", "delta": message}
                yield {"type": "complete", "content": message, "finish_reason": "stop"}
                return
            reference_understanding = await understand_reference_images(reference_images)
            vision_unavailable = settings.LOCAL_DEMO and "vision_model_error" in str(
                reference_understanding.get("error_message", "")
            )
            reference_understanding["analysed_at"] = datetime.now(timezone.utc).isoformat()
            reference_understanding["model"] = agent_llm.model
            await self._persist_reference_understanding(
                conversation_id, user_id, reference_understanding
            )
            # 该事件只包含标准字段和诊断，不包含 base64/上传URL。
            yield {
                "type": "reference_image_understanding",
                "result": reference_understanding,
            }

            image_desc = format_reference_image_description(reference_understanding)
            reference_effective = bool(
                image_desc
                and is_usable_reference(reference_understanding)
                and has_reference_retrieval_features(reference_understanding)
            )
            if reference_effective:
                user_message = (
                    f"{original_user_message}\n\n{image_desc}".strip()
                    if original_user_message
                    else image_desc
                )
                logger.info(
                    "[engine] reference image understood: status=%s category=%s style=%s",
                    reference_understanding.get("status"),
                    reference_understanding.get("furniture_type"),
                    reference_understanding.get("style"),
                )
                if (
                    not original_user_message
                    and reference_understanding.get("room_guess") == "unknown"
                ):
                    ask_room = (
                        "参考图特征已识别，但无法可靠判断要应用到哪个房间。"
                        "请补充目标房间，例如“客厅按这张图搭配”。"
                    )
                    yield {"type": "content_delta", "delta": ask_room}
                    yield {
                        "type": "complete",
                        "content": ask_room,
                        "finish_reason": "stop",
                    }
                    return
            elif vision_unavailable:
                message = "当前视觉模型不可用，未读取参考图，也未修改场景。可先用文字指定房间、家具和风格，或在模型服务恢复后重试。"
                yield {"type": "content_delta", "delta": message}
                yield {"type": "complete", "content": message, "finish_reason": "stop"}
                return
            elif _has_independent_text_constraints(original_user_message):
                # 明确告知调用方已降级，但继续使用用户文字，不再强制走参考图路径。
                yield {
                    "type": "reference_image_warning",
                    "message": "参考图未提取到足够稳定的检索特征，本次已降级为纯文字搭配。",
                    "error_code": reference_understanding.get("error_code", "insufficient_features"),
                }
                user_message = original_user_message
            else:
                error_message = (
                    "这张参考图暂时没有识别出足够稳定的风格、颜色或材质特征，"
                    "为避免误改场景，本次没有执行搭配。请重新上传清晰图片，"
                    "或补充文字说明目标风格、颜色或材质。"
                )
                yield {"type": "content_delta", "delta": error_message}
                yield {
                    "type": "complete",
                    "content": error_message,
                    "finish_reason": "stop",
                }
                return

        # ===== 第一步：意图路由 =====
        try:
            if reference_effective:
                # 用户上传参考图时, 强制走 style_match, 由拼接后的 user_message 驱动后续流程
                logger.info("[engine] reference image detected, force style_match")
                print("[ENGINE] reference image detected, force style_match", flush=True)
                guessed_room = str((reference_understanding or {}).get("room_guess") or "")
                route_result = {
                    "intent": INTENT_STYLE_MATCH,
                    "style": user_message,
                    # 用户文字点名房间时必须优先，Stage 1 会依据当前句定位；
                    # 只有文字未给房间时才采用视觉 room_guess。
                    "rooms": (
                        [guessed_room]
                        if guessed_room
                        and guessed_room != "unknown"
                        and not _text_has_room_constraint(original_user_message)
                        else []
                    ),
                }
            elif settings.LOCAL_DEMO and not settings.VL_API_KEY:
                from app.local_demo import route_text

                route_result = route_text(user_message)
            else:
                route_result = await route_intent(user_message, floor_plan_context)

            if settings.LOCAL_DEMO and route_result.get("model_unavailable"):
                from app.local_demo import route_text

                route_result = {**route_text(user_message), "local_rules": True}

            intent = route_result.get("intent", INTENT_CHAT)
            logger.info(f"[engine] route result: intent={intent}, route={route_result}")
            print(f"[ENGINE] route result: intent={intent}, route={route_result}", flush=True)
            # 把 router 抽到的 rooms 透传给上层, 房间状态由 active_focus_json 维护
            # (★ 旧 selected_room_id 已删, 不再做自动回写)
            # ★ categories 字段已删: router 是轻量分类器不抽 cat, style_match Stage 1 LLM #0 自己抽
            yield {
                "type": "route_intent",
                "intent": intent,
                "rooms": route_result.get("rooms") or [],
            }
        except Exception as e:
            logger.error(f"[engine] route_intent failed: {e}, fallback to query")
            print(f"[ENGINE] route_intent failed: {e}, fallback to query", flush=True)
            route_result = {"intent": INTENT_QUERY}
            intent = INTENT_QUERY

        # 安全网：路由为 chat 但户型图已搭建完成时，降级为 query
        # 避免路由误分类导致用户在 scene_done 状态下无法调工具
        if (
            intent == INTENT_CHAT and "场景搭建完成" in floor_plan_context
            and not (settings.LOCAL_DEMO and (not settings.VL_API_KEY or route_result.get("local_rules")))
        ):
            logger.info(f"[engine] chat intent with scene_done, fallback to query")
            intent = INTENT_QUERY

        # ===== 第二步：根据意图执行 =====
        if intent == INTENT_STYLE_MATCH:
            async for event in self._execute_style_match(
                messages, conversation_id, user_id, route_result, user_message
            ):
                yield event
        elif intent == INTENT_QUERY:
            async for event in self._execute_query(
                messages, conversation_id, user_id, route_result
            ):
                yield event
        elif settings.LOCAL_DEMO and (not settings.VL_API_KEY or route_result.get("local_rules")):
            message = "模型当前不可用。可在完成场景搭建后使用本地文字搭配，例如：把客厅的沙发和地毯换成奶油风。"
            yield {"type": "content_delta", "delta": message}
            yield {"type": "complete", "content": message, "finish_reason": "stop"}
        else:
            async for event in self._execute_chat(
                messages, conversation_id, user_id
            ):
                yield event

    async def _describe_demo_room(self, room_id: str, conversation_id: str, user_id: str):
        from app.database.postgres import AsyncSessionLocal
        from app.floor_plan.service import get_floor_plan_session
        from app.local_demo import DemoPlatform

        async with AsyncSessionLocal() as db:
            session = await get_floor_plan_session(db, conversation_id, user_id)
            scene_id = session.scene_id if session else None
        if not scene_id:
            content = "请先完成场景搭建，再点击房间查看整间效果图。"
        else:
            try:
                room = await DemoPlatform().room_preview(scene_id, room_id)
                name = room["name"]
                content = f"**{name} · 当前效果**\n\n![{name}整间房预览]({room['url']})"
                preview = "基于户型轮廓的本地三维预览" if room["geometry"] else "本地搭配预览"
                content += f"\n\n{preview}，未修改场景。"
                if room["has_furniture"]:
                    content += "可以直接说想替换的家具，例如「把地毯换成奶油风」。"
                else:
                    content += "这个房间还没有布置可替换资产。"
            except (OSError, ValueError):
                logger.exception("Failed to preview local room %s", room_id)
                content = "暂时无法生成该房间的预览，请重试。"
        yield {"type": "content_delta", "delta": content}
        yield {"type": "complete", "content": content, "finish_reason": "stop"}

    async def _execute_style_match(
        self,
        messages: list[dict[str, Any]],
        conversation_id: str,
        user_id: str,
        route_result: dict[str, Any],
        user_message: str = "",
    ) -> AsyncGenerator[dict[str, Any], None]:
        """style_match 路径：代码直接调工具，LLM 只做总结

        流程：style_match → batch_render → final_answer（LLM 总结）
        """
        # Stage 1 / 1.5 必须使用用户原话；路由只负责分类，改写后的 style
        # 可能漏家具或凭空补风格。参考图结构描述已包含在 user_message 中。
        style = user_message or route_result.get("style") or ""
        rooms = route_result.get("rooms") or []

        # 1. 调用 style_match
        # ★ categories 删了: Router LLM 是轻量分类器, 不抽 cat, style_match Stage 1 LLM #0 自己抽
        style_match_args = {
            "style": style,
            "conversation_id": conversation_id,
            "user_id": user_id,
            "reference_driven": bool(parse_reference_context(style)),
        }
        local_rules = settings.LOCAL_DEMO and (not settings.VL_API_KEY or route_result.get("local_rules"))
        if local_rules:
            style_match_args["local_rules"] = True
        # Router 只做意图分类，未掌握平台真实 room_id；房间选择统一交给
        # Stage 1（它能读取真实 viewport 显示名），避免路由编造 ID 提前过滤。

        yield {"type": "tool_call_start", "tool_name": "style_match"}
        try:
            sm_result = await self.tool_registry.execute_tool("style_match", style_match_args)
        except Exception as e:
            logger.error(f"[engine] style_match exception: {e}")
            print(f"[ENGINE] style_match exception: {e}", flush=True)
            sm_result = {"error": f"搭配工具执行异常: {e}"}
        yield {"type": "tool_call_result", "tool_name": "style_match", "result": sm_result}

        logger.info(f"[engine] style_match result: status={sm_result.get('status')}, error={sm_result.get('error')}")
        print(f"[ENGINE] style_match result: status={sm_result.get('status')}, error={sm_result.get('error')}", flush=True)

        # 如果 style_match 失败，直接返回错误
        if sm_result.get("error"):
            advice = "（当前仅使用本地规则，请明确指定房间和家具。）" if local_rules else ""
            message = f"搭配执行失败：{sm_result['error']}{advice}"
            yield {"type": "content_delta", "delta": message}
            yield {"type": "complete", "content": message, "finish_reason": "stop"}
            return

        # 如果 style_match 未产生任何替换，直接告知用户，不再渲染
        if sm_result.get("status") == "no_change":
            no_change_msg = sm_result.get("message", "未找到合适的替换资产，当前布局已符合要求。")
            loop_details = sm_result.get("loop_details", [])
            # 构建详细的未替换原因说明
            detail_lines = (["模型当前不可用，本次仅使用本地文字规则。", no_change_msg]
                            if local_rules else [no_change_msg])
            if loop_details:
                detail_lines.append("\n各资产检索情况：")
                for detail in loop_details:
                    room = detail.get("room_id", "")
                    cat = detail.get("category", "")
                    history = detail.get("search_history", [])
                    total_candidates = sum(h.get("candidates_count", 0) for h in history)
                    detail_lines.append(f"- {room}/{cat}: 检索了 {len(history)} 轮，共找到 {total_candidates} 个候选，均未满足需求")
            full_msg = "\n".join(detail_lines)
            yield {"type": "content_delta", "delta": full_msg}
            yield {"type": "complete", "content": full_msg, "finish_reason": "stop"}
            return

        if settings.LOCAL_DEMO:
            from app.local_demo import DemoPlatform, furniture_name, generated_product, product_image_url

            replacements = sm_result.get("replacements", [])
            content = f"已替换 {len(replacements)} 件家具，房间布局和其他家具保持不变。"
            if local_rules:
                content = "模型当前不可用，本次由本地文字规则完成。\n\n" + content
            if replacements:
                demo = DemoPlatform()
                for room_id in dict.fromkeys(item["room_id"] for item in replacements):
                    try:
                        room = await demo.room_preview(sm_result["scene_id"], room_id)
                    except (OSError, ValueError):
                        logger.exception("Failed to preview updated local room %s", room_id)
                        content += "\n\n替换已保存，预览暂未生成。可点击房间重试。"
                        continue
                    content += f"\n\n**{room['name']} · 替换后**\n\n![{room['name']}替换后整图]({room['url']})"
                    if room["geometry"]:
                        content += "\n\n*本地三维预览，家具使用简化模型。*"
                content += "\n\n*本地搭配预览*"
            trace = sm_result.get("pipeline_trace", {})
            reference = trace.get("reference_understanding", {})
            if reference:
                features = [
                    furniture_name(reference.get("furniture_type") or ""),
                    reference.get("style") or "",
                    *(reference.get("dominant_colors") or [])[:1],
                    *(reference.get("dominant_materials") or [])[:1],
                ]
                content += "\n\n**参考图识别：** " + " · ".join(filter(None, features))
                dimensions = {"core_category": "品类", "main_color": "颜色", "material": "材质", "style": "风格"}
                hits = trace.get("reference_evidence", {}).get("hit_dimensions", [])
                if hits:
                    content += "\n\n**选中资产标签命中：** " + "、".join(dimensions[h] for h in hits if h in dimensions)
            for item in replacements:
                model_id = item["model_id"]
                image_url = product_image_url(model_id)
                room_id = item["room_id"]
                room = _ROOM_DISPLAY_NAMES.get(room_id, "书房" if room_id == "flex_room_0" else room_id)
                category = furniture_name(item["category"])
                source = "AI 生成演示图" if generated_product(model_id) else "原始商品资料图"
                content += f"\n\n**{room} · {category}**：{item['model_name']}（编号 `{model_id}` · {source}）"
                if image_url:
                    content += f" · [单品图]({image_url})"
            if trace.get("missing_product_note"):
                content += f"\n\n{trace['missing_product_note']}"
            yield {"type": "complete", "content": content, "finish_reason": "stop"}
            return

        # 2. 调用 batch_render
        render_args = {
            "conversation_id": conversation_id,
            "user_id": user_id,
        }
        if rooms:
            render_args["rooms"] = rooms

        yield {"type": "tool_call_start", "tool_name": "batch_render"}
        try:
            br_result = await self.tool_registry.execute_tool("batch_render", render_args)
        except Exception as e:
            logger.error(f"[engine] batch_render exception: {e}")
            print(f"[ENGINE] batch_render exception: {e}", flush=True)
            br_result = {"error": f"渲染工具执行异常: {e}"}
        yield {"type": "tool_call_result", "tool_name": "batch_render", "result": br_result}

        print(f"[ENGINE] batch_render result keys: {list(br_result.keys()) if isinstance(br_result, dict) else type(br_result)}", flush=True)
        print(f"[ENGINE] batch_render status={br_result.get('status')}, error={br_result.get('error')}", flush=True)
        print(f"[ENGINE] batch_render full result: {json.dumps(br_result, ensure_ascii=False)}", flush=True)

        # batch_render 失败时，直接返回搭配结果（不含渲染图）
        if br_result.get("error"):
            logger.warning(f"[engine] batch_render failed: {br_result['error']}")
            fallback_msg = f"搭配完成，共替换 {len(sm_result.get('replacements', []))} 件家具，但渲染失败：{br_result['error']}"
            yield {"type": "content_delta", "delta": fallback_msg}
            yield {"type": "complete", "content": fallback_msg, "finish_reason": "stop"}
            return

        # 收集真实渲染 URL
        verified_urls: set[str] = set()
        br_result_str = json.dumps(br_result, ensure_ascii=False)
        for url_match in _RENDER_URL_PATTERN.finditer(br_result_str):
            verified_urls.add(url_match.group(0))

        logger.info(f"[engine] batch_render result: status={br_result.get('status')}, "
                     f"renders_count={len(br_result.get('renders') or br_result.get('results') or [])}, "
                     f"verified_urls_count={len(verified_urls)}")
        if verified_urls:
            logger.info(f"[engine] verified_urls sample: {list(verified_urls)[:2]}")

        # 3. LLM 总结（LLM 只写文字，图片由代码追加）
        # 构建总结 prompt
        replacements = sm_result.get("replacements", [])
        replacement_summary = "\n".join(
            f"- {r.get('room_id', '')} {r.get('category', '')}: {r.get('new_name', '')}"
            for r in replacements
        )

        # 按房间聚合替换信息，用于给每张渲染图配 caption
        replacements_by_room: dict[str, list[dict[str, Any]]] = {}
        for r in replacements:
            replacements_by_room.setdefault(r.get("room_id", ""), []).append(r)

        # 构建真实图片的 markdown（代码拼接，不让 LLM 碰 URL）
        real_images_md = ""
        renders = br_result.get("renders") or br_result.get("results") or []
        success_renders = [r for r in renders if r.get("success") and r.get("image_url")]
        print(f"[ENGINE] renders count={len(renders)}, success_renders count={len(success_renders)}", flush=True)
        for r in success_renders:
            url = r["image_url"]
            room_id = r.get("room_id", "")
            room_name = r.get("viewport_name") or _ROOM_DISPLAY_NAMES.get(room_id, room_id)
            vp_name = r.get("viewport_name", "")

            room_replacements = replacements_by_room.get(room_id, [])
            if room_replacements:
                change_lines = [
                    f"已将{r.get('category', '家具')}替换为「{r.get('new_name') or r.get('model_name') or '新资产'}」"
                    for r in room_replacements
                ]
                change_text = "；".join(change_lines)
            else:
                change_text = "未做调整"

            real_images_md += f"\n\n**{room_name} ({room_id})**\n{change_text}\n![{vp_name}]({url})"
        print(f"[ENGINE] real_images_md length={len(real_images_md)}", flush=True)
        summary_prompt = f"""基于以下搭配和渲染结果，用专业室内设计师的口吻给用户一个简洁的总结。

## 用户需求
{style}

## 搭配结果
共替换 {len(replacements)} 件家具：
{replacement_summary}

## 渲染结果
成功渲染 {len(success_renders)} 个视角

要求：
1. 简洁专业，2-3句话总结搭配要点
2. 不要输出任何图片URL或markdown图片语法，图片会自动追加
3. 不要反问，不要建议重新操作
4. 不要编造任何URL"""

        # 调用 LLM 生成总结
        try:
            summary_messages = [
                {"role": "system", "content": "你是专业室内设计师，简洁专业地总结搭配结果。不要输出图片URL。"},
                {"role": "user", "content": summary_prompt},
            ]
            response = agent_llm.client.chat.completions.create(
                model=agent_llm.model,
                messages=summary_messages,
                temperature=0.5,
                max_tokens=1024,
                stream=True,
            )

            full_content = ""
            for chunk in response:
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                if delta.content:
                    full_content += delta.content
                    yield {"type": "content_delta", "delta": delta.content}

            # 清除 LLM 可能编造的假 URL
            full_content = _FAKE_URL_PATTERN.sub("", full_content)
            # 清除 LLM 输出的任何图片 markdown（真实图片由代码追加）
            full_content = re.sub(r'!\[.*?\]\(https?://[^\s\)]+\)', '', full_content)
            full_content = full_content.rstrip()

            # 追加真实渲染图片
            if real_images_md:
                full_content += "\n" + real_images_md

            yield {"type": "complete", "content": full_content, "finish_reason": "stop"}

        except Exception as e:
            logger.error(f"[engine] summary LLM failed: {e}")
            # 兜底：直接输出替换摘要 + 真实图片
            fallback = f"搭配完成，共替换 {len(replacements)} 件家具。"
            if real_images_md:
                fallback += "\n" + real_images_md
            yield {"type": "complete", "content": fallback, "finish_reason": "stop"}

    async def _execute_query(
        self,
        messages: list[dict[str, Any]],
        conversation_id: str,
        user_id: str,
        route_result: dict[str, Any] | None = None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        """query 路径：LLM 自主调查询工具，但必须调 final_answer

        短路: 如果 router 已经判定 query_type=render, 直接调 batch_render, 不进 LLM 循环.
        原因: 用户说"渲染XX"只想看当前 scene 视角, 不想被 LLM 误触发 style_match.
        """
        # 短路: query_type=render 直接调 batch_render, 不让 LLM 自主选工具
        if route_result and route_result.get("query_type") == "render":
            rooms = route_result.get("rooms") or []
            async for event in self._execute_render_only(
                messages, conversation_id, user_id, rooms
            ):
                yield event
            return

        state = AgentState(max_rounds=10)
        verified_urls: set[str] = set()
        render_tool_called = False

        while not state.is_complete and state.current_round < state.max_rounds:
            state.current_round += 1

            try:
                kwargs: dict[str, Any] = {
                    "model": agent_llm.model,
                    "messages": messages,
                    "temperature": 0.6,
                    "max_tokens": 4096,
                    "stream": True,
                    "tools": self.tool_definitions,
                    "tool_choice": "auto",
                }

                stream = agent_llm.client.chat.completions.create(**kwargs)

                full_content = ""
                content_deltas: list[str] = []
                tool_calls_buffer: list[dict] = []
                finish_reason = None

                for chunk in stream:
                    if not chunk.choices:
                        continue
                    choice = chunk.choices[0]
                    delta = choice.delta

                    if delta.content:
                        full_content += delta.content
                        content_deltas.append(delta.content)

                    if delta.tool_calls:
                        for tc in delta.tool_calls:
                            idx = tc.index
                            while len(tool_calls_buffer) <= idx:
                                tool_calls_buffer.append({"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                            if tc.id:
                                tool_calls_buffer[idx]["id"] = tc.id
                            if tc.function and tc.function.name:
                                tool_calls_buffer[idx]["function"]["name"] = tc.function.name
                            if tc.function and tc.function.arguments:
                                tool_calls_buffer[idx]["function"]["arguments"] += tc.function.arguments

                    if choice.finish_reason:
                        finish_reason = choice.finish_reason
                        break

                # LLM 调用了工具
                if finish_reason == "tool_calls" and tool_calls_buffer:
                    if content_deltas:
                        yield {"type": "thinking", "text": "".join(content_deltas)}

                    assistant_msg: dict[str, Any] = {"role": "assistant"}
                    if full_content:
                        assistant_msg["content"] = full_content
                    assistant_msg["tool_calls"] = [
                        {
                            "id": tc["id"],
                            "type": "function",
                            "function": {
                                "name": tc["function"]["name"],
                                "arguments": tc["function"]["arguments"],
                            },
                        }
                        for tc in tool_calls_buffer
                    ]
                    messages.append(assistant_msg)

                    for tc in tool_calls_buffer:
                        tool_name = tc["function"]["name"]
                        try:
                            args = json.loads(tc["function"]["arguments"])
                        except (json.JSONDecodeError, TypeError):
                            args = {}

                        args["conversation_id"] = conversation_id
                        args["user_id"] = user_id

                        if tool_name == "batch_render":
                            render_tool_called = True

                        state.steps.append(AgentStep(
                            step_type=StepType.TOOL_CALL,
                            tool_name=tool_name,
                            tool_args=args,
                            round_number=state.current_round,
                        ))

                        yield {"type": "tool_call_start", "tool_name": tool_name}
                        result = await self.tool_registry.execute_tool(tool_name, args)

                        result_str = json.dumps(result, ensure_ascii=False)
                        for url_match in _RENDER_URL_PATTERN.finditer(result_str):
                            verified_urls.add(url_match.group(0))

                        state.steps.append(AgentStep(
                            step_type=StepType.TOOL_RESULT,
                            tool_name=tool_name,
                            tool_result=result,
                            round_number=state.current_round,
                        ))

                        yield {"type": "tool_call_result", "tool_name": tool_name, "result": result}

                        result_content = json.dumps(result, ensure_ascii=False, default=str)
                        if len(result_content) > 4000:
                            result_content = result_content[:4000] + "...(truncated)"

                        messages.append({
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "name": tool_name,
                            "content": result_content,
                        })

                        if result.get("is_final"):
                            answer = result.get("answer", "")
                            answer = self._validate_render_urls(answer, verified_urls, render_tool_called)
                            state.final_answer = answer
                            state.is_complete = True
                            yield {"type": "complete", "content": answer, "finish_reason": "stop"}
                            return

                    continue

                # LLM 没调工具直接结束
                if finish_reason in ("stop", "length"):
                    has_final_answer = any(
                        s.step_type == StepType.TOOL_CALL and s.tool_name == "final_answer"
                        for s in state.steps
                    )

                    # 调了工具但没调 final_answer，强制重试
                    if not has_final_answer and state.current_round < state.max_rounds:
                        has_called_tool = any(
                            s.step_type == StepType.TOOL_CALL for s in state.steps
                        )
                        if has_called_tool:
                            messages.append({"role": "assistant", "content": full_content})
                            messages.append({
                                "role": "user",
                                "content": "请基于工具返回的结果，调用 final_answer 工具提交最终回答。",
                            })
                            continue

                    for d in content_deltas:
                        yield {"type": "content_delta", "delta": d}

                    validated_content = self._validate_render_urls(
                        full_content, verified_urls, render_tool_called
                    )
                    state.final_answer = validated_content
                    state.is_complete = True
                    yield {"type": "complete", "content": validated_content, "finish_reason": finish_reason}
                    return

            except Exception as e:
                yield {"type": "error", "message": str(e)}
                return

        yield {"type": "complete", "content": state.final_answer or "已达到最大推理轮数", "finish_reason": "stop"}

    async def _execute_chat(
        self,
        messages: list[dict[str, Any]],
        conversation_id: str,
        user_id: str,
        route_result: dict[str, Any] | None = None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        """chat 路径：LLM 直接回答，不调工具

        ★ 注入 latest_render_images (multimodal) 让 chat LLM 能"看"到当前最新渲染图
          - 从 session.latest_render_images 读, 限 3 张
          - 用一个 user 消息承载 (放在 system 之后, 真正 user 消息之前)
          - 提示 LLM: 用户可能基于图提问
        """
        try:
            # 只保留 system + 最近几轮对话
            chat_messages = [messages[0]] if messages and messages[0].get("role") == "system" else []
            # 保留最近 6 条消息（3 轮对话）
            chat_messages.extend(messages[-6:])

            # ★ 拉取最新渲染图, 注入 multimodal
            latest_images = await self._load_latest_render_images(
                conversation_id, user_id, limit=3
            )
            if latest_images:
                # 在 system 之后插入一个虚拟 user 消息, 承载图片
                image_content: list[dict[str, Any]] = [
                    {"type": "text", "text": "【参考】以下是当前场景最新渲染图, 用户可能基于图提问, 请按需参考。"}
                ]
                for url in latest_images:
                    image_content.append({
                        "type": "image_url",
                        "image_url": {"url": url},
                    })
                chat_messages.insert(1, {
                    "role": "user",
                    "content": image_content,
                })

            response = agent_llm.client.chat.completions.create(
                model=agent_llm.model,
                messages=chat_messages,
                temperature=0.7,
                max_tokens=2048,
                stream=True,
            )

            full_content = ""
            for chunk in response:
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                if delta.content:
                    full_content += delta.content
                    yield {"type": "content_delta", "delta": delta.content}

            yield {"type": "complete", "content": full_content, "finish_reason": "stop"}

        except Exception as e:
            yield {"type": "error", "message": str(e)}

    async def _load_latest_render_images(
        self,
        conversation_id: str,
        user_id: str,
        limit: int = 3,
    ) -> list[str]:
        """★ 从 session 加载最新渲染图片 URL 列表.

        限制:
          - 限 limit 张 (默认 3, 跟 batch_render 默认 3 房对应)
          - 损坏/空返 []
          - 历史图片不维护 (特例: 用户提"上一张图" 不做召回)
        """
        try:
            from app.database.postgres import AsyncSessionLocal
            from app.floor_plan.service import get_floor_plan_session

            async with AsyncSessionLocal() as db:
                session = await get_floor_plan_session(db, conversation_id, user_id)
                if not session or not session.latest_render_images:
                    return []
                urls = json.loads(session.latest_render_images)
                if not isinstance(urls, list):
                    return []
                return [u for u in urls if isinstance(u, str) and u][:limit]
        except Exception as e:
            print(f"[CHAT] _load_latest_render_images failed: {e}", flush=True)
            return []

    async def _persist_reference_understanding(
        self,
        conversation_id: str,
        user_id: str,
        understanding: dict[str, Any],
    ) -> bool:
        """保存最近一次 A3 结果；失败不阻断聊天主流程。"""
        if not conversation_id or not user_id:
            return False
        try:
            from app.database.postgres import AsyncSessionLocal
            from app.floor_plan.service import get_floor_plan_session

            async with AsyncSessionLocal() as db:
                session = await get_floor_plan_session(db, conversation_id, user_id)
                if not session:
                    return False
                session.reference_image_understanding_json = json.dumps(
                    understanding, ensure_ascii=False, default=str
                )
                await db.commit()
                return True
        except Exception as exc:
            logger.warning("[engine] persist reference understanding failed: %s", exc)
            return False

    async def _execute_render_only(
        self,
        messages: list[dict[str, Any]],
        conversation_id: str,
        user_id: str,
        rooms: list[str] | None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        """纯渲染路径：用户说"渲染XX"/"看看XX" 时调用, 不进 LLM 工具选择循环, 不调 style_match.

        流程:
          1. 直接调 BatchRenderTool (与 style_match 完成后的步骤一致)
          2. LLM 流式生成 markdown 包装 (引用工具返回的 image_url)
        """
        # ===== Step 1: 直接调 batch_render =====
        render_args: dict[str, Any] = {
            "conversation_id": conversation_id,
            "user_id": user_id,
        }
        if rooms:
            render_args["rooms"] = rooms

        state = AgentState()
        state.steps.append(AgentStep(
            step_type=StepType.TOOL_CALL,
            tool_name="batch_render",
            tool_args=render_args,
            round_number=state.current_round,
        ))
        yield {"type": "tool_call_start", "tool_name": "batch_render"}
        result = await self.tool_registry.execute_tool("batch_render", render_args)

        # 收集真实图片 URL, 防止 LLM 编造
        verified_urls: set[str] = set()
        result_str = json.dumps(result, ensure_ascii=False)
        for url_match in _RENDER_URL_PATTERN.finditer(result_str):
            verified_urls.add(url_match.group(0))

        state.steps.append(AgentStep(
            step_type=StepType.TOOL_RESULT,
            tool_name="batch_render",
            tool_result=result,
            round_number=state.current_round,
        ))
        yield {"type": "tool_call_result", "tool_name": "batch_render", "result": result}

        # 渲染失败直接返回, 不再包装 markdown
        if result.get("status") == "failed" or (result.get("success_count", 0) == 0):
            error_msg = result.get("message", "渲染失败, 请稍后重试")
            fail_content = f"渲染失败: {error_msg}"
            state.final_answer = fail_content
            state.is_complete = True
            yield {"type": "complete", "content": fail_content, "finish_reason": "stop"}
            return

        if settings.LOCAL_DEMO:
            content = "以下是当前场景的本地搭配预览，不会替换家具。"
            for render in result.get("renders", []):
                if render.get("success") and render.get("image_url"):
                    content += f"\n\n![{render['viewport_name']}]({render['image_url']})"
            yield {"type": "complete", "content": content, "finish_reason": "stop"}
            return

        # ===== Step 2: LLM 流式生成 markdown 包装 =====
        # 把 batch_render 的结果作为上下文喂给 LLM, 让它生成用户友好的描述
        render_summary = result_str
        if len(render_summary) > 3000:
            render_summary = render_summary[:3000] + "...(truncated)"

        render_system = (
            "你是家居风格搭配助手。用户说'渲染XX' 只想看当前场景视角图, "
            "不要做搭配/替换, 直接基于 batch_render 工具返回的结果回复.\n"
            "要求:\n"
            "1. 把每个成功渲染的房间用 markdown 图片语法展示: ![房间名](image_url)\n"
            "2. 简短描述(2-3 句), 不超过 100 字\n"
            "3. 必须使用工具返回的真实 image_url, 不要编造任何 URL\n"
            "4. 如果有失败的房间, 一句话说明即可"
        )
        render_user = (
            f"用户说: {messages[-1].get('content', '') if messages else ''}\n\n"
            f"batch_render 工具返回 (render_mode: {'指定房间' if rooms else '默认客厅/餐厅/卧室'}):\n"
            f"{render_summary}\n\n"
            "请基于以上真实数据回复用户."
        )

        try:
            response = agent_llm.client.chat.completions.create(
                model=agent_llm.model,
                messages=[
                    {"role": "system", "content": render_system},
                    {"role": "user", "content": render_user},
                ],
                temperature=0.7,
                max_tokens=1024,
                stream=True,
            )

            full_content = ""
            for chunk in response:
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                if delta.content:
                    full_content += delta.content
                    yield {"type": "content_delta", "delta": delta.content}

            # 验证 URL: 防止 LLM 复制/编造旧图
            validated = self._validate_render_urls(full_content, verified_urls, render_tool_called=True)
            state.final_answer = validated
            state.is_complete = True
            yield {"type": "complete", "content": validated, "finish_reason": "stop"}

        except Exception as e:
            yield {"type": "error", "message": str(e)}

    @staticmethod
    def _validate_render_urls(
        content: str, verified_urls: set[str], render_tool_called: bool = False
    ) -> str:
        """验证输出中的渲染 URL：只允许工具返回的真实 URL，编造的替换为警告。"""
        if not content:
            return content

        content = _FAKE_URL_PATTERN.sub("", content)

        if not render_tool_called and _RENDER_URL_PATTERN.search(content):
            content = _RENDER_URL_PATTERN.sub(
                "[未调用渲染工具，该链接无效。请重新请求渲染以获取真实图片]", content
            )

        if not render_tool_called:
            fake_task_pattern = re.compile(
                r'task_id[:\s]*[`"\']?([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})[`"\']?',
                re.IGNORECASE,
            )
            if fake_task_pattern.search(content):
                content = fake_task_pattern.sub(
                    r'task_id: [该任务ID为编造，未实际执行渲染]', content
                )
            return content

        if not _RENDER_URL_PATTERN.search(content):
            return content

        def _check_url(match: re.Match) -> str:
            url = match.group(0)
            for verified in verified_urls:
                if url in verified or verified.startswith(url[:50]):
                    return url
            return "[检测到无效的渲染链接，请重新渲染获取真实图片]"

        return _RENDER_URL_PATTERN.sub(_check_url, content)


agent_engine = AgentEngine()
