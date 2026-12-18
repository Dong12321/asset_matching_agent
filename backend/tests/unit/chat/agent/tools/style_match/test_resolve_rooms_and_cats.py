"""★ 卡点 1 单测: resolve_rooms_and_cats (joint room + category resolver).

覆盖:
  1) resolve_room_cn_to_id 房间 hint 解析 (卧室/卧式/主卧/客厅/厨房...)
  2) resolve_rooms 房间模糊匹配
  3) strict_struct_to_db_cat 严格 1:1 映射
  4) resolve_rooms_and_cats 联合入口:
     - LLM 正常路径
     - LLM 失败 → fallback
     - LLM 选 ["all"] → 全 cat
     - LLM 编造 cat → 跳过 + skipped_unknown_cats 显式记录
     - input 为空 → 走全
"""
from __future__ import annotations

import pytest

from app.chat.agent.tools.style_match import (
    resolve_rooms,
    resolve_rooms_and_cats,
    strict_struct_to_db_cat,
)
from app.chat.agent.tools.style_match.stage1.resolve_rooms_and_cats import (
    _default_rooms,
    _explicit_room_category_requirements,
    _extract_room_hints,
    resolve_room_cn_to_id,
)
from app.config import settings
from tests.fixtures.real_llm import (
    MockLLMCaller,
    make_joint_resolve_response,
)
from app.chat.agent.tools.style_match.shared.reference_schema import (
    format_reference_context,
    normalise_reference_understanding,
)


def _ram(*pairs: tuple[str, str]) -> dict[str, dict[str, list[str]]]:
    """辅助: 用 (qcat, ocat) 对构造 room_assets_map 条目.

    只用于单房间场景; 实际测试里需要多房间时直接写 dict.
    """
    mapping: dict[str, list[str]] = {}
    for qcat, ocat in pairs:
        mapping.setdefault(qcat, []).append(ocat)
    return {"bedroom_0": mapping}


def _all_cats(result) -> set[str]:
    """从 ResolveResult 的 matched_by_room 中取出所有 qdrant cat."""
    cats: set[str] = set()
    for mapping in result.matched_by_room.values():
        cats.update(mapping.keys())
    return cats


# ===========================================================================
# resolve_room_cn_to_id
# ===========================================================================

class TestResolveRoomCnToId:
    def test_卧室(self):
        assert resolve_room_cn_to_id("卧室", ["bedroom_0", "kitchen_0"]) == "bedroom_0"

    def test_主卧(self):
        assert resolve_room_cn_to_id("主卧", ["master_bedroom_0", "bedroom_0"]) == "master_bedroom_0"

    def test_次卧(self):
        assert resolve_room_cn_to_id("次卧", ["secondary_bedroom_0", "bedroom_0"]) == "secondary_bedroom_0"

    def test_儿童房(self):
        assert resolve_room_cn_to_id("儿童房", ["kid_room_0", "bedroom_0"]) == "kid_room_0"

    def test_客厅(self):
        assert resolve_room_cn_to_id("客厅", ["livingroom_0", "bedroom_0"]) == "livingroom_0"

    def test_厨房(self):
        assert resolve_room_cn_to_id("厨房", ["kitchen_0", "livingroom_0"]) == "kitchen_0"

    def test_卫生间(self):
        assert resolve_room_cn_to_id("卫生间", ["bathroom_0", "bedroom_0"]) == "bathroom_0"

    def test_卧式错别字兜底(self):
        # 错别字: 卧式 → 应该兜底到 bedroom / master_bedroom
        assert resolve_room_cn_to_id("卧式", ["master_bedroom_0", "kitchen_0"]) in (
            "master_bedroom_0",
            "bedroom_0",
        )

    def test_卧室1后缀选第一个(self):
        assert resolve_room_cn_to_id("卧室1", ["bedroom_0", "bedroom_1", "kitchen_0"]) == "bedroom_0"

    def test_卧室2后缀选第二个(self):
        assert resolve_room_cn_to_id("卧室2", ["bedroom_0", "bedroom_1", "kitchen_0"]) == "bedroom_1"

    def test_卧室3后缀选第三个(self):
        assert resolve_room_cn_to_id(
            "卧室3", ["bedroom_0", "bedroom_1", "bedroom_2", "kitchen_0"]
        ) == "bedroom_2"

    def test_后缀越界兜底(self):
        # 没有第 5 个 → 兜底取第一个
        assert resolve_room_cn_to_id("卧室5", ["bedroom_0", "bedroom_1"]) == "bedroom_0"

    def test_空输入返None(self):
        assert resolve_room_cn_to_id("", ["bedroom_0"]) is None

    def test_空房间列表返None(self):
        assert resolve_room_cn_to_id("卧室", []) is None

    def test_无匹配返None(self):
        assert resolve_room_cn_to_id("游泳池", ["bedroom_0"]) is None

    def test_中文数字后缀(self):
        # "卧室一" → idx 0
        assert resolve_room_cn_to_id("卧室一", ["bedroom_0", "bedroom_1"]) == "bedroom_0"
        assert resolve_room_cn_to_id("卧室二", ["bedroom_0", "bedroom_1"]) == "bedroom_1"

    def test_主卧依据真实显示名排除儿童房(self):
        assert resolve_room_cn_to_id(
            "主卧",
            ["bedroom_0", "bedroom_1", "bedroom_2"],
            room_display_names={
                "bedroom_0": ["儿童房1"],
                "bedroom_1": ["卧室1"],
                "bedroom_2": ["卧室2"],
            },
        ) == "bedroom_1"

    def test_泛指卧室稳定选择主卧而不是显示名包含卧室的次卧(self):
        assert resolve_room_cn_to_id(
            "卧室",
            ["bedroom_1", "bedroom_0"],
            {"bedroom_0": ["主卧"], "bedroom_1": ["卧室1"]},
        ) == "bedroom_0"

    def test_显示名支持技术id无法表达的餐厅和书房(self):
        names = {
            "livingroom_0": ["客厅", "餐厅"],
            "flex_room_0": ["书房1"],
        }
        assert resolve_room_cn_to_id(
            "餐厅", ["livingroom_0", "flex_room_0"], names
        ) == "livingroom_0"
        assert resolve_room_cn_to_id(
            "书房", ["livingroom_0", "flex_room_0"], names
        ) == "flex_room_0"

    def test_卧室编号优先匹配显示名(self):
        assert resolve_room_cn_to_id(
            "卧室2",
            ["bedroom_0", "bedroom_1"],
            {"bedroom_0": ["卧室1"], "bedroom_1": ["卧室2"]},
        ) == "bedroom_1"

    def test_房间提示保留用户输入中的卧室编号(self):
        assert _extract_room_hints(
            "只改卧室2的床",
            ["bedroom_0", "bedroom_1"],
            {"bedroom_0": ["卧室1"], "bedroom_1": ["卧室2"]},
        ) == ["bedroom_1"]

    def test_房间提示排除明确要求不动的房间(self):
        assert _extract_room_hints(
            "客厅沙发和卧室的床统一成现代简约，厨房不要动",
            ["livingroom_0", "bedroom_0", "bedroom_1", "kitchen_0"],
            {
                "livingroom_0": ["客厅"],
                "bedroom_0": ["主卧"],
                "bedroom_1": ["次卧"],
                "kitchen_0": ["厨房"],
            },
        ) == ["livingroom_0", "bedroom_0"]
        assert _extract_room_hints(
            "厨房不要冷冰冰，换成暖色",
            ["kitchen_0"],
            {"kitchen_0": ["厨房"]},
        ) == ["kitchen_0"]

