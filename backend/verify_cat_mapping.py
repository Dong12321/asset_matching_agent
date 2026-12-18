"""单元测试: 验证 21 命中 + 12 忽略 + 关键 case."""
from __future__ import annotations
import os
os.environ.setdefault("DB_DRIVER", "sqlite")

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))

from app.chat.agent.tools import cat_mapping
from app.chat.agent.tools.style_match import _strict_struct_to_db_cat

# 21 个命中 (预期 -> canonical)
EXPECTED_HIT = {
    "11_lights_diningroom_tuoyuan":  "lighting",
    "31_Sofas_BackgroundWall":       "sofas_backgroundwall",
    "Carpet":                         "carpet",
    "Laundry_cabinet":                "balcony_cabinet",
    "Library_Cabinet":                "book_cabinet",
    "Library_Carpet":                 "carpet",
    "Lounge_sofa":                    "separate_sofa",
    "Sofas_suit_without_carpet":      "sofa",
    "bed_BackgroundWall_tuoyuan":     "bed_backgroundwall",
    "bed_tuoyuan":                    "bed",
    "bedside_table_tuoyuan":          "nightstand",
    "carpet_tuoyuan":                 "carpet",
    "dinning_board":                  "dinning_board",
    "dinning_desk_chairs":            "dinning_table",
    "entrance_cabinet":               "entrance_cabinet",
    "leisure_area_sofa":              "separate_sofa",
    "office_area_chai":               "chair",  # 拼写错误
    "office_area_desk":               "desk",
    "tea_tasting_area_table_chair":   "tea_table",
    "tv_wall":                        "tv",
    "wardrobe":                       "wardrobe",
}

# 12 个未命中 (预期 -> None)
EXPECTED_MISS = {
    "011_Cooker",
    "016_Sink",
    "32_TV_BackgroundWall",
    "bedroom_single_cabinet",
    "curtain",
    "kitchen_cabinet",
    "leisure_area_bay_window_cabinet",
    "leisure_area_bay_window_pad",
    "shower_room",
    "sink",
    "tea_tasting_area_Low_cabinet",
    "tuoyuan_toilet_suit",
}


def main():
    fail = 0
    print("=" * 60)
    print(f"[HIT] 期望命中 {len(EXPECTED_HIT)} 个")
    print("=" * 60)
    for plat, expected_canon in EXPECTED_HIT.items():
        got = _strict_struct_to_db_cat(plat)
        if got == expected_canon:
            print(f"  OK    {plat!r:50s} -> {got!r}")
        else:
            print(f"  FAIL  {plat!r:50s} -> {got!r}  (expected {expected_canon!r})")
            fail += 1

    print()
    print("=" * 60)
    print(f"[MISS] 期望忽略 {len(EXPECTED_MISS)} 个")
    print("=" * 60)
    for plat in EXPECTED_MISS:
        got = _strict_struct_to_db_cat(plat)
        if got is None:
            print(f"  OK    {plat!r:50s} -> None (ignored)")
        else:
            print(f"  FAIL  {plat!r:50s} -> {got!r}  (expected None)")
            fail += 1

    print()
    print("=" * 60)
    print(f"其他边界")
    print("=" * 60)
    for case in [None, "", "完全不存在的 cat"]:
        got = _strict_struct_to_db_cat(case)
        print(f"  {case!r:50s} -> {got!r}")

    print()
    print(f"统计: canonical={len(cat_mapping.CANONICAL_TO_ALIASES)}, "
          f"alias={len(cat_mapping.ALIAS_TO_CANONICAL)}")
    print(f"FAIL 数: {fail}")
    return fail


if __name__ == "__main__":
    sys.exit(main())
