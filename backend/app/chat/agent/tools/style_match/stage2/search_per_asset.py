"""★ 卡点 2: search_per_asset (Stage 2 orchestrator - 单资产完整检索).

编排: 多路召回 + 综合排序.
每个 AssetTask 自带 search_query / search_tags, 所有 task 并发跑.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from ..shared.models import AssetTask
from .multi_path_search import multi_path_search

logger = logging.getLogger(__name__)


async def search_one_asset(
    task: AssetTask,
    **kwargs: Any,
) -> list[dict]:
    """Stage 2 单资产: 多路召回 + 综合排序.

    Args:
        task: 待检索资产, 自带 search_query / search_tags / category
        **kwargs: 透传给 multi_path_search 的可选参数

    Returns:
        排序后的候选列表.
    """
    return await multi_path_search(task, **kwargs)


async def search_per_asset(
    tasks: list[AssetTask],
    **kwargs: Any,
) -> list[list[dict]]:
    """Stage 2 全并发: 跑所有 task, 返回每个 task 的候选列表.

    Args:
        tasks: Stage 1 输出的 AssetTask 列表
        **kwargs: 透传给 multi_path_search 的可选参数

    一个 task 失败不影响其它 (gather + return_exceptions).
    """
    if not tasks:
        return []
    results_raw = await asyncio.gather(
        *[search_one_asset(t, **kwargs) for t in tasks],
        return_exceptions=True,
    )
    out: list[list[dict]] = []
    for i, r in enumerate(results_raw):
        if isinstance(r, Exception):
            logger.warning(f"search_one_asset failed for task[{i}]: {r}")
            out.append([])
        else:
            out.append(r)
    return out