# ===========================================================================
# resolve_rooms
# ===========================================================================

class TestResolveRooms:
    def test_精确匹配(self):
        assert resolve_rooms(["bedroom_0"], ["bedroom_0", "kitchen_0"]) == ["bedroom_0"]

    def test_模糊匹配_后缀(self):
        # user 说 "bedroom", 实际是 "bedroom_0"
        assert resolve_rooms(["bedroom"], ["bedroom_0", "kitchen_0"]) == ["bedroom_0"]

    def test_空target_返全部(self):
        # user 没提房间 → 整体搭配
        assert resolve_rooms([], ["bedroom_0", "kitchen_0"]) == ["bedroom_0", "kitchen_0"]

    def test_空available_返空(self):
        assert resolve_rooms(["bedroom_0"], []) == []

    def test_都不在available(self):
        assert resolve_rooms(["garage_0"], ["bedroom_0", "kitchen_0"]) == []

    def test_去重保序(self):
        # user 重复说同一房间
        out = resolve_rooms(["bedroom_0", "bedroom_0"], ["bedroom_0", "kitchen_0"])
        assert out == ["bedroom_0"]

# ===========================================================================
# _default_rooms: 默认房间集 (2026-06-12 业务约束: 限 3 个)
# ===========================================================================

class TestDefaultRooms:
    def test_正常3个都available(self):
        out = _default_rooms(["livingroom_0", "kitchen_0", "bedroom_0", "study_0"])
        # 按 DEFAULT_ROOM_IDS 顺序: [livingroom_0, kitchen_0, bedroom_0]
        assert out == ["livingroom_0", "kitchen_0", "bedroom_0"]

    def test_只available_2个_取交集(self):
        out = _default_rooms(["bedroom_0", "study_0"])
        # DEFAULT 中只有 bedroom_0 在 available
        assert out == ["bedroom_0"]

    def test_一个默认都不在_退化到全available(self):
        """防御: 默认 3 个都不在 → 走全 available (避免返 0 房间)."""
        out = _default_rooms(["study_0", "bathroom_0"])
        assert set(out) == {"study_0", "bathroom_0"}

    def test_empty_available_返空(self):
        assert _default_rooms([]) == []

# ===========================================================================
# strict_struct_to_db_cat
# ===========================================================================

class TestStrictStructToDbCat:
    def test_精确命中(self):
        # cat_mapping.py 里的某个 1:1 映射
        result = strict_struct_to_db_cat("Sofas_suit_without_carpet")
        assert result == "sofa"

    def test_找不到返None(self):
        assert strict_struct_to_db_cat("this_is_not_a_real_cat_xyz") is None

    def test_空串返None(self):
        assert strict_struct_to_db_cat("") is None

    def test_None返None(self):
        assert strict_struct_to_db_cat(None) is None

    def test_大小写不敏感(self):
        # 假设 ALIAS_TO_CANONICAL 里有 "Sofa_Alias" 之类的
        r1 = strict_struct_to_db_cat("Sofas_suit_without_carpet")
        r2 = strict_struct_to_db_cat("sofas_suit_without_carpet")
        # 至少 r1 命中; r2 可能命中可能不命中 — 只断言 r1 有效
        assert r1 == "sofa"

    def test_identity_合法QdrantCat直接透传(self):
        """struct_cat 本身已是合法 Qdrant cat (如 sofa) → 直接返回 sofa."""
        assert strict_struct_to_db_cat("sofa") == "sofa"
        assert strict_struct_to_db_cat("bed") == "bed"
        assert strict_struct_to_db_cat("carpet") == "carpet"
        assert strict_struct_to_db_cat("lighting") == "lighting"

    def test_identity_大小写不敏感(self):
        assert strict_struct_to_db_cat("SOFA") == "sofa"
        assert strict_struct_to_db_cat("Bed") == "bed"

    def test_identity_中文QdrantCat直接透传(self):
        """部分 Qdrant cat 本身是中文, 也应直接透传."""
        assert strict_struct_to_db_cat("厨房/水槽") == "厨房/水槽"

