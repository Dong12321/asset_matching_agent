from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Any

from app.auth.dependencies import verify_tagging_token
from app.tagging.schemas import TagRequest, TagBatchResponse
from app.tagging.service import batch_annotate

router = APIRouter(prefix="/tagging", tags=["打标"])


class RecordDetail(BaseModel):
    id: str
    model_id: str
    annotate_status: str
    annotate_error: str = ""
    sync_status: str
    sync_error: str = ""
    db_status: str
    db_error: str = ""


class BatchStatusResponse(BaseModel):
    batch_id: str
    total: int
    records: list[RecordDetail]


@router.post("/batch", response_model=TagBatchResponse)
async def batch_tag(body: TagRequest, token: str = Depends(verify_tagging_token)):
    if not body.modelIDList:
        raise HTTPException(status_code=400, detail="modelIDList 不能为空")

    try:
        batch_id, results = await batch_annotate(body.modelIDList, body.save_to_db, body.sync_to_platform)
    except ValueError as e:
        raise HTTPException(status_code=429, detail=str(e))

    success_count = sum(1 for r in results if r.success)
    return TagBatchResponse(
        batch_id=batch_id,
        total=len(results),
        success=success_count,
        failed=len(results) - success_count,
        results=results,
    )


@router.get("/batch/{batch_id}", response_model=BatchStatusResponse)
async def get_batch_status(batch_id: str, token: str = Depends(verify_tagging_token)):
    """查询批次执行状态"""
    from sqlalchemy import select
    from app.database.postgres import AsyncSessionLocal
    from app.database.models import TaggingRecord

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(TaggingRecord).where(TaggingRecord.batch_id == batch_id)
            .order_by(TaggingRecord.created_at)
        )
        records = result.scalars().all()

    if not records:
        raise HTTPException(status_code=404, detail="批次不存在")

    return BatchStatusResponse(
        batch_id=batch_id,
        total=len(records),
        records=[
            RecordDetail(
                id=r.id,
                model_id=r.model_id,
                annotate_status=r.annotate_status,
                annotate_error=r.annotate_error,
                sync_status=r.sync_status,
                sync_error=r.sync_error,
                db_status=r.db_status,
                db_error=r.db_error,
            )
            for r in records
        ],
    )
