"""
Qdrant Payload-Only 存储适配层
用于纯结构化数据检索（无向量），独立 collection 避免与向量库混淆
"""
from __future__ import annotations

import logging
from typing import Any, Optional

from qdrant_client.http import models

from app.vector.store import _get_client
from app.config import settings

logger = logging.getLogger(__name__)

# 默认纯 payload 集合名，可通过环境变量覆盖
PAYLOAD_COLLECTION: str = getattr(settings, "QDRANT_PAYLOAD_COLLECTION", "assets_payload")


class PayloadStore:
    """Qdrant Payload-Only 存储：只存结构化字段，检索依赖 filter/scroll"""

    def __init__(self, collection_name: Optional[str] = None) -> None:
        self.client = _get_client()
        self.collection = collection_name or PAYLOAD_COLLECTION

    def ensure_collection(self, vector_size: int = 1) -> None:
        """创建集合并使用极小占位向量（Qdrant 必须指定向量配置）"""
        collections = self.client.get_collections().collections
        names = [c.name for c in collections]
        if self.collection not in names:
            self.client.create_collection(
                collection_name=self.collection,
                vectors_config=models.VectorParams(
                    size=vector_size,
                    distance=models.Distance.COSINE,
                ),
            )
            logger.info(f"[PayloadStore] 创建集合: {self.collection}, dim={vector_size}")

    def upsert_payload(
        self,
        point_id: str,
        payload: dict[str, Any],
        vector: Optional[list[float]] = None,
    ) -> None:
        """写入/更新单个 payload；vector 默认用占位零向量"""
        _vector = vector if vector is not None else [0.0] * 1
        point = models.PointStruct(id=point_id, vector=_vector, payload=payload)
        self.client.upsert(collection_name=self.collection, points=[point], wait=True)

    def batch_upsert_payloads(
        self,
        items: list[tuple[str, dict[str, Any]]],
        vector_size: int = 1,
    ) -> None:
        """批量写入 payload
        items: [(point_id, payload), ...]
        """
        dummy_vector = [0.0] * vector_size
        points = [
            models.PointStruct(id=pid, vector=dummy_vector, payload=payload)
            for pid, payload in items
        ]
        self.client.upsert(collection_name=self.collection, points=points, wait=True)

    def scroll(
        self,
        query_filter: Optional[models.Filter] = None,
        limit: int = 20,
        offset: Optional[str] = None,
        with_payload: bool = True,
    ) -> tuple[list[dict[str, Any]], Optional[str]]:
        """基于 filter 的纯 payload 检索（scroll）
        返回: (结果列表, 下一页 offset)
        """
        response = self.client.scroll(
            collection_name=self.collection,
            scroll_filter=query_filter,
            limit=limit,
            offset=offset,
            with_payload=with_payload,
            with_vectors=False,
        )
        results = [
            {"id": str(p.id), "payload": p.payload or {}}
            for p in response[0]
        ]
        next_offset = response[1] if response[1] else None
        return results, next_offset

    def count(self, query_filter: Optional[models.Filter] = None) -> int:
        """统计满足条件的记录数"""
        result = self.client.count(
            collection_name=self.collection,
            count_filter=query_filter,
        )
        return result.count

    def get(self, point_id) -> Optional[dict[str, Any]]:
        # 向量库 point ID 为整数，确保传入正确类型
        try:
            point_id = int(point_id)
        except (ValueError, TypeError):
            pass
        records = self.client.retrieve(
            collection_name=self.collection,
            ids=[point_id],
            with_payload=True,
            with_vectors=False,
        )
        if not records:
            return None
        r = records[0]
        return {"id": str(r.id), "payload": r.payload or {}}

    def get_multiple(self, point_ids: list) -> list[dict[str, Any]]:
        """批量查询多个 point_id"""
        ids = []
        for pid in point_ids:
            try:
                ids.append(int(pid))
            except (ValueError, TypeError):
                ids.append(pid)
        if not ids:
            return []
        records = self.client.retrieve(
            collection_name=self.collection,
            ids=ids,
            with_payload=True,
            with_vectors=False,
        )
        return [{"id": str(r.id), "payload": r.payload or {}} for r in records]

    def delete(self, point_id: str) -> None:
        self.client.delete(
            collection_name=self.collection,
            points_selector=[point_id],
            wait=True,
        )

    # 需要用 MatchText 模糊匹配的字段：
    # 1. 字符串列表格式（如 styleList 存储为 "['奶油风']"）
    # 2. 枚举值包含下划线/连字符，精确匹配容易漏（如 White_Cream）
    _FUZZY_MATCH_FIELDS = {
        "styleList", "spaceList",
        "Hue_category_dominant", "Mat_category_dominant", "Tone_Level",
        "Surface_Pattern", "Mat_Tactility", "Complexity",
        "Line_Style", "Corner_Type", "Form_Support", "Visual_Mass",
        "Facade_Visibility", "Panel_Style", "Handle_Style",
        "Light_Interaction", "Artistic_Form",
        "Application_Area", "Texture_Scale", "Spatial_Effect",
        # 注意：category 不使用模糊匹配，避免 sofa 匹配到 sofa_background
    }

    def build_filter(self, filters: dict[str, Any]) -> Optional[models.Filter]:
        """构造 Qdrant Filter，支持 MatchValue / MatchAny / MatchText"""
        if not filters:
            return None
        conditions: list[models.FieldCondition] = []
        for key, value in filters.items():
            if value is None:
                continue
            # styleList/spaceList 等字段存储为数组 ["xxx"]，使用精确元素匹配
            if key in self._FUZZY_MATCH_FIELDS and isinstance(value, str) and not (value.startswith("%") and value.endswith("%")):
                conditions.append(
                    models.FieldCondition(key=key, match=models.MatchAny(any=[value]))
                )
            elif isinstance(value, (list, tuple)):
                cleaned = [str(v) for v in value if v is not None]
                if cleaned:
                    conditions.append(
                        models.FieldCondition(key=key, match=models.MatchAny(any=cleaned))
                    )
            elif isinstance(value, str) and value.startswith("%") and value.endswith("%"):
                # 模糊匹配约定: %keyword% → MatchText
                keyword = value[1:-1]
                if keyword:
                    conditions.append(
                        models.FieldCondition(key=key, match=models.MatchText(text=keyword))
                    )
            else:
                conditions.append(
                    models.FieldCondition(key=key, match=models.MatchValue(value=str(value)))
                )
        return models.Filter(must=conditions) if conditions else None


payload_store = PayloadStore()