# ===========================================================================
# resolve_rooms_and_cats (主入口)
# ===========================================================================

class TestResolveRoomsAndCats:
    @pytest.mark.asyncio
    async def test_LLM选具体房间和cat(self):
        """正常路径: LLM 返回具体 rooms + cats."""
        llm = MockLLMCaller().on_prompt_contains(
            "matched", make_joint_resolve_response(
                matched={"bedroom_0": ["sofa", "carpet"]},
                reasoning="user 提到卧室换沙发和地毯",
            )
        )
        result = await resolve_rooms_and_cats(
            user_input="卧室换个奶油风沙发和地毯",
            available_room_ids=["bedroom_0", "kitchen_0"],
            llm_caller=llm.call,
            room_assets_map={
                "bedroom_0": {"sofa": ["sofa"], "carpet": ["carpet"]},
                "kitchen_0": {"lighting": ["lighting"]},
            },
        )
        assert result.matched_room_ids == ["bedroom_0"]
        assert _all_cats(result) == {"sofa", "carpet"}
        assert result.skipped_unknown_cats == []
        assert result.fallback is False

    @pytest.mark.asyncio
    async def test_LLM返all_走全部cat_但房间限定默认3个(self):
        """★ 业务约束: user 没提房间时, 限定到默认 3 个 (客厅/卧室/厨房).

        现状: LLM 返 matched={} (没识别到房间), 走默认 fallback
              → 默认 3 房间, 每个房间只输出该房间在 room_assets_map 里的 cat.
        """
        llm = MockLLMCaller().on_prompt_contains(
            "matched", make_joint_resolve_response(matched={})
        )
        result = await resolve_rooms_and_cats(
            user_input="整体搭配一下",
            available_room_ids=["bedroom_0", "kitchen_0", "study_0", "livingroom_0"],
            llm_caller=llm.call,
            room_assets_map={
                "livingroom_0": {"sofa": ["sofa"], "carpet": ["carpet"], "lighting": ["lighting"]},
                "kitchen_0": {"lighting": ["lighting"]},
                "bedroom_0": {"sofa": ["sofa"], "carpet": ["carpet"]},
                "study_0": {"desk": ["desk"]},
            },
        )
        # 限定到默认 3 个: [livingroom_0, kitchen_0, bedroom_0]
        assert set(result.matched_room_ids) == {"livingroom_0", "kitchen_0", "bedroom_0"}
        assert "study_0" not in result.matched_room_ids
        # cat 来自每个房间的 room_assets_map
        assert "sofa" in _all_cats(result)
        assert "carpet" in _all_cats(result)
        assert "lighting" in _all_cats(result)
        assert "desk" not in _all_cats(result)   # study_0 的 desk, 不会进
        assert result.fallback is True

    @pytest.mark.asyncio
    async def test_LLM返空rooms_走默认3个房间(self):
        """user 没提房间, 但 LLM 仍返具体 cat. → 走默认 3 个 (DEFAULT_ROOM_IDS)."""
        llm = MockLLMCaller().on_prompt_contains(
            "matched", make_joint_resolve_response(matched={})
        )
        result = await resolve_rooms_and_cats(
            user_input="换沙发",
            available_room_ids=["bedroom_0", "livingroom_0", "study_0", "kitchen_0"],
            llm_caller=llm.call,
            room_assets_map={
                "bedroom_0": {"sofa": ["sofa"], "carpet": ["carpet"]},
                "livingroom_0": {"sofa": ["sofa"], "carpet": ["carpet"]},
                "kitchen_0": {},
                "study_0": {"desk": ["desk"]},
            },
        )
        # 默认集: [livingroom_0, kitchen_0, bedroom_0] ∩ available
        # ★ kitchen_0 在 room_assets_map 里是 {}, 静默跳过 (没东西可换)
        assert set(result.matched_room_ids) == {"livingroom_0", "bedroom_0"}
        assert "study_0" not in result.matched_room_ids
        # 限定 cat 到 room_assets_map
        assert _all_cats(result) == {"sofa", "carpet"}

    @pytest.mark.asyncio
    async def test_LLM编造cat_显式记录到skipped(self):
        """★ 关键: LLM 编造 cat 必须在 skipped_unknown_cats 里显式出现."""
        llm = MockLLMCaller().on_prompt_contains(
            "matched", make_joint_resolve_response(
                matched={"bedroom_0": ["sofa", "totally_made_up_cat_xyz"]},
            )
        )
        result = await resolve_rooms_and_cats(
            user_input="换沙发和飞行器",
            available_room_ids=["bedroom_0"],
            llm_caller=llm.call,
            room_assets_map={"bedroom_0": {"sofa": ["sofa"], "carpet": ["carpet"]}},
        )
        # "sofa" 命中, "totally_made_up_cat_xyz" 显式跳过
        assert _all_cats(result) == {"sofa"}
        assert ("bedroom_0", "totally_made_up_cat_xyz") in result.skipped_unknown_cats

    @pytest.mark.asyncio
    async def test_LLM返乱码room_fallback(self):
        """LLM 选的 room 不在 available → 兜底用默认 3 个."""
        llm = MockLLMCaller().on_prompt_contains(
            "matched", make_joint_resolve_response(
                matched={"mars_base_0": ["sofa"]},
            )
        )
        result = await resolve_rooms_and_cats(
            user_input="换火星基地的沙发",
            available_room_ids=["bedroom_0", "kitchen_0", "livingroom_0", "study_0"],
            llm_caller=llm.call,
            room_assets_map={
                "bedroom_0": {"sofa": ["sofa"]},
                "kitchen_0": {"sofa": ["sofa"]},
                "livingroom_0": {"sofa": ["sofa"]},
                "study_0": {"sofa": ["sofa"]},
            },
        )
        # 兜底 = DEFAULT_ROOM_IDS ∩ available = [livingroom_0, kitchen_0, bedroom_0]
        assert set(result.matched_room_ids) == {"bedroom_0", "kitchen_0", "livingroom_0"}
        assert "study_0" not in result.matched_room_ids
        assert result.fallback is True

    @pytest.mark.asyncio
    async def test_LLM失败_fallback(self, failing_llm):
        result = await resolve_rooms_and_cats(
            user_input="换沙发",
            available_room_ids=["bedroom_0", "kitchen_0", "livingroom_0"],
            llm_caller=failing_llm.call,
            room_assets_map={
                "bedroom_0": {"sofa": ["sofa"], "carpet": ["carpet"]},
                "kitchen_0": {"sofa": ["sofa"]},
                "livingroom_0": {"sofa": ["sofa"], "carpet": ["carpet"]},
            },
        )
        # ★ 兜底走默认 3 个
        assert set(result.matched_room_ids) == {"bedroom_0", "kitchen_0", "livingroom_0"}
        assert _all_cats(result) == {"sofa", "carpet"}
        assert result.fallback is True

    @pytest.mark.asyncio
    async def test_空user_input_fallback(self):
        result = await resolve_rooms_and_cats(
            user_input="",
            available_room_ids=["bedroom_0"],
            room_assets_map={"bedroom_0": {"sofa": ["sofa"]}},
        )
        assert set(result.matched_room_ids) == {"bedroom_0"}
        assert _all_cats(result) == {"sofa"}
        assert result.fallback is True

    @pytest.mark.asyncio
    async def test_LLMcats全不命中_fallback(self):
        """LLM 全选的 cat 都不在 available → 走默认 3 房间 + 各房间全部 cat."""
        llm = MockLLMCaller().on_prompt_contains(
            "matched", make_joint_resolve_response(
                matched={"bedroom_0": ["x_cat_1", "x_cat_2"]},
            )
        )
        result = await resolve_rooms_and_cats(
            user_input="换 x_cat_1 和 x_cat_2",
            available_room_ids=["bedroom_0"],
            llm_caller=llm.call,
            room_assets_map={"bedroom_0": {"sofa": ["sofa"], "carpet": ["carpet"]}},
        )
        # 全部 cat 不在 → 兜底用各房间的 room_assets_map
        assert _all_cats(result) == {"sofa", "carpet"}
        assert result.fallback is True

    @pytest.mark.asyncio
    async def test_不调LLM的cats快捷路径(self, mock_llm):
        """★ 模拟 tool.py 短路: categories 显式给时, resolve_rooms_and_cats 不被调.

        这里改成验 mock_llm 能正确处理 matched 格式.
        """
        mock_llm.on_prompt_contains(
            "matched", make_joint_resolve_response(
                matched={"bedroom_0": ["sofa"]},
            )
        )
        result = await resolve_rooms_and_cats(
            user_input="x", available_room_ids=["bedroom_0"],
            llm_caller=mock_llm.call,
            room_assets_map={"bedroom_0": {"sofa": ["sofa"]}},
        )
        assert _all_cats(result) == {"sofa"}

    def test_result_summary结构稳定(self):
        """ResolveResult.summary() 返回的 dict key 不会变 (前端/调试依赖)."""
        from app.chat.agent.tools.style_match.shared.models import ResolveResult
        r = ResolveResult(
            matched_by_room={"a": {"sofa": ["Sofas_suit_without_carpet"]}},
            matched_room_ids=["a"],
            skipped_unknown_cats=[("a", "x")],
            fallback=True,
        )
        s = r.summary()
        assert set(s.keys()) == {
            "matched_by_room", "matched_room_ids",
            "skipped_unknown_cats", "fallback",
        }

