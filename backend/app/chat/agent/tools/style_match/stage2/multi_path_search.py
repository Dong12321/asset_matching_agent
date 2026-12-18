"""★ 卡点 2: 多路召回 + 综合排序.

核心思路:
  1. category 固定不动;
  2. 对每个 search_tags 维度单独做 payload 精确召回;
  3. 合并去重后得到候选池;
  4. 对该候选池跑向量搜索, 仅取向量分用于排序(不引入新候选);
  5. 按 "归一化向量分 + 维度匹配分" 综合排序;
  6. 返回 top-K 候选.

若所有标签维度完全无召回，则保持 category 硬约束，用同品类向量结果
作为显式标记的近似候选；不跨品类，也不伪装成精确标签命中。
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from ..shared.constants import MAX_CANDIDATES_PER_ASSET
from ..shared.models import AssetTask
from .scoring import compute_dimension_match_score, compute_final_score
from .search_tag_filter import tag_filter
from .search_vector_rank import vector_rank

logger = logging.getLogger(__name__)

# 默认每路标签召回数量
DEFAULT_TAG_LIMIT = 20

# 默认权重: styleList 是最核心的硬约束, 权重显著高于其它维度
DEFAULT_FIELD_WEIGHTS = {
    "styleList": 3.0,
}

# 默认融合权重
# 向量分不做归一化, 直接用 Qdrant cosine raw score (典型范围 0.5~0.8)
# 维度匹配分更可靠, 给更高权重
DEFAULT_ALPHA = 0.3  # 向量分
DEFAULT_BETA = 0.7   # 维度匹配分


async def multi_path_search(
    task: AssetTask,
    tag_limit: int = DEFAULT_TAG_LIMIT,
    alpha: float = DEFAULT_ALPHA,
    beta: float = DEFAULT_BETA,
    field_weights: dict[str, float] | None = None,
    required_filters: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """对单个 AssetTask 执行多路标签召回 + 向量打分 + 综合排序.

    Args:
        task: 待检索资产, 含 category / search_query / search_tags
        tag_limit: 每路标签召回数量
        alpha: 向量分数权重
        beta: 维度匹配分数权重
        field_weights: 各维度字段的权重

    Returns:
        排序后的候选列表, 长度不超过 MAX_CANDIDATES_PER_ASSET
    """
    category = task.category
    query = task.search_query or category
    search_tags = task.search_tags or {}
    weights = field_weights or DEFAULT_FIELD_WEIGHTS
    required = required_filters or {}
    vector_filter = {"category": category, **required}

    # 1. 并发跑所有标签召回
    tag_coros = [
        asyncio.to_thread(
            tag_filter,
            category=category,
            filters={field: value, **required},
            limit=tag_limit,
        )
        for field, value in search_tags.items()
    ]
    tag_results = await asyncio.gather(*tag_coros, return_exceptions=True)

    # 2. 合并去重: 候选池仅来自标签召回
    candidates_by_id: dict[str, dict[str, Any]] = {}
    for raw in tag_results:
        if isinstance(raw, Exception):
            logger.warning(f"tag_filter failed: {raw}")
            continue
        for hit in raw:
            mid = str(hit.get("modelID", ""))
            if not mid:
                continue
            if mid not in candidates_by_id:
                candidates_by_id[mid] = hit

    if not candidates_by_id:
        # 标签库覆盖不完整时，仍需给模糊语义流程一个同品类可选结果。
        # 只在所有精确标签均无召回时触发，并在候选上留下可追溯标记；
        # 上层可据此提示“最接近候选”或要求用户确认。
        vector_fallback = await vector_rank(
            query=query,
            limit=MAX_CANDIDATES_PER_ASSET,
            threshold=0.0,
            payload_filter=vector_filter,
        )
        fallback_candidates: list[dict[str, Any]] = []
        for hit in vector_fallback:
            payload = hit.get("payload", {}) or {}
            model_id = str(payload.get("modelID", ""))
            if not model_id:
                continue
            raw_vec = float(hit.get("score", 0.0))
            fallback_candidates.append({
                "modelID": model_id,
                "modelName": payload.get("modelName", ""),
                "payload": payload,
                "tags": "",
                "source_round": 0,
                "vector_score": raw_vec,
                "norm_vector_score": raw_vec,
                "dimension_match_score": compute_dimension_match_score(
                    payload, search_tags, weights
                ),
                "final_score": compute_final_score(
                    raw_vec,
                    compute_dimension_match_score(payload, search_tags, weights),
                    alpha,
                    beta,
                ),
                "exact_tag_match": False,
                "fallback_reason": "no_exact_tag_candidate",
            })
        fallback_candidates.sort(key=lambda item: item["final_score"], reverse=True)
        return fallback_candidates[:MAX_CANDIDATES_PER_ASSET]

    # 3. 为候选池计算向量分(仅打分, 不引入新候选)
    # 向量搜索 limit 必须足够大，确保覆盖所有标签候选，否则打分会漏掉匹配候选
    vector_limit = max(len(candidates_by_id) * 5, 100)
    vector_hits: list[dict[str, Any]] = []
    try:
        vector_hits = await vector_rank(
            query=query,
            limit=vector_limit,
            threshold=0.0,
            payload_filter=vector_filter,
        )
    except Exception as exc:
        logger.warning(f"vector_rank failed: {exc}")

    vector_scores_by_id: dict[str, float] = {}
    for r in vector_hits:
        payload = r.get("payload", {}) or {}
        mid = str(payload.get("modelID", ""))
        if mid:
            vector_scores_by_id[mid] = float(r.get("score", 0.0))

    # 4. 计算综合分数并排序(向量分用 raw cosine score, 不归一化)
    scored: list[dict[str, Any]] = []
    for mid, cand in candidates_by_id.items():
        payload = cand.get("payload", {}) or {}
        raw_vec = vector_scores_by_id.get(mid, 0.0)
        dim_score = compute_dimension_match_score(payload, search_tags, weights)
        final = compute_final_score(raw_vec, dim_score, alpha, beta)

        cand["vector_score"] = raw_vec
        cand["norm_vector_score"] = raw_vec  # 保留字段兼容
        cand["dimension_match_score"] = dim_score
        cand["final_score"] = final
        scored.append(cand)

    scored.sort(key=lambda x: x["final_score"], reverse=True)
    return scored[:MAX_CANDIDATES_PER_ASSET]
