"""★ 卡点 2: 多路召回候选的综合评分.

把向量相似度和维度匹配度融合成 final_score, 用于最终 top-K 排序.
"""
from __future__ import annotations

from typing import Any


def normalize_scores(scores: list[float]) -> list[float]:
    """Min-Max 归一化到 [0, 1].

    若所有分数相同或为空, 返回全 0.
    """
    if not scores:
        return []
    min_s = min(scores)
    max_s = max(scores)
    if max_s - min_s < 1e-9:
        return [0.0] * len(scores)
    return [(s - min_s) / (max_s - min_s) for s in scores]


def _field_values(actual: Any) -> set[str]:
    """把 Qdrant payload 中的字段值统一解析成字符串集合.

    支持:
      - 单字符串: "奶油风"
      - 字符串列表: ["奶油风", "现代简约风"]
      - 字符串编码的列表: "['奶油风', '现代简约风']"
    """
    if actual is None:
        return set()
    if isinstance(actual, (list, tuple)):
        return {str(v).strip() for v in actual if v is not None}
    s = str(actual).strip()
    if s.startswith("[") and s.endswith("]"):
        import ast
        try:
            parsed = ast.literal_eval(s)
            if isinstance(parsed, (list, tuple)):
                return {str(v).strip() for v in parsed if v is not None}
        except (ValueError, SyntaxError):
            pass
    return {s}


def compute_dimension_match_score(
    payload: dict[str, Any],
    search_tags: dict[str, str],
    weights: dict[str, float] | None = None,
) -> float:
    """计算候选 payload 与用户要求的维度匹配得分.

    Args:
        payload: 候选资产在 Qdrant 中的 payload
        search_tags: 用户/LLM 要求的 {字段: 值}
        weights: 各字段权重, 默认等权

    Returns:
        [0, 1] 之间的匹配得分
    """
    if not search_tags:
        return 0.0

    total_weight = 0.0
    matched_weight = 0.0
    for field, expected in search_tags.items():
        w = weights.get(field, 1.0) if weights else 1.0
        total_weight += w
        actual_values = _field_values(payload.get(field))
        if str(expected) in actual_values:
            matched_weight += w

    return matched_weight / total_weight if total_weight > 0 else 0.0


def compute_final_score(
    norm_vector_score: float,
    dim_match_score: float,
    alpha: float = 0.6,
    beta: float = 0.4,
) -> float:
    """融合向量相似度和维度匹配度.

    Args:
        norm_vector_score: 归一化后的向量分数 [0, 1]
        dim_match_score: 维度匹配分数 [0, 1]
        alpha: 向量分数权重
        beta: 维度匹配权重
    """
    return alpha * norm_vector_score + beta * dim_match_score
