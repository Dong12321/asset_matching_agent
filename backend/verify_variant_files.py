import json
from pathlib import Path

base = Path(r"C:\Users\25621\Downloads\debug_si_backup")
files = [
    "af72f64a-c7d2-42aa-9a63-21582e3794f1_20260614_120312_584976_after_patch.json",
    "variant_Z_colon_prefix.json",
    "variant_Z_003Prod_Model_test_prefix.json",
    "variant_data1_NAS_prefix.json",
    "variant_Z_003Prod_Model_test_and_max_suffix.json",
]

for fname in files:
    si = json.loads((base / fname).read_text(encoding="utf-8"))
    for room in si.get("rooms", []):
        if room.get("_id") == "livingroom_0":
            for rf in room.get("rule_furniture", []):
                if "Sofas_suit_without_carpet" in rf.get("_id", ""):
                    print(f"{fname}:\n  {rf.get('_id')}\n")
                    break
            break
