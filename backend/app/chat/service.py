from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import select, delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database.models import Conversation, Message
from app.floor_plan.service import get_floor_plan_session


def _extract_local_image_filename(url: str) -> str | None:
    """从图片 URL 中提取本地 uploads 文件名（仅处理本地上传路径）."""
    if not url or not isinstance(url, str):
        return None
    # 只处理 /api/v1/chat/images/<filename> 这种本地上传链接
    marker = f"{settings.API_PREFIX}/chat/images/"
    if marker in url:
        idx = url.find(marker)
        return url[idx + len(marker):].split("?")[0]
    # 兜底：解析 path 最后一截
    parsed = urlparse(url)
    if parsed.path and parsed.path.startswith(f"{settings.API_PREFIX}/chat/images/"):
        return os.path.basename(parsed.path)
    return None


def _delete_upload_files(urls: list[str]) -> None:
    """删除本地 uploads 目录下的图片文件，外部 URL 忽略."""
    for url in urls:
        filename = _extract_local_image_filename(url)
        if not filename:
            continue
        filepath = os.path.join(settings.UPLOAD_DIR, filename)
        try:
            if os.path.exists(filepath):
                os.remove(filepath)
        except OSError:
            # 删除失败不应阻断会话删除
            pass


def _collect_image_urls_from_json_field(raw: str) -> list[str]:
    """从 JSON 字符串字段（如 latest_render_images）中提取 URL 列表."""
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return []
    if isinstance(data, list):
        return [u for u in data if isinstance(u, str)]
    if isinstance(data, dict):
        return [v for v in data.values() if isinstance(v, str)]
    return []


async def create_conversation(db: AsyncSession, user_id: str, title: str = "新对话", model_config: dict = None) -> Conversation:
    conv = Conversation(
        user_id=user_id,
        title=title,
        model_config=json.dumps(model_config or {}, ensure_ascii=False),
    )
    db.add(conv)
    await db.commit()
    await db.refresh(conv)
    return conv


async def list_conversations(db: AsyncSession, user_id: str) -> list[Conversation]:
    result = await db.execute(
        select(Conversation)
        .where(Conversation.user_id == user_id)
        .order_by(Conversation.updated_at.desc())
    )
    return list(result.scalars().all())


async def delete_conversation(db: AsyncSession, conv_id: str, user_id: str) -> bool:
    result = await db.execute(
        select(Conversation).where(Conversation.id == conv_id, Conversation.user_id == user_id)
    )
    conv = result.scalar_one_or_none()
    if not conv:
        return False

    # 1) 收集消息图片并清理
    messages = await get_messages(db, conv_id)
    image_urls_to_delete: list[str] = []
    for msg in messages:
        image_urls_to_delete.extend(_collect_image_urls_from_json_field(msg.images))

    # 2) 收集户型图会话图片
    fp_session = await get_floor_plan_session(db, conv_id, user_id)
    if fp_session:
        for attr in ("floor_plan_img_url", "layout_result_img_url"):
            val = getattr(fp_session, attr, "")
            if isinstance(val, str) and val:
                image_urls_to_delete.append(val)
        image_urls_to_delete.extend(
            _collect_image_urls_from_json_field(getattr(fp_session, "latest_render_images", "[]"))
        )
        # 同时清理户型图会话，避免成为孤儿记录
        await db.delete(fp_session)

    # 3) 删除 DB 记录
    await db.execute(delete(Message).where(Message.conversation_id == conv_id))
    await db.delete(conv)
    await db.commit()

    # 4) 删除本地图片文件（DB 提交后再删文件，避免事务回滚后文件已删）
    _delete_upload_files(image_urls_to_delete)
    return True


async def save_message(db: AsyncSession, conversation_id: str, role: str, content: str, steps: list = None, references: list = None, images: list = None) -> Message:
    msg = Message(
        conversation_id=conversation_id,
        role=role,
        content=content,
        images=json.dumps(images or [], ensure_ascii=False),
        steps=json.dumps(steps or [], ensure_ascii=False),
        references=json.dumps(references or [], ensure_ascii=False),
    )
    db.add(msg)
    await db.commit()
    await db.refresh(msg)
    return msg


async def get_messages(db: AsyncSession, conversation_id: str) -> list[Message]:
    result = await db.execute(
        select(Message).where(Message.conversation_id == conversation_id).order_by(Message.created_at)
    )
    return list(result.scalars().all())


async def get_conversation(db: AsyncSession, conv_id: str, user_id: str) -> Conversation | None:
    result = await db.execute(
        select(Conversation).where(Conversation.id == conv_id, Conversation.user_id == user_id)
    )
    return result.scalar_one_or_none()
