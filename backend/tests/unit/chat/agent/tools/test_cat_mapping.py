"""cat_mapping.py 表内一致性与甲方 v2 真值表回归.

锁定:
  - canonical / alias 数量
  - 无 alias 冲突 (一个 alias 只能属于一个 canonical)
  - 正向表与反向表 1:1 一致
  - 关键事实: dressing_area_finished_table 是独立 canonical (v2 修正)
  - 关键事实: office_area_chai (甲方允许的拼写错误) 仍映射到 chair
"""
from app.chat.agent.tools import cat_mapping as cm


class TestCanonicalCount:
    def test_canonical_count_36(self):
        # v1.1: 维持 36 canonical (dressing_area_finished_table 是 table 的 alias)
        assert len(cm.CANONICAL_TO_ALIASES) == 36

    def test_alias_count_77(self):
        # v1.2: 甲方 75 个初始 alias + 真实场景补充 2 个 alias
        assert len(cm.ALIAS_TO_CANONICAL) == 77


class TestNoAliasConflict:
    """启动时已经 raise, 这里再加一道保险."""

    def test_正向与反向表1to1一致(self):
        # 每个 alias 都能在反向表里找到, 且只对应 1 个 canonical
        for canon, aliases in cm.CANONICAL_TO_ALIASES.items():
            for a in aliases:
                assert a in cm.ALIAS_TO_CANONICAL, f"alias 缺失反向映射: {a!r}"
                assert cm.ALIAS_TO_CANONICAL[a] == canon, (
                    f"alias {a!r} 期望 {canon!r}, 实际 {cm.ALIAS_TO_CANONICAL[a]!r}"
                )

    def test_无重复alias(self):
        # 同一 alias 不会出现在 2 个 canonical 的 alias 集合中
        seen: dict[str, str] = {}
        for canon, aliases in cm.CANONICAL_TO_ALIASES.items():
            for a in aliases:
                if a in seen:
                    assert seen[a] == canon, f"alias 冲突: {a!r}"
                seen[a] = canon


class TestV11SpecificRules:
    """v1.1 事实, 锁住防止回退."""

    def test_dressing_area_finished_table是table的alias(self):
        # 甲方 2026-06-12 确认: 表格最末行重复不算独立 canonical
        assert "dressing_area_finished_table" not in cm.CANONICAL_TO_ALIASES
        assert cm.ALIAS_TO_CANONICAL.get("dressing_area_finished_table") == "table"
        assert "dressing_area_finished_table" in cm.CANONICAL_TO_ALIASES["table"]

    def test_office_area_chai_允许拼写错误(self):
        # 甲方允许 office_area_chai (应是 chair) 走 chair canonical
        assert cm.ALIAS_TO_CANONICAL.get("office_area_chai") == "chair"

    def test_真实场景多人沙发映射到沙发而非背景墙(self):
        assert cm.ALIAS_TO_CANONICAL.get("living_room_multi_person_sofa") == "sofa"
        assert cm.ALIAS_TO_CANONICAL.get("living_room_multi_person_sofa") != "sofas_backgroundwall"

    def test_真实场景客厅边几映射到茶几(self):
        assert cm.ALIAS_TO_CANONICAL.get("living_room_side_table") == "tea_table"

    def test_canonical_self_alias存在(self):
        # tatami_* 等 10 个自指 canonical 必须存在
        for self_canon in [
            "tatami_storage_cabinet", "kid_room_tatami_storage_cabinet_modify",
            "tatami_bedclothes", "tatami_bed", "kid_room_tatami_bed_modify",
            "tatami_light_tuoyuan", "tatami_curtain", "tatami_wardrobe",
            "kid_room_tatami_wardrobe_modify", "tatami_chair",
            "dressing_area_chair",
        ]:
            assert self_canon in cm.CANONICAL_TO_ALIASES
            assert cm.CANONICAL_TO_ALIASES[self_canon] == {self_canon}


class TestHelperFunctions:
    def test_aliases_of_存在(self):
        assert "Sofas_suit_without_carpet" in cm.aliases_of("sofa")
        assert "dressing_area_finished_table" in cm.aliases_of("table")

    def test_aliases_of_不存在返空(self):
        assert cm.aliases_of("not_existed_canonical") == set()

    def test_canonical_of_返真值(self):
        assert cm.canonical_of("Sofas_suit_without_carpet") == "sofa"
        assert cm.canonical_of("balcony_single_sofa") == "separate_sofa"
        assert cm.canonical_of("dressing_area_finished_table") == "table"
        assert cm.canonical_of("living_room_multi_person_sofa") == "sofa"
        assert cm.canonical_of("living_room_side_table") == "tea_table"

    def test_canonical_of_未知alias返None(self):
        assert cm.canonical_of("not_in_table_alias") is None
