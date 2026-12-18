from app.vector.store import vector_store

collections = vector_store.client.get_collections().collections
print("Qdrant collections:")
for c in collections:
    count = vector_store.client.count(collection_name=c.name).count
    print(f"  {c.name}: {count} points")
