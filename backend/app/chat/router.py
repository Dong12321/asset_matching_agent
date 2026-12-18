import json
import os
import uuid
import base64
import io
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from PIL import Image, UnidentifiedImageError

from app.config import settings
from app.database.postgres import get_db
from app.auth.dependencies import get_current_user
from app.chat.schemas import ConversationCreate, ConversationOut, MessageOut
from app.chat.service import (
    create_conversation, list_conversations, delete_conversation,
    save_message, get_messages, get_conversation,
)
from app.chat.agent.engine import agent_engine
from app.chat.agent.prompts import SYSTEM_PROMPT
from app.floor_plan.service import (
    get_floor_plan_session,
    resolve_scene_room_ids,
    # ★ 旧 set_selected_room 已删, 房间由 active_focus_json 维护
)

router = APIRouter(prefix="/chat", tags=["会话"])

@router.get("/models")
async def get_model_config(current_user: dict = Depends(get_current_user)):
    endpoint = urlsplit(settings.VL_BASE_URL)
    # Only expose routing metadata, never credentials, query strings, or key material.
    port = f":{endpoint.port}" if endpoint.port else ""
    base_url = f"{endpoint.scheme}://{endpoint.hostname}{port}{endpoint.path}" if endpoint.hostname else ""
    provider = "阿里云百炼" if (endpoint.hostname or "").endswith((".aliyuncs.com", ".alibabacloud.com")) else "自定义兼容接口"
    return {
        "models": [{"id": settings.VL_MODEL, "name": settings.VL_MODEL, "params": "",
                    "description": "当前后端配置的文本与图片模型"}],
        "current": {
            "model": settings.VL_MODEL, "temperature": settings.LLM_TEMPERATURE,
            "max_tokens": settings.LLM_MAX_TOKENS, "configured": bool(settings.VL_API_KEY),
            "provider": provider, "base_url": base_url, "read_only": settings.LOCAL_DEMO,
        },
    }


# ===========================================================================
# Helper: 格式化 active_focus_json 给 LLM 看
# ===========================================================================
def _format_active_focus(raw: str | None) -> str:
    """★ 把 active_focus_json 序列化成可读字符串, 用于 system prompt 显示.

    形态: "{room_id1}: [cat1, cat2]; {room_id2}: [cat3]"
    """
    if not raw:
        return ""
    try:
        loaded = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return ""
    if not isinstance(loaded, dict) or not loaded:
        return ""
    parts: list[str] = []
    for rid, cats in loaded.items():
        if isinstance(cats, list) and cats:
            parts.append(f"{rid}: {cats}")
        elif isinstance(cats, str):
            parts.append(f"{rid}: [{cats}]")
    return "; ".join(parts)


