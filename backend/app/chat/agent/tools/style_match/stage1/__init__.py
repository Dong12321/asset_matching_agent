"""Stage 1 子包: 房间 + 类别联合解析.

包含:
  - resolve_rooms_and_cats.py  LLM 抽 target_rooms + target_categories

★ parse_conditions.py (Stage 1b) 已删, tag filter 改由 Stage 2 后续重做
"""
from .resolve_rooms_and_cats import (  # noqa: F401
    ResolveResult,
    resolve_rooms,
    resolve_rooms_and_cats,
    strict_struct_to_db_cat,
)
