"""
向量搜索 API 路由
"""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Any, Optional

from app.auth.dependencies import get_current_user
from app.config import settings
from app.vector.store import vector_store
from app.vector.service import vector_service
from app.vector.payload_service import payload_service

router = APIRouter(prefix="/vector", tags=["向量搜索"])


class SearchRequest(BaseModel):
    query: str
    filters: Optional[dict[str, Any]] = None
    limit: int = 20
    threshold: float = 0.7


class SearchResult(BaseModel):
    id: str
    score: float
    payload: dict[str, Any]


@router.post("/search", response_model=list[SearchResult])
async def search_assets(
    body: SearchRequest,
    current_user: dict = Depends(get_current_user),
):
    """语义搜索资产"""
    try:
        results = vector_service.search(
            query=body.query,
            filters=body.filters,
            limit=body.limit,
            threshold=body.threshold,
        )
        return results
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/asset/{model_id}")
async def get_asset(
    model_id: str,
    current_user: dict = Depends(get_current_user),
):
    """获取单个资产向量信息"""
    result = payload_service.get_asset(model_id) if settings.LOCAL_DEMO else vector_store.get(model_id)
    if not result:
        raise HTTPException(status_code=404, detail="资产不存在")
    return result


# ==================== 纯 Payload 检索接口 ====================

class PayloadSearchRequest(BaseModel):
    filters: Optional[dict[str, Any]] = None
    limit: int = 20
    offset: Optional[str] = None


class PayloadSearchResponse(BaseModel):
    items: list[dict[str, Any]]
    total: Optional[int] = None
    next_offset: Optional[str] = None


@router.post("/search-payload", response_model=PayloadSearchResponse)
async def search_payload(
    body: PayloadSearchRequest,
    current_user: dict = Depends(get_current_user),
):
    """纯结构化字段过滤检索（无向量）"""
    try:
        result = payload_service.search(
            filters=body.filters,
            limit=body.limit,
            offset=body.offset,
        )
        return PayloadSearchResponse(**result)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/payload/asset/{model_id}")
async def get_payload_asset(
    model_id: str,
    current_user: dict = Depends(get_current_user),
):
    """从 Payload 集合获取单个资产"""
    result = payload_service.get_asset(model_id)
    if not result:
        raise HTTPException(status_code=404, detail="资产不存在")
    return result


@router.get("/payload/categories")
async def list_categories(
    current_user: dict = Depends(get_current_user),
):
    """枚举所有 category"""
    try:
        return {"categories": payload_service.list_categories()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/payload/styles")
async def list_styles(
    current_user: dict = Depends(get_current_user),
):
    """枚举所有 style"""
    try:
        return {"styles": payload_service.list_styles()}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
