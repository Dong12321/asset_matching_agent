import json
from pathlib import Path

base = Path(r"C:\Users\25621\Downloads\debug_si_backup")

before = json.loads((base / "new_before.json").read_text(encoding="utf-8"))
after = json.loads((base / "new_after.json").read_text(encoding="utf-8"))

print("BEFORE 沙发 _id:")
for room in before.get("rooms", []):
    if room.get("_id") == "livingroom_0":
        for rf in room.get("rule_furniture", []):
            if "Sofas_suit_without_carpet" in rf.get("_id", ""):
                print(f"  {rf.get('_id')}")
                break
        break

print("\nAFTER 沙发 _id:")
for room in after.get("rooms", []):
    if room.get("_id") == "livingroom_0":
        for rf in room.get("rule_furniture", []):
            if "Sofas_suit_without_carpet" in rf.get("_id", ""):
                print(f"  {rf.get('_id')}")
                break
        break

# Count differences
before_ids = set()
after_ids = set()
for room in before.get("rooms", []):
    for rf in room.get("rule_furniture", []):
        before_ids.add(rf.get("_id", ""))
for room in after.get("rooms", []):
    for rf in room.get("rule_furniture", []):
        after_ids.add(rf.get("_id", ""))

only_before = before_ids - after_ids
only_after = after_ids - before_ids
print(f"\n只在 before 中的 _id 数量: {len(only_before)}")
for _id in sorted(only_before):
    print(f"  {_id}")
print(f"\n只在 after 中的 _id 数量: {len(only_after)}")
for _id in sorted(only_after):
    print(f"  {_id}")
