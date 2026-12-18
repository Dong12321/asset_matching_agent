"""Stage 3 子包: 候选选优.

v2 简化: 规则取 #1 (硬校验 cat), 保留 LLM 接口供 v3.
"""
from .select_best_per_asset import (  # noqa: F401
    select_best_by_rule,
    select_best_per_asset,
    select_best_with_llm,
)