@router.post("/conversations", response_model=ConversationOut)
async def create_conv(body: ConversationCreate, current_user: dict = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    conv = await create_conversation(db, current_user["sub"], body.title, body.model_config)
    return _conv_out(conv)


@router.get("/conversations", response_model=list[ConversationOut])
async def list_conv(current_user: dict = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    convs = await list_conversations(db, current_user["sub"])
    return [_conv_out(c) for c in convs]


@router.delete("/conversations/{conv_id}")
async def delete_conv(conv_id: str, current_user: dict = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    ok = await delete_conversation(db, conv_id, current_user["sub"])
    if not ok:
        raise HTTPException(status_code=404, detail="会话不存在")
    return {"ok": True}


@router.get("/conversations/{conv_id}/messages", response_model=list[MessageOut])
async def get_msgs(conv_id: str, current_user: dict = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    conv = await get_conversation(db, conv_id, current_user["sub"])
    if not conv:
        raise HTTPException(status_code=404, detail="会话不存在")
    msgs = await get_messages(db, conv_id)
    return [_msg_out(m) for m in msgs]


@router.post("/conversations/{conv_id}/messages")
async def send_message(conv_id: str, body: dict, current_user: dict = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """发送消息（SSE 流式响应）"""
    conv = await get_conversation(db, conv_id, current_user["sub"])
    if not conv:
        raise HTTPException(status_code=404, detail="会话不存在")

    content = body.get("content", "")
    if not content:
        raise HTTPException(status_code=400, detail="消息内容不能为空")

    # 保存用户消息
    await save_message(db, conv_id, "user", content)

    # 获取户型图状态
    floor_plan_session = await get_floor_plan_session(db, conv_id, current_user["sub"])
    floor_plan_context = ""
    scene_room_ids: list[str] = []
    scene_room_diag: dict = {}
    if floor_plan_session:
        # 安全解析房间数量
        room_count = 0
        if floor_plan_session.layout_structural_info:
            try:
                structural_info = json.loads(floor_plan_session.layout_structural_info)
                if isinstance(structural_info, dict):
                    room_count = len(structural_info.get('rooms', []))
                elif isinstance(structural_info, list):
                    room_count = len(structural_info)
            except:
                pass
        
        # 安全解析资产数量
        asset_count = 0
        if floor_plan_session.scene_assets:
            try:
                scene_assets = json.loads(floor_plan_session.scene_assets)
                if isinstance(scene_assets, dict):
                    asset_count = len(scene_assets.get('assets', []))
                elif isinstance(scene_assets, list):
                    asset_count = len(scene_assets)
            except:
                pass

        # 解析场景里的真实 room_id 列表 (router LLM 需要看到才能正确抽 rooms 参数)
        # 用 resolve_scene_room_ids 三源 fallback, 关键修复:
        #   DB 里 scene_structural_info 没存 (build_scene 没刷写) 时, 现场从平台拉
        rooms_data, scene_room_diag = await resolve_scene_room_ids(
            floor_plan_session, db=db
        )
        scene_room_ids: list[str] = [r["_id"] for r in rooms_data if isinstance(r, dict) and r.get("_id")]
        rooms_block = ""
        if scene_room_ids:
            rooms_block = "\n- 房间 ID 列表: " + ", ".join(scene_room_ids) + "\n  (用户说'卧室'时对应 bedroom_*, '客厅'对应 livingroom_*, '厨房'对应 kitchen_*, '主卧'对应 master_bedroom_*, '儿童房'对应 kid_room_* 等; 抽 rooms 时必须用这里的真实 ID, 不要臆造)"

        status_desc = {
            "idle": "未上传户型图",
            "waiting_floor_plan": "已上传户型图，等待布局识别",
            "layout_recognizing": "正在进行布局识别",
            "layout_done": f"布局识别完成，识别到 {room_count} 个房间",
            "building_scene": "正在搭建3D场景",
            "scene_done": f"场景搭建完成，包含 {asset_count} 个资产",
            "error": "处理出错",
        }
        floor_plan_context = f"""
【当前户型图状态】
- 状态: {status_desc.get(floor_plan_session.status, floor_plan_session.status)}
- 原始户型图: {'已上传' if floor_plan_session.floor_plan_img_url else '未上传'}
- 布局识别结果: {'已完成' if floor_plan_session.floor_plan_img_url else '未完成'}
- 场景搭建: {'已完成' if floor_plan_session.scene_id else '未完成'}
- 当前聚焦房间: {_format_active_focus(floor_plan_session.active_focus_json) or '无 (由 Stage 1 推断)'}{rooms_block}
"""

    # 构建历史
    history_msgs = await get_messages(db, conv_id)
    system_prompt = SYSTEM_PROMPT + floor_plan_context
    messages = [{"role": "system", "content": system_prompt}]
    for m in history_msgs:
        messages.append({"role": m.role, "content": m.content})

    async def event_stream():
        full_content = ""
        async for event in agent_engine.execute_stream(
            messages,
            conversation_id=conv_id,
            user_id=current_user["sub"],
        ):
            if event["type"] == "content_delta":
                full_content += event["delta"]
                yield f"data: {json.dumps({'type': 'content_delta', 'delta': event['delta']}, ensure_ascii=False)}\n\n"
            elif event["type"] == "route_intent":
                # ★ 旧逻辑: Router LLM 抽到 rooms 后自动回写 selected_room_id
                #   字段已下线, active_focus_json 由 Stage 1 完成时维护, 此处只透传 rooms 给前端调试
                yield f"data: {json.dumps({'type': 'route_intent', 'rooms': event.get('rooms') or []}, ensure_ascii=False)}\n\n"
            elif event["type"] in {"reference_image_understanding", "reference_image_warning"}:
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            elif event["type"] == "tool_call_start":
                yield f"data: {json.dumps({'type': 'tool_call_start', 'tool_name': event['tool_name']}, ensure_ascii=False)}\n\n"
            elif event["type"] == "tool_call_result":
                yield f"data: {json.dumps({'type': 'tool_call_result', 'tool_name': event['tool_name'], 'result': event['result']}, ensure_ascii=False)}\n\n"
            elif event["type"] == "complete":
                # 优先使用 engine 返回的完整内容（含图片 markdown），
                # 而非 router 从 content_delta 累加的内容（不含图片）
                final_content = event.get("content") or full_content
                await save_message(db, conv_id, "assistant", final_content)
                yield f"data: {json.dumps({'type': 'complete', 'content': final_content}, ensure_ascii=False)}\n\n"
            elif event["type"] == "error":
                yield f"data: {json.dumps({'type': 'error', 'message': event['message']}, ensure_ascii=False)}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.post("/upload-image")
async def upload_image(file: UploadFile = File(...), request: Any = None):
    """上传图片，返回可用于 VL 模型的完整 URL"""
    from fastapi import Request
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    ext = os.path.splitext(file.filename or "image.png")[1]
    filename = f"{uuid.uuid4().hex}{ext}"
    filepath = os.path.join(settings.UPLOAD_DIR, filename)

    content = await file.read()
    if len(content) > settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024:
        raise HTTPException(status_code=400, detail=f"文件大小超过 {settings.MAX_UPLOAD_SIZE_MB}MB 限制")

    with open(filepath, "wb") as f:
        f.write(content)

    # 返回相对路径，前端和 VL 调用时拼接为完整 URL
    return {"filename": filename, "url": f"/api/v1/chat/images/{filename}"}


@router.get("/images/{filename}")
async def serve_image(filename: str):
    """提供上传图片的访问"""
    from fastapi.responses import FileResponse
    filepath = os.path.join(settings.UPLOAD_DIR, filename)
    if not os.path.exists(filepath):
        raise HTTPException(status_code=404, detail="图片不存在")
    return FileResponse(filepath)


@router.post("/conversations/{conv_id}/messages-with-image")
async def send_message_with_image(
    conv_id: str,
    content: str = Form(""),
    images: list[UploadFile] = File(default=[]),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    request: Request = None,
):
    """发送带图片的消息（SSE 流式响应），图片转 base64 传给 qwen3-vl-plus"""
    conv = await get_conversation(db, conv_id, current_user["sub"])
    if not conv:
        raise HTTPException(status_code=404, detail="会话不存在")
    if not images:
        raise HTTPException(status_code=400, detail="至少上传一张参考图")
    if len(images) > 3:
        raise HTTPException(status_code=400, detail="参考图最多上传 3 张")

    # 保存图片到本地，并转 base64
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    image_data_list = []
    image_urls = []  # 服务器相对路径，用于持久化展示
    prepared_images: list[tuple[str, bytes]] = []
    for img in images:
        ext = os.path.splitext(img.filename or "image.png")[1]
        allowed_exts = {".png", ".jpg", ".jpeg", ".webp"}
        if ext.lower() not in allowed_exts:
            raise HTTPException(status_code=400, detail="参考图仅支持 PNG、JPG、JPEG、WEBP")
        file_content = await img.read()
        if not file_content:
            raise HTTPException(status_code=400, detail="参考图文件为空")
        if len(file_content) > settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024:
            raise HTTPException(
                status_code=400,
                detail=f"单张参考图不能超过 {settings.MAX_UPLOAD_SIZE_MB}MB",
            )
        try:
            with Image.open(io.BytesIO(file_content)) as decoded:
                decoded.verify()
        except (UnidentifiedImageError, OSError, ValueError):
            raise HTTPException(status_code=400, detail="参考图文件损坏或不是有效图片")
        prepared_images.append((ext, file_content))

    # 所有图片验证通过后再落盘，避免中途失败留下孤立文件。
    for ext, file_content in prepared_images:
        filename = f"{uuid.uuid4().hex}{ext}"
        filepath = os.path.join(settings.UPLOAD_DIR, filename)
        with open(filepath, "wb") as f:
            f.write(file_content)

        # 服务器 URL（用于持久化展示）
        image_urls.append(f"/api/v1/chat/images/{filename}")

        # 转 base64（用于传给 VL 模型）
        b64 = base64.b64encode(file_content).decode("utf-8")
        mime_map = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
        mime = mime_map.get(ext.lower(), "image/png")
        image_data_list.append(f"data:{mime};base64,{b64}")

    # 构建多模态用户消息
    user_msg_content = []
    if content:
        user_msg_content.append({"type": "text", "text": content})
    for b64_url in image_data_list:
        user_msg_content.append({
            "type": "image_url",
            "image_url": {"url": b64_url},
        })

    # 保存用户消息（文本部分 + 图片 URL）
    await save_message(db, conv_id, "user", content or "[图片消息]", images=image_urls)

    # 构建历史
    history_msgs = await get_messages(db, conv_id)

    # 获取户型图状态（与 send_message 一致）
    floor_plan_session = await get_floor_plan_session(db, conv_id, current_user["sub"])
    floor_plan_context = ""
    if floor_plan_session:
        room_count = 0
        if floor_plan_session.layout_structural_info:
            try:
                structural_info = json.loads(floor_plan_session.layout_structural_info)
                if isinstance(structural_info, dict):
                    room_count = len(structural_info.get('rooms', []))
                elif isinstance(structural_info, list):
                    room_count = len(structural_info)
            except:
                pass
        asset_count = 0
        if floor_plan_session.scene_assets:
            try:
                scene_assets = json.loads(floor_plan_session.scene_assets)
                if isinstance(scene_assets, dict):
                    asset_count = len(scene_assets.get('assets', []))
                elif isinstance(scene_assets, list):
                    asset_count = len(scene_assets)
            except:
                pass
        status_desc = {
            "idle": "未上传户型图",
            "waiting_floor_plan": "已上传户型图，等待布局识别",
            "layout_recognizing": "正在进行布局识别",
            "layout_done": f"布局识别完成，识别到 {room_count} 个房间",
            "building_scene": "正在搭建3D场景",
            "scene_done": f"场景搭建完成，包含 {asset_count} 个资产",
            "error": "处理出错",
        }
        floor_plan_context = f"""
【当前户型图状态】
- 状态: {status_desc.get(floor_plan_session.status, floor_plan_session.status)}
- 原始户型图: {'已上传' if floor_plan_session.floor_plan_img_url else '未上传'}
- 布局识别结果: {'已完成' if floor_plan_session.layout_result_img_url else '未完成'}
- 场景搭建: {'已完成' if floor_plan_session.scene_id else '未完成'}
- 当前聚焦房间: {_format_active_focus(floor_plan_session.active_focus_json) or '无 (由 Stage 1 推断)'}
"""

    system_prompt = SYSTEM_PROMPT + floor_plan_context
    messages = [{"role": "system", "content": system_prompt}]
    for m in history_msgs[:-1]:  # 排除刚保存的
        messages.append({"role": m.role, "content": m.content})
    # 最后一条用多模态
    messages.append({"role": "user", "content": user_msg_content})

    async def event_stream():
        full_content = ""
        async for event in agent_engine.execute_stream(
            messages,
            conversation_id=conv_id,
            user_id=current_user["sub"],
        ):
            if event["type"] == "content_delta":
                full_content += event["delta"]
                yield f"data: {json.dumps({'type': 'content_delta', 'delta': event['delta']}, ensure_ascii=False)}\n\n"
            elif event["type"] in {"reference_image_understanding", "reference_image_warning"}:
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
            elif event["type"] == "route_intent":
                yield f"data: {json.dumps({'type': 'route_intent', 'rooms': event.get('rooms') or []}, ensure_ascii=False)}\n\n"
            elif event["type"] == "tool_call_start":
                yield f"data: {json.dumps({'type': 'tool_call_start', 'tool_name': event['tool_name']}, ensure_ascii=False)}\n\n"
            elif event["type"] == "tool_call_result":
                yield f"data: {json.dumps({'type': 'tool_call_result', 'tool_name': event['tool_name'], 'result': event['result']}, ensure_ascii=False)}\n\n"
            elif event["type"] == "complete":
                final_content = event.get("content") or full_content
                await save_message(db, conv_id, "assistant", final_content)
                yield f"data: {json.dumps({'type': 'complete', 'content': final_content}, ensure_ascii=False)}\n\n"
            elif event["type"] == "error":
                yield f"data: {json.dumps({'type': 'error', 'message': event['message']}, ensure_ascii=False)}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


def _conv_out(conv) -> ConversationOut:
    return ConversationOut(
        id=conv.id,
        title=conv.title,
        model_config=json.loads(conv.model_config) if conv.model_config else {},
        created_at=conv.created_at.isoformat() if conv.created_at else "",
        updated_at=conv.updated_at.isoformat() if conv.updated_at else "",
    )


def _msg_out(msg) -> MessageOut:
    return MessageOut(
        id=msg.id,
        conversation_id=msg.conversation_id,
        role=msg.role,
        content=msg.content,
        images=json.loads(msg.images) if msg.images else [],
        steps=json.loads(msg.steps) if msg.steps else [],
        references=json.loads(msg.references) if msg.references else [],
        created_at=msg.created_at.isoformat() if msg.created_at else "",
    )
