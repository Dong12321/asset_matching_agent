from app.vector.store import vector_store
from qdrant_client.http import models
import json

print("=== category 包含 sofa (不区分大小写) ===")
res_sofa = vector_store.client.scroll(
    collection_name=vector_store.collection,
    scroll_filter=models.Filter(
        must=[models.FieldCondition(key="category", match=models.MatchText(text="sofa"))]
    ),
    limit=1000,
    with_payload=True,
)
print(f"命中: {len(res_sofa[0])}")

# 统计颜色分布
from collections import Counter
color_counter = Counter()
black_assets = []
for r in res_sofa[0]:
    p = r.payload
    hue = p.get("Hue_category_dominant") or p.get("Hue_dominant") or "Unknown"
    color_counter[hue] += 1
    if str(hue).lower() == "black":
        black_assets.append({
            "modelID": p.get("modelID"),
            "modelName": p.get("modelName"),
            "filePath": p.get("filePath"),
            "Hue_category_dominant": p.get("Hue_category_dominant"),
            "Hue_dominant": p.get("Hue_dominant"),
            "styleList": p.get("styleList"),
        })

print(f"\n沙发颜色分布:")
for color, count in color_counter.most_common():
    print(f"  {color}: {count}")

print(f"\n=== 黑色沙发 (Hue_category_dominant=Black 或 Hue_dominant=Black) ===")
print(f"命中: {len(black_assets)}")
for a in black_assets[:20]:
    print(json.dumps(a, ensure_ascii=False, indent=2))
