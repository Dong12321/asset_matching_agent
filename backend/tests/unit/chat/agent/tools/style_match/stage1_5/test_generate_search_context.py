"""★ Stage 1.5 单测: generate_search_context.

覆盖:
  - 正常 JSON 解析
  - 字段/值校验
  - 最多 3 个 tags
  - 多轮风格继承
  - 空间/体量语义优先
  - fallback 行为
  - 并发执行
"""
from __future__ import annotations

import pytest

from app.chat.agent.tools.style_match.shared.models import AssetTask
from app.chat.agent.tools.style_match.stage1_5.generate_search_context import (
    SearchContext,
    _apply_semantic_hints,
    _find_inherited_style,
    _parse_response,
    generate_search_contexts,
)
from app.chat.agent.tools.style_match.shared.reference_schema import (
    format_reference_context,
    normalise_reference_understanding,
)


def _task(category: str = "sofa") -> AssetTask:
    return AssetTask(
        room_id="bedroom_0",
        rule_furniture_index=0,
        original_category=category,
        category=category,
        old_raw_id="/Z/003Prod/Old/x/old.vrscene",
    )


class TestParseResponse:
    def test_正常解析(self):
        content = """{
            "search_query": "奶油风沙发",
            "search_tags": {"styleList": "奶油风", "Mat_category_dominant": "Fabric"},
            "search_description": "A cream-style sofa in soft fabric."
        }"""
        ctx = _parse_response(content)
        assert ctx.search_query == "奶油风沙发"
        assert ctx.search_tags == {"styleList": "奶油风", "Mat_category_dominant": "Fabric"}
        assert ctx.search_description == "A cream-style sofa in soft fabric."

    def test_非法字段被过滤(self):
        content = """{
            "search_tags": {"styleList": "奶油风", "Unknown_Field": "x"},
            "search_description": "desc"
        }"""
        ctx = _parse_response(content)
        assert "Unknown_Field" not in ctx.search_tags

    def test_非法值被过滤(self):
        content = """{
            "search_tags": {"styleList": "不存在的风格"},
            "search_description": "desc"
        }"""
        ctx = _parse_response(content)
        assert "styleList" not in ctx.search_tags

    def test_超过3个tags被截断(self):
        content = """{
            "search_tags": {
                "styleList": "奶油风",
                "Hue_category_dominant": "White_Cream",
                "Mat_category_dominant": "Fabric",
                "Line_Style": "Curvilinear",
                "Mat_Tactility": "Soft_Plush",
                "Surface_Pattern": "Solid"
            }
        }"""
        ctx = _parse_response(content)
        assert len(ctx.search_tags) == 3

    def test_带markdown代码块(self):
        content = "```json\n{\"search_query\": \"x\", \"search_description\": \"desc\"}\n```"
        ctx = _parse_response(content)
        assert ctx.search_query == "x"


class TestD2SemanticContext:
    def test_刚才那个风格继承最近显式风格(self):
        style, source = _find_inherited_style(
            "客厅的沙发也照刚才那个风格来。",
            ["先把主卧的床弄成现代简约风。"],
        )
        assert style == "现代简约风"
        assert source == "先把主卧的床弄成现代简约风。"

    def test_生产消息包含当前句时会跳过当前句(self):
        current = "这个客厅的地毯也跟上。"
        style, _ = _find_inherited_style(
            current,
            [current, "客厅沙发也照刚才那个风格来。", "主卧床用现代简约风。"],
        )
        assert style == "现代简约风"

    def test_当前句显式风格不继承历史(self):
        style, source = _find_inherited_style(
            "不要刚才的风格，改成北欧风。",
            ["主卧床用现代简约风。"],
        )
        assert style is None
        assert source == ""

    def test_它们只调整颜色时仍继承上一轮显式风格(self):
        style, source = _find_inherited_style(
            "它们颜色别太深，柔和一点。",
            ["先把书房的书桌和书柜做成侘寂风。"],
        )
        assert style == "侘寂风"
        assert source == "先把书房的书桌和书柜做成侘寂风。"

    def test_空间和体量语义优先进入标签(self):
        ctx = SearchContext(
            search_query="奶油风床",
            search_tags={
                "styleList": "奶油风",
                "Hue_category_dominant": "White_Cream",
                "Mat_category_dominant": "Fabric",
            },
        )
        updated = _apply_semantic_hints(
            ctx,
            _task("bed"),
            "卧室不要显得那么拥挤，床别太厚重。",
            inherited_style=None,
        )
        assert updated.search_tags == {
            "Spatial_Effect": "Expanding",
            "Visual_Mass": "Airy_Slim",
            "Hue_category_dominant": "White_Cream",
        }

    def test_继承风格覆盖模型误生成风格(self):
        ctx = SearchContext(
            search_query="奶油风布艺沙发",
            search_tags={"styleList": "奶油风", "Mat_category_dominant": "Fabric"},
        )
        updated = _apply_semantic_hints(
            ctx,
            _task("sofa"),
            "客厅沙发也照刚才那个风格来。",
            inherited_style="现代简约风",
        )
        assert updated.search_tags["styleList"] == "现代简约风"
        assert "现代简约风" in updated.search_query
        assert "奶油风" not in updated.search_query

    def test_安静沉稳不会被模型带成奶油风(self):
        ctx = SearchContext(
            search_query="奶油风浅色地毯",
            search_tags={
                "styleList": "奶油风",
                "Hue_category_dominant": "White_Cream",
                "Mat_category_dominant": "Fabric",
            },
        )
        updated = _apply_semantic_hints(
            ctx,
            _task("carpet"),
            "客厅想安静、沉稳一点，沙发和地毯别太跳，但也不要弄成全黑。",
            inherited_style=None,
        )
        assert updated.search_tags == {
            "Hue_category_dominant": "Neutral",
            "Surface_Pattern": "Solid",
            "Mat_category_dominant": "Fabric",
        }

    def test_柔和浅色多轮保留历史风格(self):
        ctx = SearchContext(
            search_query="奶油风沙发",
            search_tags={"styleList": "奶油风", "Hue_category_dominant": "White_Cream"},
        )
        updated = _apply_semantic_hints(
            ctx,
            _task("sofa"),
            "它们再柔和一点，颜色别太深。",
            inherited_style="原木风",
        )
        assert updated.search_tags == {
            "styleList": "原木风",
            "Hue_category_dominant": "Beige_Taupe",
            "Corner_Type": "Rounded",
        }


