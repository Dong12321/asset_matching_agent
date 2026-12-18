"""★ 卡点 2: search_vector_rank (Stage 2c - 向量语义排序).

Qdrant 第 2 层: 向量检索, 阈值过滤, 取 top-K.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable

logger = logging.getLogger(__name__)


async def vector_rank(
    query: str,
    limit: int = 8,
    threshold: float = 0.25,
    payload_filter: dict[str, Any] | None = None,
    vector_search_fn: Callable | None = None,
    hard_filter_fn: Callable | None = None,
) -> list[dict[str, Any]]:
    """Stage 2c: 向量检索, 返回 [{"payload": ..., "score": ...}, ...].

    Args:
        query:           向量检索 query
        limit:           top-K
        threshold:       相似度阈值 (< 阈值丢弃)
        payload_filter:  Qdrant payload 预过滤 (e.g. {"category": "sofa"})
        vector_search_fn: 注入 search 实现, 签名 (query, limit, threshold) -> [...]
        hard_filter_fn:   注入额外 payload 过滤, 签名 (payload) -> bool

    Returns:
        list of {"payload": dict, "score": float}
    """
    if vector_search_fn is None:
        from app.vector.service import vector_service
        loop = asyncio.get_event_loop()
        async def _default_search(q, lim, thr, p_filter):
            return await loop.run_in_executor(
                None,
                lambda: vector_service.search(query=q, filters=p_filter, limit=lim, threshold=thr),
            )
        vector_search_fn = _default_search

    if not query:
        return []

    try:
        results = await vector_search_fn(query, limit, threshold, payload_filter)
    except Exception as e:
        logger.warning(f"vector_rank failed: {e}")
        return []

    out: list[dict[str, Any]] = []
    for r in results or []:
        if not isinstance(r, dict):
            continue
        payload = r.get("payload", {}) or {}
        if hard_filter_fn is not None and not hard_filter_fn(payload):
            continue
        score = r.get("score")
        if score is None and isinstance(r.get("vector_score"), float):
            score = r["vector_score"]
        out.append({"payload": payload, "score": float(score) if score is not None else 0.0})
    return out
