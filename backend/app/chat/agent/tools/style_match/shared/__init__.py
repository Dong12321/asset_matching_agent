"""shared 子包: 跨阶段共享的基础设施.

包含:
  - constants:  全部常量 (阈值 / 映射表 / 标签池)
  - llm_client: LLM 调用封装 (mock 边界)
  - models:     全部 dataclass
  - text_utils: 标签序列化 (纯函数)
"""
from .constants import *  # noqa: F401, F403
from .llm_client import llm_json, safe_print  # noqa: F401
from .models import (  # noqa: F401
    AssetDecision,
    AssetTask,
    FixedReplacement,
    ResolveResult,
)
from .text_utils import tags_to_text  # noqa: F401
