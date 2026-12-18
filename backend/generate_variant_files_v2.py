import json
from pathlib import Path
from typing import Any


def replace_id_prefix_in_specific_furniture(si: dict[str, Any], old_id_substring: str, new_prefix: str, old_prefix: str) -> dict[str, Any]:
    """只替换包含 old_id_substring 的 rule_furniture._id 的前缀."""
    import copy
    out = copy.deepcopy(si)
    for room in out.get("rooms", []):
        for rf in room.get("rule_furniture", []):
            old = rf.get("_id", "")
            if old_id_substring in old and old.startswith(old_prefix):
                rf["_id"] = new_prefix + old[len(old_prefix):]
    return out


def replace_suffix_in_specific_furniture(si: dict[str, Any], old_id_substring: str, old_suffix: str, new_suffix: str) -> dict[str, Any]:
    """只替换包含 old_id_substring 的 rule_furniture._id 的后缀."""
    import copy
    out = copy.deepcopy(si)
    for room in out.get("rooms", []):
        for rf in room.get("rule_furniture", []):
            old = rf.get("_id", "")
            if old_id_substring in old and old.endswith(old_suffix):
                rf["_id"] = old[:-len(old_suffix)] + new_suffix
    return out


base = Path(r"C:\Users\25621\Downloads\debug_si_backup")
after = json.loads((base / "af72f64a-c7d2-42aa-9a63-21582e3794f1_20260614_120312_584976_after_patch.json").read_text(encoding="utf-8"))

# 变体 1: /Z/ -> Z:/
v1 = replace_id_prefix_in_specific_furniture(after, "Sofas_suit_without_carpet_000514", "Z:/", "/Z/")
(base / "variant_Z_colon_prefix.json").write_text(json.dumps(v1, ensure_ascii=False, indent=2), encoding="utf-8")

# 变体 2: /Z/003Prod_Model_test_vrscene/ -> Z:/003Prod_Model_test/
v2 = replace_id_prefix_in_specific_furniture(after, "Sofas_suit_without_carpet_000514", "Z:/003Prod_Model_test/", "/Z/003Prod_Model_test_vrscene/")
(base / "variant_Z_003Prod_Model_test_prefix.json").write_text(json.dumps(v2, ensure_ascii=False, indent=2), encoding="utf-8")

# 变体 3: /Z/ -> /data1/khh/ai_design/NAS/
v3 = replace_id_prefix_in_specific_furniture(after, "Sofas_suit_without_carpet_000514", "/data1/khh/ai_design/NAS/", "/Z/")
(base / "variant_data1_NAS_prefix.json").write_text(json.dumps(v3, ensure_ascii=False, indent=2), encoding="utf-8")

# 变体 4: 前缀变 Z:/003Prod_Model_test/ + 后缀 .vrscene -> .max
v4 = replace_suffix_in_specific_furniture(
    replace_id_prefix_in_specific_furniture(after, "Sofas_suit_without_carpet_000514", "Z:/003Prod_Model_test/", "/Z/003Prod_Model_test_vrscene/"),
    "Sofas_suit_without_carpet_000514",
    ".vrscene",
    ".max"
)
(base / "variant_Z_003Prod_Model_test_and_max_suffix.json").write_text(json.dumps(v4, ensure_ascii=False, indent=2), encoding="utf-8")

print("已生成 4 个变体文件到 C:\\Users\\25621\\Downloads\\debug_si_backup\\")
print("  1. variant_Z_colon_prefix.json")
print("  2. variant_Z_003Prod_Model_test_prefix.json")
print("  3. variant_data1_NAS_prefix.json")
print("  4. variant_Z_003Prod_Model_test_and_max_suffix.json")