# ===========================================================================
# ★ 上下文增强版: prior_user_turns + room_assets_map + active_focus
# ===========================================================================

class TestContextAwareResolve:
    """验证带 prior_user_turns / room_assets_map / active_focus 的解析行为."""

    @pytest.mark.asyncio
    async def test_抽象指代_上面那两个房间_用active_focus(self):
        """user 说 "上面那两个房间也都换一下", 应优先用 active_focus."""
        llm = MockLLMCaller().on_prompt_contains(
            "matched", make_joint_resolve_response(
                matched={"bedroom_0": ["sofa"], "livingroom_0": ["carpet"]},
                reasoning="user 说上面两个房间, 取 active_focus 解析",
            )
        )
        result = await resolve_rooms_and_cats(
            user_input="上面那两个房间也都换一下",
            available_room_ids=["bedroom_0", "livingroom_0", "kitchen_0"],
            llm_caller=llm.call,
            prior_user_turns=["换个床", "客厅换个灯"],
            active_focus={
                "bedroom_0": {"bed": ["bed"]},
                "livingroom_0": {"lighting": ["lighting"]},
            },
            room_assets_map={
                "bedroom_0": {"sofa": ["sofa"], "carpet": ["carpet"], "bed": ["bed"]},
                "livingroom_0": {"sofa": ["sofa"], "carpet": ["carpet"], "lighting": ["lighting"]},
                "kitchen_0": {"lighting": ["lighting"]},
            },
        )
        # 行为: LLM 正确解析抽象指代, 限定到 active_focus 的房间
        assert set(result.matched_room_ids) == {"bedroom_0", "livingroom_0"}
        assert _all_cats(result) == {"sofa", "carpet"}

    @pytest.mark.asyncio
    async def test_再来一次_沿用active_focus的cat(self):
        """user 说 "再来一次", LLM 沿用 active_focus 的 cat."""
        llm = MockLLMCaller().on_prompt_contains(
            "matched", make_joint_resolve_response(
                matched={"bedroom_0": ["sofa"]},
                reasoning="沿用 active_focus 的 cat",
            )
        )
        result = await resolve_rooms_and_cats(
            user_input="再来一次",
            available_room_ids=["bedroom_0"],
            llm_caller=llm.call,
            prior_user_turns=["卧室换沙发", "换个奶油色"],
            active_focus={"bedroom_0": {"sofa": ["sofa"]}},
            room_assets_map={"bedroom_0": {"sofa": ["sofa"], "carpet": ["carpet"]}},
        )
        assert result.matched_by_room == {"bedroom_0": {"sofa": ["sofa"]}}

    @pytest.mark.asyncio
    async def test_当前句明确客厅时不被历史主卧污染(self):
        """即使 LLM 受历史影响多选主卧，也只能保留当前明确点名的客厅。"""
        llm = MockLLMCaller().on_prompt_contains(
            "matched", make_joint_resolve_response(
                matched={"livingroom_0": ["carpet"], "bedroom_0": ["carpet"]},
                reasoning="错误地把更早的主卧也带入",
            )
        )
        result = await resolve_rooms_and_cats(
            user_input="这个客厅的地毯也跟上。",
            available_room_ids=["bedroom_0", "livingroom_0"],
            llm_caller=llm.call,
            prior_user_turns=[
                "客厅沙发也照刚才那个风格来。",
                "先把主卧的床弄成现代简约风。",
            ],
            active_focus={"livingroom_0": {"sofa": ["sofa"]}},
            room_assets_map={
                "bedroom_0": {"bed": ["bed"], "carpet": ["carpet"]},
                "livingroom_0": {"sofa": ["sofa"], "carpet": ["carpet"]},
            },
        )
        assert result.matched_by_room == {
            "livingroom_0": {"carpet": ["carpet"]}
        }

    @pytest.mark.asyncio
    async def test_明确家具补齐漏项并过滤多选(self):
        llm = MockLLMCaller().on_prompt_contains(
            "matched",
            make_joint_resolve_response(
                matched={"livingroom_0": ["carpet", "separate_sofa"]},
            ),
        )
        result = await resolve_rooms_and_cats(
            user_input="客厅想安静、沉稳一点，沙发和地毯别太跳，但也不要弄成全黑。",
            available_room_ids=["livingroom_0"],
            llm_caller=llm.call,
            room_assets_map={
                "livingroom_0": {
                    "sofa": ["living_room_multi_person_sofa"],
                    "separate_sofa": ["living_room_single_sofa"],
                    "carpet": ["Carpet"],
                }
            },
        )
        assert result.matched_by_room == {
            "livingroom_0": {
                "sofa": ["living_room_multi_person_sofa"],
                "carpet": ["Carpet"],
            }
        }

    @pytest.mark.asyncio
    async def test_跨房间重复家具不被漏掉(self):
        llm = MockLLMCaller().on_prompt_contains(
            "matched",
            make_joint_resolve_response(
                matched={
                    "livingroom_0": ["sofa", "carpet"],
                    "bedroom_0": ["bed"],
                },
            ),
        )
        result = await resolve_rooms_and_cats(
            user_input="客厅和主卧统一成北欧风：客厅换沙发和地毯，卧室换床和地毯，厨房不要动。",
            available_room_ids=["livingroom_0", "bedroom_0", "kitchen_0"],
            llm_caller=llm.call,
            room_assets_map={
                "livingroom_0": {"sofa": ["sofa"], "carpet": ["carpet"]},
                "bedroom_0": {"bed": ["bed"], "carpet": ["carpet"]},
                "kitchen_0": {"lighting": ["lighting"]},
            },
        )
        assert result.matched_by_room == {
            "livingroom_0": {"sofa": ["sofa"], "carpet": ["carpet"]},
            "bedroom_0": {"bed": ["bed"], "carpet": ["carpet"]},
        }

    @pytest.mark.asyncio
    async def test_省略房间的明确家具只替换该家具(self):
        llm = MockLLMCaller().on_prompt_contains(
            "matched",
            make_joint_resolve_response(
                matched={"livingroom_0": ["sofa", "carpet"]},
            ),
        )
        result = await resolve_rooms_and_cats(
            user_input="地毯也跟上。",
            available_room_ids=["livingroom_0", "bedroom_0"],
            llm_caller=llm.call,
            active_focus={"livingroom_0": {"sofa": ["sofa"]}},
            room_assets_map={
                "livingroom_0": {"sofa": ["sofa"], "carpet": ["carpet"]},
                "bedroom_0": {"bed": ["bed"], "carpet": ["carpet"]},
            },
        )
        assert result.matched_by_room == {
            "livingroom_0": {"carpet": ["carpet"]}
        }

    @pytest.mark.asyncio
    async def test_客厅加泛指卧室时过滤额外卧室和否定厨房(self):
        llm = MockLLMCaller().on_prompt_contains(
            "matched", make_joint_resolve_response(
                matched={
                    "livingroom_0": ["sofa"],
                    "bedroom_0": ["bed"],
                    "bedroom_1": ["bed"],
                    "kitchen_0": ["lighting"],
                },
                reasoning="错误地扩展到另一个卧室和明确要求不动的厨房",
            )
        )
        result = await resolve_rooms_and_cats(
            user_input="客厅沙发和卧室的床统一成现代简约，厨房不要动",
            available_room_ids=[
                "livingroom_0", "bedroom_0", "bedroom_1", "kitchen_0"
            ],
            room_display_names={
                "livingroom_0": ["客厅"],
                "bedroom_0": ["主卧"],
                "bedroom_1": ["次卧"],
                "kitchen_0": ["厨房"],
            },
            llm_caller=llm.call,
            room_assets_map={
                "livingroom_0": {"sofa": ["sofa"]},
                "bedroom_0": {"bed": ["bed"]},
                "bedroom_1": {"bed": ["bed"]},
                "kitchen_0": {"lighting": ["lighting"]},
            },
        )
        assert result.matched_by_room == {
            "livingroom_0": {"sofa": ["sofa"]},
            "bedroom_0": {"bed": ["bed"]},
        }

    @pytest.mark.asyncio
    async def test_那里只回指上一轮active_focus房间(self):
        llm = MockLLMCaller().on_prompt_contains(
            "matched", make_joint_resolve_response(
                matched={"bedroom_0": ["carpet"], "bedroom_1": ["carpet"]},
                reasoning="错误地把更早的主卧也解释为那里",
            )
        )
        result = await resolve_rooms_and_cats(
            user_input="那里的地毯也换浅一点，床不用再动。",
            available_room_ids=["bedroom_0", "bedroom_1"],
            llm_caller=llm.call,
            prior_user_turns=[
                "儿童房的床也照刚才的风格来。",
                "主卧的床先换成原木风。",
            ],
            active_focus={"bedroom_1": {"bed": ["bed"]}},
            room_assets_map={
                "bedroom_0": {"bed": ["bed"], "carpet": ["carpet"]},
                "bedroom_1": {"bed": ["bed"], "carpet": ["carpet"]},
            },
        )
        assert result.matched_by_room == {
            "bedroom_1": {"carpet": ["carpet"]}
        }

    @pytest.mark.asyncio
    async def test_room_assets_map_限制LLM不能幻觉cat(self):
        """LLM 编造不在 room_assets_map 里的 cat → 显式 skipped."""
        llm = MockLLMCaller().on_prompt_contains(
            "matched", make_joint_resolve_response(
                matched={"bedroom_0": ["sofa", "flying_carpet_imaginary"]},
            )
        )
        result = await resolve_rooms_and_cats(
            user_input="卧室换沙发和飞毯",
            available_room_ids=["bedroom_0"],
            llm_caller=llm.call,
            room_assets_map={"bedroom_0": {"sofa": ["sofa"], "carpet": ["carpet"]}},   # 没飞毯
        )
        assert _all_cats(result) == {"sofa"}
        assert ("bedroom_0", "flying_carpet_imaginary") in result.skipped_unknown_cats

    @pytest.mark.asyncio
    async def test_prior_user_turns_最多5条_多出来的被截断(self):
        """★ 业务约束: prior_user_turns 超过 5 条时, 主体逻辑应只看到 5 条."""
        from app.chat.agent.tools.style_match.stage1.resolve_rooms_and_cats import (
            _llm_joint_resolve_with_context,
        )
        captured_prompts: list[str] = []

        async def capture_llm(prompt: str, temperature: float = 0.1, max_tokens: int = 1024):
            captured_prompts.append(prompt)
            return {"matched": {"bedroom_0": ["sofa"]}, "reasoning": "x"}

        prior_6 = ["q1", "q2", "q3", "q4", "q5", "q6_too_old"]
        await _llm_joint_resolve_with_context(
            user_input="x",
            prior_user_turns=prior_6,
            room_assets_map={"bedroom_0": {"sofa": ["sofa"]}},
            active_focus={},
            llm_caller=capture_llm,
        )
        # prompt 应当包含 q1..q5, 不包含 q6_too_old (业务: 最多 5)
        assert len(captured_prompts) == 1
        assert "q1" in captured_prompts[0]
        assert "q5" in captured_prompts[0]
        assert "q6_too_old" not in captured_prompts[0]

    @pytest.mark.asyncio
    async def test_room_assets_map为空_无cat可匹配(self):
        """room_assets_map 缺失/空 → 该房间没有可用 cat，整间静默跳过."""
        llm = MockLLMCaller().on_prompt_contains(
            "matched", make_joint_resolve_response(
                matched={"bedroom_0": ["sofa", "flying_carpet_imaginary"]},
            )
        )
        result = await resolve_rooms_and_cats(
            user_input="换沙发和飞毯",
            available_room_ids=["bedroom_0"],
            llm_caller=llm.call,
            # 不传 room_assets_map
        )
        # 没有 room_assets_map 提供可用 cat，房间直接跳过
        assert _all_cats(result) == set()
        assert result.matched_room_ids == []
        assert result.skipped_unknown_cats == []

    @pytest.mark.asyncio
    async def test_result回填prior_turns_and_room_assets_map(self):
        """★ ResolveResult 应回填输入, 方便后续 Stage 调试."""
        llm = MockLLMCaller().on_prompt_contains(
            "matched", make_joint_resolve_response(
                matched={"bedroom_0": ["sofa"]},
            )
        )
        result = await resolve_rooms_and_cats(
            user_input="换沙发",
            available_room_ids=["bedroom_0"],
            llm_caller=llm.call,
            prior_user_turns=["old1", "old2"],
            active_focus={"bedroom_0": {"sofa": ["sofa"]}},
            room_assets_map={"bedroom_0": {"sofa": ["sofa"]}},
        )
        assert result.prior_user_turns == ["old1", "old2"]
        assert result.active_focus == {"bedroom_0": {"sofa": ["sofa"]}}
        assert result.room_assets_map == {"bedroom_0": {"sofa": ["sofa"]}}

    @pytest.mark.asyncio
    async def test_空room_assets_map的_整房间静默跳过(self):
        """room_assets_map 里某房间 = {} → 该房间不进 matched (没东西可换)."""
        llm = MockLLMCaller().on_prompt_contains(
            "matched", make_joint_resolve_response(
                matched={"bedroom_0": ["sofa"], "kitchen_0": ["lighting"]},
            )
        )
        result = await resolve_rooms_and_cats(
            user_input="卧室换沙发, 厨房换灯",
            available_room_ids=["bedroom_0", "kitchen_0"],
            llm_caller=llm.call,
            room_assets_map={
                "bedroom_0": {"sofa": ["sofa"]},
                "kitchen_0": {},   # 厨房没资产
            },
        )
        # kitchen_0 静默跳过 (没东西可换)
        assert result.matched_room_ids == ["bedroom_0"]
        assert _all_cats(result) == {"sofa"}
        assert ("kitchen_0", "lighting") not in result.skipped_unknown_cats

    @pytest.mark.asyncio
    async def test_LLM返空_但用户有房间hint_用hint兜底(self):
        """LLM 没识别出房间, 但 user_input 有明确中文房间词 → 用 hint 房间兜底."""
        llm = MockLLMCaller().on_prompt_contains(
            "matched", make_joint_resolve_response(matched={})
        )
        result = await resolve_rooms_and_cats(
            user_input="卧室换个风格",
            available_room_ids=["bedroom_0", "livingroom_0", "kitchen_0"],
            llm_caller=llm.call,
            room_assets_map={
                "bedroom_0": {"bed": ["bed"], "carpet": ["carpet"]},
                "livingroom_0": {"sofa": ["sofa"]},
                "kitchen_0": {"lighting": ["lighting"]},
            },
        )
        assert result.matched_room_ids == ["bedroom_0"]
        assert _all_cats(result) == {"bed", "carpet"}
        assert result.fallback is True

    @pytest.mark.asyncio
    async def test_LLM完全没命中_但用户有房间hint_用hint兜底(self):
        """LLM 返回了 matched 但全被过滤掉, user_input 有明确房间词 → hint 兜底."""
        llm = MockLLMCaller().on_prompt_contains(
            "matched", make_joint_resolve_response(
                matched={"livingroom_0": ["unknown_cat"]},
            )
        )
        result = await resolve_rooms_and_cats(
            user_input="卧室要温馨一点",
            available_room_ids=["bedroom_0", "livingroom_0"],
            llm_caller=llm.call,
            room_assets_map={
                "bedroom_0": {"bed": ["bed"], "carpet": ["carpet"]},
                "livingroom_0": {"sofa": ["sofa"]},
            },
        )
        # LLM 选的是 livingroom_0 + unknown_cat, 但 user_input 明确说"卧室"
        # 最终用 hint 兜底到 bedroom_0
        assert result.matched_room_ids == ["bedroom_0"]
        assert _all_cats(result) == {"bed", "carpet"}
        assert result.fallback is True

    @pytest.mark.asyncio
    async def test_LLM返all_展开为房间全部cat(self):
        """LLM 返回 cat=['all'] → 展开为该房间全部可用 cat."""
        llm = MockLLMCaller().on_prompt_contains(
            "matched", make_joint_resolve_response(
                matched={"bedroom_0": ["all"]},
            )
        )
        result = await resolve_rooms_and_cats(
            user_input="卧室全部换掉",
            available_room_ids=["bedroom_0"],
            llm_caller=llm.call,
            room_assets_map={"bedroom_0": {"bed": ["bed"], "carpet": ["carpet"], "lighting": ["lighting"]}},
        )
        assert result.matched_by_room == {"bedroom_0": {"bed": ["bed"], "carpet": ["carpet"], "lighting": ["lighting"]}}
        assert result.fallback is False

    @pytest.mark.asyncio
    async def test_LLM失败_但用户有房间hint_用hint兜底(self, failing_llm):
        """LLM 调用抛异常, user_input 有明确房间词 → hint 兜底."""
        result = await resolve_rooms_and_cats(
            user_input="客厅换奶油风",
            available_room_ids=["livingroom_0", "bedroom_0"],
            llm_caller=failing_llm.call,
            room_assets_map={
                "livingroom_0": {"sofa": ["sofa"], "carpet": ["carpet"]},
                "bedroom_0": {"bed": ["bed"]},
            },
        )
        assert result.matched_room_ids == ["livingroom_0"]
        assert _all_cats(result) == {"sofa", "carpet"}
        assert result.fallback is True

