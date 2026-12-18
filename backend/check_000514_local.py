from app.vector.store import vector_store
from qdrant_client.http import models
import json

exact_file_path = "/data1/khh/ai_design/NAS/003Prod_Model_test_vrscene/0001_tuoyuan_available_suits_checked/Sofas_suit_without_carpet/Sofas_suit_without_carpet_000514/Sofas_suit_without_carpet_000514.vrscene"

print("精确 filePath 查询:")
res = vector_store.client.scroll(
    collection_name=vector_store.collection,
    scroll_filter=models.Filter(
        must=[models.FieldCondition(key="filePath", match=models.MatchText(text=exact_file_path))]
    ),
    limit=10,
    with_payload=True,
)
print(f"命中: {len(res[0])}")
for r in res[0]:
    p = r.payload
    print(json.dumps({
        "modelID": p.get("modelID"),
        "modelName": p.get("modelName"),
        "filePath": p.get("filePath"),
        "category": p.get("category"),
    }, ensure_ascii=False, indent=2))

print("\n按 filePath 子串 '_000514' 查询:")
res2 = vector_store.client.scroll(
    collection_name=vector_store.collection,
    scroll_filter=models.Filter(
        must=[models.FieldCondition(key="filePath", match=models.MatchText(text="_000514"))]
    ),
    limit=20,
    with_payload=True,
)
print(f"命中: {len(res2[0])}")
for r in res2[0]:
    p = r.payload
    print(f"  modelID={p.get('modelID')} filePath={p.get('filePath')}")

print("\n按 modelID 查询:")
for mid in ["000514", "514", 514]:
    rec = vector_store.client.retrieve(
        collection_name=vector_store.collection,
        ids=[mid],
        with_payload=True,
    )
    print(f"  id={mid}: {'未找到' if not rec else '找到'}")
    if rec:
        p = rec[0].payload
        print(f"    filePath={p.get('filePath')}")
