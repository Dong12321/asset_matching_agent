from app.vector.store import vector_store
from collections import Counter

cats = Counter()
offset = None
while True:
    results, offset = vector_store.client.scroll(
        collection_name=vector_store.collection,
        limit=1000,
        offset=offset,
        with_payload=True,
    )
    for r in results:
        cat = r.payload.get("category")
        cats[str(cat)] += 1
    if not offset:
        break

print(f"总记录数: {sum(cats.values())}")
print("category 分布:")
for cat, count in cats.most_common(50):
    print(f"  {cat}: {count}")
