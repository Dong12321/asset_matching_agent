"""
纯 Payload 检索服务
提供基于结构化字段过滤的资产检索，不依赖向量
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from app.vector.payload_store import payload_store, PayloadStore

logger = logging.getLogger(__name__)


class PayloadService:
    """纯 Payload 资产检索服务"""

    def __init__(self, store: Optional[PayloadStore] = None) -> None:
        self.store = store or payload_store

    def search(
        self,
        filters: Optional[dict[str, Any]] = None,
        limit: int = 20,
        offset: Optional[str] = None,
    ) -> dict[str, Any]:
        """基于 filter 检索资产
        返回格式兼容现有前端：
        {
            "items": [{"id": ..., "payload": ...}],
            "total": 100,
            "next_offset": "..."
        }
        """
        query_filter = self.store.build_filter(filters) if filters else None

        results, next_offset = self.store.scroll(
            query_filter=query_filter,
            limit=limit,
            offset=offset,
        )

        # 统计总数（仅在第一页时计算，避免重复）
        total = None
        if offset is None:
            total = self.store.count(query_filter=query_filter)

        return {
            "items": results,
            "total": total,
            "next_offset": next_offset,
        }

    def get_assets_batch(self, model_ids: list[str]) -> dict[str, dict[str, Any]]:
        """批量查询多个 model_id, 返回 {model_id: {id, payload}}

        适用于已经知道精确 modelID 的场景（如 get_room_assets 解析出来的 asset_id），
        不做偏差匹配，一次性从 Qdrant retrieve 多个点。
        """
        if not model_ids:
            return {}
        records = self.store.get_multiple(model_ids)
        result: dict[str, dict[str, Any]] = {}
        for r in records:
            rid = r.get("id", "")
            if rid:
                result[rid] = r
        # 对没查到的 model_id 记一个空 dict
        for mid in model_ids:
            mid_str = str(mid)
            if mid_str not in result:
                result[mid_str] = None
        return result

    def get_asset(self, model_id: str) -> Optional[dict[str, Any]]:
        """根据 model_id 获取单条资产，支持偏差匹配

        由于不同系统间的精度/导入差异，Qdrant 中的 point_id 可能与
        原始 modelID 存在 ±1 甚至更大的偏差。这里逐步扩大容忍度查询，
        返回最接近的资产。
        """
        try:
            base_id = int(model_id)
        except (ValueError, TypeError):
            return None

        # 逐步扩大偏差范围查询（先去重避免重复查询）
        _TOLERANCE_STEPS = [0, 1, 2, 5, 10, 20, 50, 100]
        seen_ids = set()
        for tolerance in _TOLERANCE_STEPS:
            new_ids = [base_id + d for d in range(-tolerance, tolerance + 1)
                       if (base_id + d) not in seen_ids]
            if not new_ids:
                continue
            seen_ids.update(new_ids)

            results = self.store.get_multiple(new_ids)
            if results:
                # 按与 base_id 的绝对差排序，返回最接近的
                results.sort(key=lambda r: abs(int(r["id"]) - base_id))
                return results[0]

        return None

    def list_categories(self) -> list[str]:
        """枚举所有 category（示例：通过 scroll 全量去重，小数据集可用）"""
        # 对于 3k+ 数据，直接 scroll 全量取 category 字段即可
        categories: set[str] = set()
        offset: Optional[str] = None
        while True:
            results, offset = self.store.scroll(limit=1000, offset=offset)
            for r in results:
                cat = r.get("payload", {}).get("category")
                if cat:
                    categories.add(str(cat))
            if not offset:
                break
        return sorted(categories)

    def list_styles(self) -> list[str]:
        """枚举所有 style"""
        styles: set[str] = set()
        offset: Optional[str] = None
        while True:
            results, offset = self.store.scroll(limit=1000, offset=offset)
            for r in results:
                style_list = r.get("payload", {}).get("styleList")
                if isinstance(style_list, list):
                    styles.update(str(s) for s in style_list)
                elif isinstance(style_list, str):
                    # 新格式：styleList 是字符串 "['法式中古风']"，需要解析
                    try:
                        import ast
                        parsed = ast.literal_eval(style_list)
                        if isinstance(parsed, (list, tuple)):
                            styles.update(str(s) for s in parsed)
                        else:
                            styles.add(str(parsed))
                    except (ValueError, SyntaxError):
                        styles.add(style_list)
            if not offset:
                break
        return sorted(styles)


payload_service = PayloadService()
