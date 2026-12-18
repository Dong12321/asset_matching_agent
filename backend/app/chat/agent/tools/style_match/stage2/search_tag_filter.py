"""★ 卡点 2: search_tag_filter (Stage 2b - payload 精确匹配).

Qdrant 第 1 层: 纯 payload filter 命中, 不走向量.

可注入点 (单测友好):
  - payload_search_fn: 真实走 payload_service.search; 测试时换 fake.
"""
from __future__ import annotations

import logging
from typing import Any, Callable

logger = logging.getLogger(__name__)


# ===========================================================================
# Tag filter 主函数
# ===========================================================================

def tag_filter(
    category: str,
    filters: dict[str, Any] | None = None,
    limit: int = 8,
    payload_search_fn: Callable | None = None,
    hard_filter_fn: Callable | None = None,
) -> list[dict[str, Any]]:
    """Stage 2b: payload 精确匹配.

    Args:
        category:  Qdrant 144 cat 之一 (必须已 1:1 映射)
        filters:   payload filter dict (e.g. {"Hue_dominant": "Beige", "styleList": "奶油风"})
        limit:     最多返回数
        payload_search_fn: 注入 search 实现, 签名 (filters, limit) -> {"items": [...]}
                            默认走 payload_service.search
        hard_filter_fn:    注入额外 payload 过滤, 签名 (payload) -> bool

    Returns:
        list of {"modelID": str, "modelName": str, "payload": dict, "source_round": int}
    """
    if payload_search_fn is None:
        from app.vector.payload_service import payload_service
        def _default_search(filt, lim):
            return payload_service.search(filters=filt, limit=lim)
        payload_search_fn = _default_search

    if not category:
        return []
    filt = {"category": category}
    if filters:
        filt.update(filters)

    try:
        r = payload_search_fn(filt, limit)
    except Exception as e:
        logger.warning(f"tag_filter payload_search failed: {e}")
        return []
    if not isinstance(r, dict):
        return []
    items = r.get("items", []) or []
    out: list[dict[str, Any]] = []
    for item in items:
        payload = item.get("payload", {}) if isinstance(item, dict) else {}
        if not payload:
            continue
        if hard_filter_fn is not None and not hard_filter_fn(payload):
            continue
        mid = str(payload.get("modelID", ""))
        if not mid:
            continue
        out.append({
            "modelID": mid,
            "modelName": payload.get("modelName", ""),
            "payload": payload,
            "tags": "",  # 由 caller 注入
            "source_round": 0,  # 由 caller 注入
        })
    return out