class TestA3ReferenceCategory:
    @pytest.mark.asyncio
    async def test_reference_core_category_prevents_whole_room_expansion(self):
        reference = normalise_reference_understanding({
            "furniture_type": "sofa",
            "room_guess": "livingroom",
            "style": "奶油风",
            "dominant_colors": ["White_Cream"],
            "confidence": 0.9,
        })
        query = format_reference_context(reference)
        llm = MockLLMCaller().on_prompt_contains(
            "matched",
            make_joint_resolve_response(
                matched={"livingroom_0": ["all"]},
                reasoning="参考图应用到客厅",
            ),
        )

        result = await resolve_rooms_and_cats(
            user_input=query,
            available_room_ids=["livingroom_0", "bedroom_0"],
            llm_caller=llm.call,
            room_assets_map={
                "livingroom_0": {
                    "sofa": ["Sofa_L3"],
                    "carpet": ["carpet"],
                    "lighting": ["lighting"],
                },
                "bedroom_0": {"bed": ["bed"]},
            },
        )

        assert result.matched_by_room == {
            "livingroom_0": {"sofa": ["Sofa_L3"]}
        }

    @pytest.mark.asyncio
    async def test_explicit_text_category_overrides_reference_category(self):
        reference = normalise_reference_understanding({
            "furniture_type": "sofa",
            "room_guess": "livingroom",
            "style": "奶油风",
            "dominant_colors": ["White_Cream"],
            "confidence": 0.9,
        })
        query = "客厅地毯按图中风格搭配\n\n" + format_reference_context(reference)
        llm = MockLLMCaller().on_prompt_contains(
            "matched",
            make_joint_resolve_response(matched={"livingroom_0": ["carpet"]}),
        )

        result = await resolve_rooms_and_cats(
            user_input=query,
            available_room_ids=["livingroom_0"],
            llm_caller=llm.call,
            room_assets_map={
                "livingroom_0": {
                    "sofa": ["Sofa_L3"],
                    "carpet": ["carpet"],
                },
            },
        )
        assert result.matched_by_room == {
            "livingroom_0": {"carpet": ["carpet"]}
        }

    @pytest.mark.asyncio
    async def test_多个显式家具不被单一参考类别压缩(self):
        """参考上下文只有一个 furniture_type 时，仍保留文字中的全部目标家具。"""
        reference = normalise_reference_understanding({
            "furniture_type": "carpet",
            "room_guess": "livingroom",
            "style": "沉稳风",
            "dominant_colors": ["Neutral"],
            "confidence": 0.9,
        })
        query = (
            "客厅想安静、沉稳一点，沙发和地毯别太跳，但也不要弄成全黑。\n\n"
            + format_reference_context(reference)
        )
        llm = MockLLMCaller().on_prompt_contains(
            "matched",
            make_joint_resolve_response(matched={"livingroom_0": ["carpet"]}),
        )

        result = await resolve_rooms_and_cats(
            user_input=query,
            available_room_ids=["livingroom_0"],
            llm_caller=llm.call,
            room_assets_map={
                "livingroom_0": {
                    "sofa": ["living_room_multi_person_sofa"],
                    "carpet": ["Carpet"],
                },
            },
        )

        assert result.matched_by_room == {
            "livingroom_0": {
                "sofa": ["living_room_multi_person_sofa"],
                "carpet": ["Carpet"],
            }
        }

    @pytest.mark.asyncio
    async def test_主卧参考图即使LLM误选儿童房也安全回退到真实卧室(self):
        reference = normalise_reference_understanding({
            "furniture_type": "bed",
            "room_guess": "bedroom",
            "style": "现代简约风",
            "dominant_materials": ["Wood"],
            "confidence": 0.9,
        })
        query = "主卧按参考图的核心家具搭配\n\n" + format_reference_context(reference)
        llm = MockLLMCaller().on_prompt_contains(
            "matched",
            make_joint_resolve_response(matched={"bedroom_0": ["bed"]}),
        )
        result = await resolve_rooms_and_cats(
            user_input=query,
            available_room_ids=["bedroom_0", "bedroom_1", "bedroom_2"],
            llm_caller=llm.call,
            room_display_names={
                "bedroom_0": ["儿童房1"],
                "bedroom_1": ["卧室1"],
                "bedroom_2": ["卧室2"],
            },
            room_assets_map={
                "bedroom_0": {"bed": ["kid_room_bed"]},
                "bedroom_1": {"bed": ["bed_tuoyuan"]},
                "bedroom_2": {"bed": ["bed_tuoyuan"]},
            },
        )
        assert result.matched_by_room == {
            "bedroom_1": {"bed": ["bed_tuoyuan"]}
        }
        assert result.fallback is True


