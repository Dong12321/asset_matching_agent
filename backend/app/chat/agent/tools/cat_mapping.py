"""Canonical cat <-> 平台 alias 映射表 (甲方提供 2026-06-11).

设计原则:
  - CANONICAL_TO_ALIASES: canonical (数据库标准 cat) -> 一组平台接口可能返回的 alias
  - ALIAS_TO_CANONICAL: 反向, 平台 alias -> canonical (主要用于 _strict_struct_to_db_cat)
  - 平台 cat 不在 ALIAS_TO_CANONICAL 内 = 忽略 (不参与检索/替换)
  - canonical 必须与 Qdrant 实际 category 字段值一致 (即 Qdrant assets_payload.payload.category)

维护记录:
  2026-06-11 v1: 36 canonical × 75 alias (甲方初版)
  2026-06-12 v1.1: 维持 36 × 75, 甲方确认 dressing_area_finished_table 是 table 的 alias
                  (表格最末行重复, 不算独立 canonical)
  2026-08-15 v1.2: 根据三套真实户型结构信息补充 2 个平台实际 alias:
                  living_room_multi_person_sofa、living_room_side_table
"""
from __future__ import annotations


CANONICAL_TO_ALIASES: dict[str, set[str]] = {
    # 沙发类
    "sofa":                       {"Sofas_suit_without_carpet",
                                  "living_room_multi_person_sofa"},
    "separate_sofa":              {"balcony_single_sofa", "bedroom_single_sofa",
                                  "living_room_single_sofa", "Armchair",
                                  "leisure_area_sofa", "Lounge_sofa"},
    "sofas_backgroundwall":       {"31_Sofas_BackgroundWall"},

    # 餐厅
    "dinning_table":              {"living_room_dining_table",
                                  "04_dinning_desk_chairs",
                                  "dinning_desk_chairs"},
    "dinning_board":              {"dinning_board", "dinning_board_golden"},

    # 玄关 / 储物
    "entrance_cabinet":           {"23_entrance_cabinet", "entrance_cabinet"},
    "storage_cabinet":            {"living_room_storage_cabinet"},
    "book_cabinet":               {"Library_Cabinet", "living_room_Library_Cabinet",
                                  "office_area_bookcase"},

    # 卧室
    "wardrobe":                   {"wardrobe", "wardrobe_golden", "wardrobe_tuoyuan"},
    "bed":                        {"bed_tuoyuan"},
    "bed_backgroundwall":         {"bed_BackgroundWall_tuoyuan"},
    "nightstand":                 {"bedside_table_tuoyuan", "table_lamp"},
    "Library_Desk":               {"bedroom_Library_Desk_suit", "Library_Desk_suit",
                                  "living_room_Library_Desk_suit"},

    # 客厅 / 电视
    "tv":                         {"tv_wall", "02_tv_wall_golden"},

    # 书房
    "desk":                       {"library_desk", "office_area_desk",
                                  "office_area_finished_table"},
    # ★ office_area_chai 是甲方允许的拼写错误 (应是 chair), 也映射到 chair
    "chair":                      {"library_office_area_chair", "office_area_chai",
                                  "office_area_chair"},

    # 茶几 / 地毯 / 灯
    "tea_table":                  {"tea_tasting_area_table_chair", "tearoom_table_chair",
                                  "living_room_side_table"},
    "carpet":                     {"Carpet", "carpet_tuoyuan", "leisure_area_carpet",
                                  "Library_Carpet", "reading_carpet", "tearoom_carpet"},
    "lighting":                   {"11_lights", "11_lights_diningroom_tuoyuan",
                                  "bedroom_chandelier", "kitchen_chandelier",
                                  "Library_Light", "tearoom_light"},

    # 阳台 / 健身
    "balcony_cabinet":            {"Laundry_cabinet", "Laundry_cabinet_golden"},
    "gym":                        {"balcony_fitness_cabinet"},

    # 化妆区
    "table":                      {"dressing_area_table", "dressing_area_finished_table"},
    "dressing_area_chair":        {"dressing_area_chair"},

    # 厨房
    "table_island_station":       {"kitchen_table_island_station",
                                  "kitchen_independent_island_station",
                                  "independent_island_station"},

    # 榻榻米套组
    "tatami_storage_cabinet":     {"tatami_storage_cabinet"},
    "kid_room_tatami_storage_cabinet_modify": {"kid_room_tatami_storage_cabinet_modify"},
    "tatami_bedclothes":          {"tatami_bedclothes"},
    "tatami_bed":                 {"tatami_bed"},
    "kid_room_tatami_bed_modify": {"kid_room_tatami_bed_modify"},
    "tatami_light_tuoyuan":       {"tatami_light_tuoyuan"},
    "tatami_curtain":             {"tatami_curtain"},
    "tatami_wardrobe":            {"tatami_wardrobe"},
    "kid_room_tatami_wardrobe_modify": {"kid_room_tatami_wardrobe_modify"},
    "tatami_chair":               {"tatami_chair"},
    "tatami_desk":                {"tatami_desk", "bathroom_tatami_desk"},

    # 小地毯
    "small_carpet":               {"children_entertainment_area_carpet",
                                  "gaming_room_children_carpet",
                                  "kid_room_children_carpet"},
}

# 反向表: alias -> canonical
ALIAS_TO_CANONICAL: dict[str, str] = {}
for _canon, _aliases in CANONICAL_TO_ALIASES.items():
    for _a in _aliases:
        if _a in ALIAS_TO_CANONICAL and ALIAS_TO_CANONICAL[_a] != _canon:
            raise ValueError(
                f"alias 冲突: {_a!r} 同时属于 "
                f"{ALIAS_TO_CANONICAL[_a]!r} 和 {_canon!r}"
            )
        ALIAS_TO_CANONICAL[_a] = _canon
del _canon, _aliases, _a


# 调试用: 反查某 canonical 下所有 alias
def aliases_of(canonical: str) -> set[str]:
    return CANONICAL_TO_ALIASES.get(canonical, set())


# 调试用: 反查某 alias 是不是被收录
def canonical_of(alias: str) -> str | None:
    return ALIAS_TO_CANONICAL.get(alias)
