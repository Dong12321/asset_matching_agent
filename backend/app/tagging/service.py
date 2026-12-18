"""
打标服务：队列 + Worker + 三步追踪

流程：
  POST /tagging/batch
    → 写入 tagging_records（每模型一行，状态 pending）
    → 推入 asyncio.Queue
    → 后台 Worker 消费队列，逐个执行：
        1. VL 打标 → 更新 annotate_status
        2. 回写平台 → 更新 sync_status
        3. 写入向量库 → 更新 db_status
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, update

from app.database.postgres import AsyncSessionLocal
from app.database.models import TaggingRecord
from app.tagging.annotation_engine import annotation_engine
from app.tagging.platform_client import platform_client
from app.tagging.result_converter import flatten_annotation
from app.tagging.schemas import TagResult

logger = logging.getLogger(__name__)

# ── 队列 & Worker ──────────────────────────────────────────────

_queue: asyncio.Queue[str] | None = None
_worker_task: asyncio.Task | None = None
_cleanup_task: asyncio.Task | None = None
_MAX_CONCURRENT = 3  # 最大并发 Worker 数
_MAX_QUEUE_SIZE = 100  # 队列最大待处理任务数


def _get_queue() -> asyncio.Queue[str]:
    global _queue
    if _queue is None:
        _queue = asyncio.Queue(maxsize=_MAX_QUEUE_SIZE)
    return _queue


async def start_workers() -> None:
    """启动后台 Worker（应用启动时调用）"""
    global _worker_task, _cleanup_task
    if _worker_task is not None:
        return
    _worker_task = asyncio.create_task(_worker_loop())
    _cleanup_task = asyncio.create_task(_cleanup_loop())
    logger.info("[Tagging] Worker 已启动，并发数=%d", _MAX_CONCURRENT)


async def stop_workers() -> None:
    """停止后台 Worker（应用关闭时调用）"""
    global _worker_task, _cleanup_task
    for task in (_worker_task, _cleanup_task):
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
    _worker_task = None
    _cleanup_task = None
    logger.info("[Tagging] Worker 已停止")


async def _worker_loop() -> None:
    """Worker 主循环：从队列取 record_id，并发执行"""
    sem = asyncio.Semaphore(_MAX_CONCURRENT)
    queue = _get_queue()

    while True:
        record_id = await queue.get()
        async with sem:
            try:
                await _process_record(record_id)
            except Exception as e:
                logger.error(f"[Tagging] Worker 处理 record {record_id} 异常: {e}")
            finally:
                queue.task_done()


async def _cleanup_loop() -> None:
    """定期清理过期的打标记录"""
    from app.config import settings

    retention_days = settings.TAGGING_RECORD_RETENTION_DAYS
    if retention_days <= 0:
        logger.info("[Tagging] 记录保留天数=0，跳过自动清理")
        return

    while True:
        # 每 6 小时清理一次
        await asyncio.sleep(6 * 3600)
        try:
            cutoff = datetime.now(timezone.utc) - __import__("datetime").timedelta(days=retention_days)
            async with AsyncSessionLocal() as session:
                result = await session.execute(
                    __import__("sqlalchemy").delete(TaggingRecord).where(
                        TaggingRecord.created_at < cutoff
                    )
                )
                await session.commit()
                if result.rowcount > 0:
                    logger.info(f"[Tagging] 清理过期记录: 删除 {result.rowcount} 条 (>{retention_days}天)")
        except Exception as e:
            logger.error(f"[Tagging] 清理过期记录失败: {e}")


# ── 数据库操作 ─────────────────────────────────────────────────


async def _update_record(record_id: str, **kwargs) -> None:
    """更新 tagging_records 行"""
    kwargs["updated_at"] = datetime.now(timezone.utc)
    async with AsyncSessionLocal() as session:
        await session.execute(
            update(TaggingRecord).where(TaggingRecord.id == record_id).values(**kwargs)
        )
        await session.commit()


async def _get_record(record_id: str) -> TaggingRecord | None:
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(TaggingRecord).where(TaggingRecord.id == record_id)
        )
        return result.scalar_one_or_none()


# ── 三步处理 ───────────────────────────────────────────────────


async def _process_record(record_id: str) -> None:
    """对单条记录执行三步处理"""
    record = await _get_record(record_id)
    if not record:
        logger.error(f"[Tagging] record {record_id} 不存在")
        return

    model_id = record.model_id
    logger.info(f"[Tagging] 开始处理模型 {model_id} (record={record_id})")

    # ── Step 1: VL 打标 ──
    try:
        detail = await platform_client.get_model_detail(model_id)
        detail_data = detail.get("data", {})

        render_images = detail_data.get("renderImageList", [])
        if not render_images:
            await _update_record(record_id, annotate_status="failed", annotate_error="无渲染图")
            return

        image_url = _pick_best_image(render_images)
        if not image_url:
            await _update_record(record_id, annotate_status="failed", annotate_error="图片URL为空")
            return

        loop = asyncio.get_event_loop()
        annotation = await loop.run_in_executor(
            None, annotation_engine.annotate_image_url, image_url
        )
        if not annotation:
            await _update_record(record_id, annotate_status="failed", annotate_error="VL打标返回空")
            return

        await _update_record(
            record_id,
            annotate_status="success",
            annotation_result=json.dumps(annotation, ensure_ascii=False),
        )
        logger.info(f"[Tagging] 模型 {model_id} 打标成功")
    except Exception as e:
        await _update_record(record_id, annotate_status="failed", annotate_error=str(e)[:500])
        logger.error(f"[Tagging] 模型 {model_id} 打标失败: {e}")
        return  # 打标失败，后续步骤不执行

    # ── Step 2: 回写平台 ──
    if record.sync_status == "skipped":
        logger.info(f"[Tagging] 模型 {model_id} 跳过平台同步")
    else:
        try:
            param_list = flatten_annotation(annotation)
            await platform_client.batch_update_param([model_id], param_list)
            await _update_record(record_id, sync_status="success")
            logger.info(f"[Tagging] 模型 {model_id} 平台同步成功")
        except Exception as e:
            await _update_record(record_id, sync_status="failed", sync_error=str(e)[:500])
            logger.error(f"[Tagging] 模型 {model_id} 平台同步失败: {e}")

    # ── Step 3: 写入向量库 ──
    if record.db_status == "skipped":
        logger.info(f"[Tagging] 模型 {model_id} 跳过向量库写入")
    else:
        try:
            from app.vector.service import vector_service
            vector_service.upsert_asset(model_id, annotation)
            await _update_record(record_id, db_status="success")
            logger.info(f"[Tagging] 模型 {model_id} 向量库写入成功")
        except Exception as e:
            await _update_record(record_id, db_status="failed", db_error=str(e)[:500])
            logger.error(f"[Tagging] 模型 {model_id} 向量库写入失败: {e}")


def _pick_best_image(render_images: list) -> str:
    """从渲染图列表中选取最适合打标的图片

    优先级：
    1. 模型渲染图（路径不含 _vr_ 且不含 _raw）
    2. VR 场景图（含 _vr_view）
    3. 列表第一张
    """
    for img in render_images:
        url = img if isinstance(img, str) else img.get("url", "")
        if not url:
            continue
        lower = url.lower()
        if "_vr_" not in lower and "_raw" not in lower and "_topview" not in lower and "_toon" not in lower:
            return url

    for img in render_images:
        url = img if isinstance(img, str) else img.get("url", "")
        if url and "_vr_view" in url.lower():
            return url

    first = render_images[0]
    return first if isinstance(first, str) else first.get("url", "")


# ── 对外接口 ───────────────────────────────────────────────────


async def batch_annotate(
    model_id_list: list[str],
    save_to_db: bool = True,
    sync_to_platform: bool = True,
) -> tuple[str, list[TagResult]]:
    """批量打标：写入记录 + 推入队列，立即返回 (batch_id, results)"""
    queue = _get_queue()

    # 检查队列容量
    pending = queue.qsize()
    if pending + len(model_id_list) > _MAX_QUEUE_SIZE:
        raise ValueError(f"队列已满（当前 {pending} 个待处理，上限 {_MAX_QUEUE_SIZE}），请稍后重试")

    batch_id = str(uuid.uuid4())
    results: list[TagResult] = []

    for model_id in model_id_list:
        record_id = str(uuid.uuid4())
        sync_val = "pending" if sync_to_platform else "skipped"
        db_val = "pending" if save_to_db else "skipped"

        # 写入数据库
        async with AsyncSessionLocal() as session:
            record = TaggingRecord(
                id=record_id,
                batch_id=batch_id,
                model_id=model_id,
                annotate_status="pending",
                sync_status=sync_val,
                db_status=db_val,
            )
            session.add(record)
            await session.commit()

        # 推入队列
        await queue.put(record_id)
        results.append(TagResult(model_id=model_id, success=True))

    logger.info(
        f"[Tagging] 批次 {batch_id} 已提交，共 {len(model_id_list)} 个模型"
    )
    return batch_id, results
