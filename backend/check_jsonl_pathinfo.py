import json
from pathlib import Path

target = "37288046908933292"
path = Path(r'D:\CodeProject\家居_检索\all.jsonl')
print(f"Searching {path} for modelID={target}")
with path.open('r', encoding='utf-8') as f:
    for i, line in enumerate(f, 1):
        if target in line:
            data = json.loads(line)
            print(f"\nLine {i}:")
            print(json.dumps({
                "modelID": data.get("modelID"),
                "modelName": data.get("modelName"),
                "category": data.get("category"),
                "styleList": data.get("styleList"),
                "pathInfoList": data.get("pathInfoList"),
            }, ensure_ascii=False, indent=2))
            break

# 也统计有多少条 pathInfoList 非空
print("\n统计 all.jsonl pathInfoList 情况...")
total = 0
has_pathinfo = 0
empty_pathinfo = 0
with path.open('r', encoding='utf-8') as f:
    for line in f:
        total += 1
        data = json.loads(line)
        pil = data.get("pathInfoList")
        if pil and len(pil) > 0:
            has_pathinfo += 1
        else:
            empty_pathinfo += 1

print(f"总记录: {total}")
print(f"有 pathInfoList: {has_pathinfo}")
print(f"无 pathInfoList: {empty_pathinfo}")