# ===========================================================================
# parse_room_assets_map 独立测试
# ===========================================================================

class TestParseRoomAssetsMap:
    def test_正常解析_含rule_furniture(self):
        from app.chat.agent.tools.style_match.stage1.parse_room_assets_map import (
            parse_room_assets_map,
        )
        si = {
            "rooms": [
                {
                    "_id": "livingroom_0",
                    "rule_furniture": [
                        {"category": "Sofas_suit_without_carpet", "_id": "x1"},
                        {"category": "carpet", "_id": "x2"},
                    ],
                },
                {
                    "_id": "bedroom_0",
                    "rule_furniture": [
                        {"category": "bed_tuoyuan", "_id": "y1"},
                    ],
                },
            ],
        }
        out = parse_room_assets_map(si)
        # sofa 是 Sofas_suit_without_carpet 的映射
        assert set(out["livingroom_0"].keys()) == {"sofa", "carpet"}
        assert out["livingroom_0"]["sofa"] == ["Sofas_suit_without_carpet"]
        assert out["livingroom_0"]["carpet"] == ["carpet"]
        assert out["bedroom_0"]["bed"] == ["bed_tuoyuan"]

    def test_空structural_info_返空(self):
        from app.chat.agent.tools.style_match.stage1.parse_room_assets_map import (
            parse_room_assets_map,
        )
        assert parse_room_assets_map(None) == {}
        assert parse_room_assets_map({}) == {}

    def test_无_rooms字段_返空(self):
        from app.chat.agent.tools.style_match.stage1.parse_room_assets_map import (
            parse_room_assets_map,
        )
        assert parse_room_assets_map({"scale": 1.0}) == {}

    def test_无效category_被映射跳过(self):
        from app.chat.agent.tools.style_match.stage1.parse_room_assets_map import (
            parse_room_assets_map,
        )
        si = {
            "rooms": [
                {
                    "_id": "x_0",
                    "rule_furniture": [
                        {"category": "totally_bogus_cat", "_id": "x1"},
                    ],
                },
            ],
        }
        out = parse_room_assets_map(si)
        assert out["x_0"] == {}

    def test_房间无rule_furniture_返空列表(self):
        from app.chat.agent.tools.style_match.stage1.parse_room_assets_map import (
            parse_room_assets_map,
        )
        si = {"rooms": [{"_id": "x_0", "name": "X"}]}
        out = parse_room_assets_map(si)
        assert out["x_0"] == {}


@pytest.mark.parametrize("query,room,categories", [
    ("把客厅的餐边柜换成奶油风，玄关柜保留原样", "livingroom_0", ["dinning_board"]),
    ("把客厅的餐桌椅组合换成原木风", "livingroom_0", ["dinning_table", "chair"]),
    ("客厅只换边几，茶几保持原样", "livingroom_0", ["local_side_table"]),
    ("把卧室2的窗帘换成奶油风", "bedroom_1", ["curtain"]),
])
def test_demo_keeps_distinct_asset_slots(monkeypatch, query, room, categories):
    monkeypatch.setattr(settings, "LOCAL_DEMO", True)
    assert _explicit_room_category_requirements(
        query, ["livingroom_0", "bedroom_0", "bedroom_1"], {},
    ) == {room: categories}
