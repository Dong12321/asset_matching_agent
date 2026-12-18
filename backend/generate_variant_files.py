import json
from pathlib import Path
from typing import Any


def replace_id_prefix(si: dict[str, Any], old_prefix: str, new_prefix: str) -> dict[str, Any]:
    import copy
    out = copy.deepcopy(si)
    for room in out.get("rooms", []):
        for rf in room.get("rule_furniture", []):
            old = rf.get("_id", "")
            if old.startswith(old_prefix):
                rf["_id"] = new_prefix + old[len(old_prefix):]
    return out


def replace_suffix(si: dict[str, Any], old: str, new: str) -> dict[str, Any]:
    import copy
    out = copy.deepcopy(si)
    for room in out.get("rooms", []):
        for rf in room.get("rule_furniture", []):
            _id = rf.get("_id", "")
            if _id.endswith(old):
                rf["_id"] = _id[:-len(old)] + new
    return out


base = Path(r"C:\Users\25621\Downloads\debug_si_backup")
after = json.loads((base / "af72f64a-c7d2-42aa-9a63-21582e3794f1_20260614_120312_584976_after_patch.json").read_text(encoding="utf-8"))

# 变体 1: /Z/ -> Z:/
v1 = replace_id_prefix(after, "/Z/", "Z:/")
(base / "variant_1_Z_colon_prefix.json").write_text(json.dumps(v1, ensure_ascii=False, indent=2), encoding="utf-8")

# 变体 2: /Z/003Prod_Model_test_vrscene/ -> Z:/003Prod_Model_test/
v2 = replace_id_prefix(after, "/Z/003Prod_Model_test_vrscene/", "Z:/003Prod_Model_test/")
(base / "variant_2_Z_003Prod_Model_test_prefix.json").write_text(json.dumps(v2, ensure_ascii=False, indent=2), encoding="utf-8")

# 变体 3: 前缀变 + .vrscene -> .max
v3 = replace_suffix(
    replace_id_prefix(after, "/Z/003Prod_Model_test_vrscene/", "Z:/003Prod_Model_test/"),
    ".vrscene",
    ".max"
)
(base / "variant_3_Z_003Prod_Model_test_and_max_suffix.json").write_text(json.dumps(v3, ensure_ascii=False, indent=2), encoding="utf-8")

print("已生成 3 个变体文件到 C:\\Users\\25621\\Downloads\\debug_si_backup\\")
print("  1. variant_1_Z_colon_prefix.json")
print("  2. variant_2_Z_003Prod_Model_test_prefix.json")
print("  3. variant_3_Z_003Prod_Model_test_and_max_suffix.json")
