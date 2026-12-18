"""Stage 4 子包: 写布局 + 重建场景.

5 步依赖图 (Stage 4 内):

    ┌────────────────────────────────┐
    │ 1. patch_structural_info       │  纯函数, 改 structural_info 字典
    │    (不调外部)                  │
    └──────────────┬─────────────────┘
                   ▼
    ┌────────────────────────────────┐
    │ 2. write_layout                │  平台写布局 API
    │    (写 layout_id)              │
    └──────────────┬─────────────────┘
                   ▼
    ┌────────────────────────────────┐
    │ 3. build_scene                 │  submit_build_scene + poll_task
    │    (异步等 build 任务)         │
    └──────────────┬─────────────────┘
                   ▼
    ┌────────────────────────────────┐
    │ 4. refresh_viewports           │  3 源 fallback:
    │    (build_data → /viewports    │    1) build_scene.task_result.data.viewports
    │     → re-render)               │    2) GET /scenes/{id}/viewports
    │                                │    3) 空数组 (前端兜底)
    └──────────────┬─────────────────┘
                   ▼
    ┌────────────────────────────────┐
    │ 5. update_floor_plan_session   │  写 DB: scene_id + scene_version
    └────────────────────────────────┘

5 步任一失败 → 早返回 {"error": "..."} (不污染后续步骤).
"""
from .apply_replacements import (  # noqa: F401
    FixedReplacement,
    apply_fixed_replacements,
    apply_replacements,
)
from .build_scene import submit_build_scene_and_poll  # noqa: F401
from .patch_structural_info import patch_structural_info  # noqa: F401
from .refresh_viewports import refresh_viewports_with_fallback  # noqa: F401
from .update_session import update_floor_plan_session_db  # noqa: F401
from .write_layout import write_layout_result  # noqa: F401
