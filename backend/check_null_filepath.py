import json
from pathlib import Path

path = Path(r'D:\CodeProject\家居_检索\all.jsonl')

total = 0
null_filepath = 0
null_hue = 0
null_category = 0

with path.open('r', encoding='utf-8') as f:
    for line in f:
        total += 1
        data = json.loads(line)
        if not data.get("filePath"):
            null_filepath += 1
        if not data.get("Hue_category_dominant"):
            null_hue += 1
        if not data.get("category"):
            null_category += 1

print(f"总记录数: {total}")
print(f"filePath 为空: {null_filepath} ({null_filepath/total*100:.1f}%)")
print(f"Hue_category_dominant 为空: {null_hue} ({null_hue/total*100:.1f}%)")
print(f"category 为空: {null_category} ({null_category/total*100:.1f}%)")
