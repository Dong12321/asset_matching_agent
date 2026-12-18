"""
将 data_with_embeddings.jsonl 导入 Qdrant 纯 Payload 集合
用法:
    cd backend
    python import_payload.py [--collection assets_payload] [--batch 100]
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import uuid
from pathlib import Path

# 把 backend 加入路径，方便 import app
PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.vector.payload_store import PayloadStore

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

# 需要解析成 Python 列表/字典的字符串字段
_PARSE_LIST_FIELDS = {"styleList", "spaceIDList", "spaceList", "Color_Value"}

# size 嵌套字段展平映射
_SIZE_FIELDS = {
    "size.length": "size_length",
    "size.width": "size_width",
    "size.height": "size_height",
}


def _safe_eval_list(value: Any) -> list[Any]:
    """安全地把字符串形式的 Python 列表解析为 list"""
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            import ast
            parsed = ast.literal_eval(value)
            if isinstance(parsed, list):
                return parsed
        except Exception:
            pass
        # 兜底：按逗号分割
        return [v.strip() for v in value.split(",") if v.strip()]
    return []


def _clean_payload(raw: dict[str, Any]) -> dict[str, Any]:
    """清洗单条记录，展平嵌套、解析字符串列表、剔除空值"""
    payload: dict[str, Any] = {}

    for key, value in raw.items():
        # 跳过 embedding 字段
        if key.startswith("embedding"):
            continue

        # 跳过 None
        if value is None:
            continue

        # 展平 size 嵌套
        if key in _SIZE_FIELDS:
            payload[_SIZE_FIELDS[key]] = value
            continue

        # 解析字符串列表字段
        if key in _PARSE_LIST_FIELDS:
            payload[key] = _safe_eval_list(value)
            continue

        # 其余字段统一转字符串（保证 Qdrant payload 一致性）
        # 但保留数字类型，方便后续范围过滤
        if isinstance(value, (int, float)):
            payload[key] = value
        elif isinstance(value, str):
            payload[key] = value
        else:
            payload[key] = str(value)

    return payload


def _generate_point_id(model_id: Any) -> str:
    """基于 model_id 生成确定性 UUID"""
    if isinstance(model_id, int):
        model_id = str(model_id)
    return str(uuid.uuid5(uuid.NAMESPACE_URL, str(model_id)))


def import_jsonl(
    jsonl_path: Path,
    collection_name: str = "assets_payload",
    batch_size: int = 100,
    vector_size: int = 1,
) -> None:
    store = PayloadStore(collection_name=collection_name)
    store.ensure_collection(vector_size=vector_size)

    total = 0
    batch: list[tuple[str, dict[str, Any]]] = []

    with jsonl_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                raw = json.loads(line)
            except json.JSONDecodeError as e:
                logger.warning(f"JSON 解析失败，跳过: {e}")
                continue

            model_id = raw.get("modelID")
            if model_id is None:
                logger.warning("记录缺少 modelID，跳过")
                continue

            point_id = _generate_point_id(model_id)
            payload = _clean_payload(raw)
            batch.append((point_id, payload))

            if len(batch) >= batch_size:
                store.batch_upsert_payloads(batch, vector_size=vector_size)
                total += len(batch)
                logger.info(f"已导入 {total} 条...")
                batch.clear()

    if batch:
        store.batch_upsert_payloads(batch, vector_size=vector_size)
        total += len(batch)

    logger.info(f"导入完成，共 {total} 条，集合: {collection_name}")


def main() -> None:
    parser = argparse.ArgumentParser(description="导入 JSONL 到 Qdrant Payload 集合")
    parser.add_argument(
        "--input",
        type=Path,
        default=Path(__file__).resolve().parent.parent / "data_with_embeddings.jsonl",
        help="输入 JSONL 文件路径",
    )
    parser.add_argument(
        "--collection",
        type=str,
        default="assets_payload",
        help="Qdrant 集合名称",
    )
    parser.add_argument(
        "--batch",
        type=int,
        default=100,
        help="批量写入大小",
    )
    parser.add_argument(
        "--vector-size",
        type=int,
        default=1,
        help="占位向量维度（默认 1）",
    )
    args = parser.parse_args()

    if not args.input.exists():
        logger.error(f"文件不存在: {args.input}")
        sys.exit(1)

    import_jsonl(
        jsonl_path=args.input,
        collection_name=args.collection,
        batch_size=args.batch,
        vector_size=args.vector_size,
    )


if __name__ == "__main__":
    main()
