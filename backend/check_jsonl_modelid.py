import json
from pathlib import Path

target = "37288046908933292"
path = Path(r'D:\CodeProject\家居_检索\data_with_embeddings1_corrected.jsonl')
print(f"Searching {path} for modelID={target}")
found = 0
with path.open('r', encoding='utf-8') as f:
    for i, line in enumerate(f, 1):
        if target in line:
            found += 1
            data = json.loads(line)
            print(f"\nLine {i}:")
            print(json.dumps({
                "modelID": data.get("modelID"),
                "modelName": data.get("modelName"),
                "filePath": data.get("filePath"),
                "category": data.get("category"),
                "Hue_category_dominant": data.get("Hue_category_dominant"),
                "styleList": data.get("styleList"),
            }, ensure_ascii=False, indent=2))
            if found >= 3:
                break

print(f"\nTotal lines containing {target}: {found}")