class TestA3ReferenceContext:
    def _query(self, user_text: str = "客厅按参考图搭配") -> str:
        reference = normalise_reference_understanding({
            "furniture_type": "sofa",
            "room_guess": "livingroom",
            "style": "奶油风",
            "dominant_colors": ["White_Cream"],
            "dominant_materials": ["Fabric"],
            "confidence": 0.92,
        })
        return f"{user_text}\n\n{format_reference_context(reference)}"

    def test_reference_style_color_material_enter_tags_and_query(self):
        ctx = _apply_semantic_hints(
            SearchContext(search_query="柔软圆润沙发", search_tags={}),
            _task("sofa"),
            self._query(),
            inherited_style=None,
        )
        assert ctx.search_tags == {
            "styleList": "奶油风",
            "Hue_category_dominant": "White_Cream",
            "Mat_category_dominant": "Fabric",
        }
        assert all(value in ctx.search_query for value in ("奶油风", "White_Cream", "Fabric"))

    def test_user_text_color_and_material_override_reference(self):
        ctx = _apply_semantic_hints(
            SearchContext(
                search_query="北欧风蓝色木质沙发",
                search_tags={
                    "styleList": "北欧风",
                    "Hue_category_dominant": "Blue",
                    "Mat_category_dominant": "Wood",
                },
            ),
            _task("sofa"),
            self._query("客厅沙发保留图中造型，但改成北欧风、蓝色、木质"),
            inherited_style=None,
        )
        assert ctx.search_tags == {
            "styleList": "北欧风",
            "Hue_category_dominant": "Blue",
            "Mat_category_dominant": "Wood",
        }

    @pytest.mark.asyncio
    async def test_llm_failure_still_keeps_reference_filters(self):
        import importlib
        mod = importlib.import_module("app.chat.agent.tools.style_match.stage1_5.generate_search_context")
        real_generate = mod._generate_one

        async def fake_generate(task, user_query, inherited_style=None, inherited_from=""):
            raise RuntimeError("LLM failed")

        mod._generate_one = fake_generate
        try:
            out = await generate_search_contexts([_task("sofa")], self._query())
        finally:
            mod._generate_one = real_generate

        assert out[0].search_tags["styleList"] == "奶油风"
        assert out[0].search_tags["Hue_category_dominant"] == "White_Cream"
        assert out[0].search_tags["Mat_category_dominant"] == "Fabric"


class TestGenerateSearchContexts:
    @pytest.mark.asyncio
    async def test_正常填充task(self):
        import importlib
        mod = importlib.import_module("app.chat.agent.tools.style_match.stage1_5.generate_search_context")
        real_generate = mod._generate_one

        async def fake_generate(task, user_query, inherited_style=None, inherited_from=""):
            return SearchContext(
                search_query="奶油风 sofa",
                search_tags={"styleList": "奶油风"},
                search_description="A cream sofa.",
            )

        mod._generate_one = fake_generate
        try:
            tasks = [_task("sofa")]
            out = await generate_search_contexts(tasks, "把客厅沙发换成奶油风")
        finally:
            mod._generate_one = real_generate

        assert len(out) == 1
        assert out[0].search_query == "奶油风 sofa"
        assert out[0].search_tags == {"styleList": "奶油风"}
        assert out[0].search_description == "A cream sofa."

    @pytest.mark.asyncio
    async def test_失败时fallback(self):
        import importlib
        mod = importlib.import_module("app.chat.agent.tools.style_match.stage1_5.generate_search_context")
        real_generate = mod._generate_one

        async def fake_generate(task, user_query, inherited_style=None, inherited_from=""):
            raise RuntimeError("LLM failed")

        mod._generate_one = fake_generate
        try:
            tasks = [_task("bed")]
            out = await generate_search_contexts(tasks, "奶油风")
        finally:
            mod._generate_one = real_generate

        assert out[0].search_query == "奶油风 bed"
        assert out[0].search_tags == {"styleList": "奶油风"}  # 模型失败时保留用户明确给出的风格
        assert out[0].search_description == ""

    @pytest.mark.asyncio
    async def test_并发执行(self):
        import importlib
        mod = importlib.import_module("app.chat.agent.tools.style_match.stage1_5.generate_search_context")
        real_generate = mod._generate_one
        called = 0

        async def fake_generate(task, user_query, inherited_style=None, inherited_from=""):
            nonlocal called
            called += 1
            return SearchContext(search_query=f"q-{task.category}")

        mod._generate_one = fake_generate
        try:
            tasks = [_task("sofa"), _task("bed"), _task("carpet")]
            out = await generate_search_contexts(tasks, "奶油风")
        finally:
            mod._generate_one = real_generate

        assert called == 3
        assert {t.search_query for t in out} == {"q-sofa", "q-bed", "q-carpet"}
