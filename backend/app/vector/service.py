"""
向量搜索服务
集成 Embedding 生成 + Qdrant 搜索 + Rerank
"""
from __future__ import annotations

import logging
import threading
from typing import Any, Optional

import httpx
from qdrant_client.http import models

from app.config import settings
from app.vector.store import vector_store

logger = logging.getLogger(__name__)

_EMBEDDING_CACHE: dict[str, list[float]] = {}
_EMBEDDING_CACHE_LOCK = threading.Lock()
_SEMAPHORE = threading.BoundedSemaphore(max(1, settings.MODEL_API_MAX_CONCURRENCY))

RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}


class VectorService:
    """向量搜索服务：Embedding + Qdrant + Rerank"""

    def generate_embedding(self, text: str) -> list[float]:
        """生成文本 Embedding"""
        if not text:
            return []

        # 缓存
        with _EMBEDDING_CACHE_LOCK:
            cached = _EMBEDDING_CACHE.get(text)
        if cached is not None:
            return list(cached)

        api_key = settings.EMBEDDING_API_KEY or settings.VL_API_KEY
        model = settings.EMBEDDING_MODEL
        base_url = settings.EMBEDDING_BASE_URL or settings.VL_BASE_URL
        api_url = f"{base_url}/embeddings"

        data = self._post_model_json(api_url, {
            "model": model,
            "input": text,
            "encoding_format": "float",
        }, api_key)

        embedding = data["data"][0]["embedding"]

        with _EMBEDDING_CACHE_LOCK:
            _EMBEDDING_CACHE[text] = embedding
        return list(embedding)

    def search(
        self,
        query: str,
        filters: Optional[dict[str, Any]] = None,
        limit: int = 20,
        threshold: float = 0.7,
    ) -> list[dict[str, Any]]:
        """语义搜索"""
        query_vector = self.generate_embedding(query)
        if not query_vector:
            return []

        query_filter = vector_store.build_filter(filters) if filters else None
        results = vector_store.search(
            query_vector=query_vector,
            limit=min(limit * 3, 100),
            score_threshold=threshold,
            query_filter=query_filter,
            collection_name=settings.QDRANT_SEARCH_COLLECTION,
        )

        if results and len(results) > 1 and settings.RERANKER_MODEL:
            return self._rerank(query, results, top_k=limit)
        return results[:limit]

    def upsert_asset(
        self,
        model_id: str,
        annotation: dict[str, Any],
    ) -> None:
        """将打标结果写入向量库"""
        caption = annotation.get("Dense_Caption", "")
        if not caption:
            logger.warning(f"[VectorService] 模型 {model_id} 无 Dense_Caption，跳过写入")
            return

        vector = self.generate_embedding(caption)
        if not vector:
            return

        # 确保集合存在
        vector_store.ensure_collection(vector_size=len(vector))

        # 扁平化 payload
        payload = self._flatten_annotation(model_id, annotation)
        # Qdrant point ID 必须是 UUID 或整数，用 uuid5 基于 model_id 生成确定性 UUID
        import uuid as _uuid
        point_id = str(_uuid.uuid5(_uuid.NAMESPACE_URL, model_id))
        vector_store.upsert_point(
            point_id=point_id,
            vector=vector,
            payload=payload,
        )
        logger.info(f"[VectorService] 模型 {model_id} 写入向量库成功 (point_id={point_id})")

    def _flatten_annotation(self, model_id: str, annotation: dict[str, Any]) -> dict[str, Any]:
        """扁平化打标结果为 Qdrant payload"""
        payload: dict[str, Any] = {"modelID": model_id}

        def _flatten(obj: Any) -> None:
            if isinstance(obj, dict):
                for key, value in obj.items():
                    if isinstance(value, dict):
                        _flatten(value)
                    elif isinstance(value, list):
                        payload[key] = [str(v) for v in value]
                    elif value is not None:
                        payload[key] = str(value)
            elif isinstance(obj, list):
                for item in obj:
                    _flatten(item)

        _flatten(annotation)
        return payload

    def _rerank(self, query: str, results: list[dict[str, Any]], top_k: int = 10) -> list[dict[str, Any]]:
        """Rerank 搜索结果"""
        try:
            api_key = settings.SILICON_API_KEY
            reranker_model = settings.RERANKER_MODEL
            api_url = f"{settings.SILICON_BASE_URL}/rerank"

            documents = [r["payload"].get("Dense_Caption", "") for r in results]
            data = self._post_model_json(api_url, {
                "model": reranker_model,
                "query": query,
                "documents": documents,
                "top_n": min(top_k, len(documents)),
                "return_documents": False,
            }, api_key)

            reranked = []
            for item in data.get("results", []):
                idx = item["index"]
                if idx < len(results):
                    results[idx]["score"] = item["relevance_score"]
                    reranked.append(results[idx])
            return reranked or results[:top_k]
        except Exception as e:
            logger.warning(f"[VectorService] Rerank 失败: {e}")
            return results[:top_k]

    def _post_model_json(self, api_url: str, payload: dict[str, Any], api_key: str) -> dict[str, Any]:
        retries = settings.MODEL_API_RETRIES
        timeout = settings.MODEL_API_TIMEOUT
        base_delay = settings.MODEL_API_RETRY_BASE_DELAY

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        last_error: Exception | None = None
        for attempt in range(1, retries + 1):
            try:
                with _SEMAPHORE:
                    resp = httpx.post(api_url, headers=headers, json=payload, timeout=timeout)
                resp.raise_for_status()
                return resp.json()
            except httpx.HTTPStatusError as exc:
                status_code = exc.response.status_code
                last_error = exc
                if status_code not in RETRYABLE_STATUS_CODES or attempt >= retries:
                    raise
            except httpx.RequestException as exc:
                last_error = exc
                if attempt >= retries:
                    raise
            import time
            time.sleep(base_delay * attempt)

        if last_error is not None:
            raise last_error
        raise RuntimeError("Model API request failed")


vector_service = VectorService()
