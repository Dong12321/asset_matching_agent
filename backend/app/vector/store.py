"""
Qdrant 向量存储适配层
参考: 家居检索_Qdrant交接包
"""
from __future__ import annotations

import logging
from threading import Lock
from typing import Any, Optional

from qdrant_client import QdrantClient
from qdrant_client.http import models

from app.config import settings

logger = logging.getLogger(__name__)

_CLIENT_CACHE: dict[str, QdrantClient] = {}
_CLIENT_CACHE_LOCK = Lock()


def _get_client() -> QdrantClient:
    cache_key = f"{settings.QDRANT_HOST}:{settings.QDRANT_PORT}"
    cached = _CLIENT_CACHE.get(cache_key)
    if cached is not None:
        return cached

    with _CLIENT_CACHE_LOCK:
        cached = _CLIENT_CACHE.get(cache_key)
        if cached is not None:
            return cached
        client = QdrantClient(":memory:") if settings.LOCAL_DEMO else QdrantClient(
            host=settings.QDRANT_HOST,
            port=settings.QDRANT_PORT,
            api_key=settings.QDRANT_API_KEY or None,
        )
        _CLIENT_CACHE[cache_key] = client
        return client


class VectorStore:
    """Qdrant 向量存储"""

    def __init__(self) -> None:
        self.client = _get_client()
        self.collection = settings.QDRANT_COLLECTION

    def ensure_collection(self, vector_size: int = 1024) -> None:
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
            logger.info(f"[VectorStore] 创建集合: {self.collection}, dim={vector_size}")

    def upsert_point(self, point_id: str, vector: list[float], payload: dict[str, Any]) -> None:
        point = models.PointStruct(id=point_id, vector=vector, payload=payload)
        self.client.upsert(collection_name=self.collection, points=[point], wait=True)

    def batch_upsert(self, points: list[models.PointStruct]) -> None:
        self.client.upsert(collection_name=self.collection, points=points, wait=True)

    def search(
        self,
        query_vector: list[float],
        limit: int = 20,
        score_threshold: float = 0.7,
        query_filter: Optional[models.Filter] = None,
        collection_name: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        response = self.client.query_points(
            collection_name=collection_name or self.collection,
            query=query_vector,
            query_filter=query_filter,
            limit=limit,
            with_payload=True,
            with_vectors=False,
            score_threshold=score_threshold,
        )
        return [
            {"id": str(p.id), "score": float(p.score), "payload": p.payload or {}}
            for p in response.points
        ]

    def get(self, point_id: str) -> Optional[dict[str, Any]]:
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

    def delete(self, point_id: str) -> None:
        self.client.delete(
            collection_name=self.collection,
            points_selector=[point_id],
            wait=True,
        )

    def build_filter(self, filters: dict[str, Any]) -> Optional[models.Filter]:
        if not filters:
            return None
        conditions: list[models.FieldCondition] = []
        for key, value in filters.items():
            if value is None:
                continue
            if isinstance(value, (list, tuple)):
                cleaned = [str(v) for v in value if v is not None]
                if cleaned:
                    conditions.append(
                        models.FieldCondition(key=key, match=models.MatchAny(any=cleaned))
                    )
            else:
                conditions.append(
                    models.FieldCondition(key=key, match=models.MatchValue(value=str(value)))
                )
        return models.Filter(must=conditions) if conditions else None


vector_store = VectorStore()
