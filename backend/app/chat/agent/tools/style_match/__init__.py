"""style_match 工具包 (v2 拆分版, 2026-06 子目录化).

子目录布局:
  stage1/   房间+类别 joint resolve + 软条件抽取
  stage2/   资产并行检索 (tag_filter + vector_rank + 多路召回)
  stage3/   候选选优
  stage4/   写布局 + 重建场景 (5 步拆分)
  shared/   跨阶段共享 (constants / llm_client / models / text_utils)
  tool.py   4 阶段编排 (StyleMatchToolV2)

公开 API 仍然从 app.chat.agent.tools.style_match 导出 StyleMatchTool /
StyleMatchToolV2 / execute_fixed_replace / resolve_rooms / llm_json 等.

向后兼容: 旧代码 `from app.chat.agent.tools.style_match import StyleMatchTool`
仍能工作 (走 re-export).
"""
from .shared.llm_client import llm_json
from .stage1.resolve_rooms_and_cats import (
    ResolveResult,
    resolve_rooms,
    resolve_rooms_and_cats,
    strict_struct_to_db_cat,
)
from .stage4.apply_replacements import (
    FixedReplacement,
    apply_fixed_replacements,
    apply_replacements,
)
from .tool import StyleMatchTool, StyleMatchToolV2

# 旧版脚本 (verify_cat_mapping.py) 用的 _strict_struct_to_db_cat 别名
_strict_struct_to_db_cat = strict_struct_to_db_cat

# apply_replacements 的卡点 3 入口也开放
execute_fixed_replace = StyleMatchToolV2.execute_fixed_replace

__all__ = [
    "StyleMatchTool",
    "StyleMatchToolV2",
    "ResolveResult",
    "resolve_rooms",
    "resolve_rooms_and_cats",
    "strict_struct_to_db_cat",
    "_strict_struct_to_db_cat",
    "FixedReplacement",
    "apply_fixed_replacements",
    "apply_replacements",
    "execute_fixed_replace",
    "llm_json",
]
