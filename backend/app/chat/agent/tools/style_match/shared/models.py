"""style_match 数据类.

集中所有 dataclass, 跨模块共享, 避免循环 import.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class AssetTask:
    """一个待替换的资产.

    核心字段:
      - room_id + rule_furniture_index: Stage 4 定位要替换的资产
      - original_category: 该资产在 structural_info 里的原始 category
      - category: 映射后的 Qdrant 144 cat, Stage 2/3 检索与过滤用
      - old_raw_id: Stage 4 记录旧资产路径
      - search_query: Stage 2 向量检索的 query (由调用方按 asset 生成)
      - search_tags: Stage 2 payload filter 的 tags, {Qdrant 字段名: 值}
    """
    room_id: str
    rule_furniture_index: int          # 在 rule_furniture 数组里的下标
    original_category: str             # 原始 category (如 "Sofa_L3", "sofa_bed")
    category: str                      # Qdrant 144 cat 之一
    old_raw_id: str                    # 平台原始 _id
    search_query: str = ""             # Stage 2 向量检索 query
    search_tags: dict[str, str] = field(default_factory=dict)  # Stage 2 payload filter tags
    candidates: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class AssetDecision:
    """一个资产的最终决策."""
    task: AssetTask
    candidates: list[dict[str, Any]] = field(default_factory=list)
    selected_id: str | None = None
    selected_payload: dict[str, Any] | None = None
    new_path: str | None = None
    decision_reason: str = ""
    severity: str = "none"


@dataclass
class RoomDecision:
    """一个房间的最终决策集合.

    Stage 3 输出按房间聚类, 方便 Stage 4 按房间批量替换资产.
    """
    room_id: str
    decisions: list[AssetDecision] = field(default_factory=list)


# ===========================================================================
# ★ 卡点 1: joint resolve 结果
# ===========================================================================

# room_id → {qdrant_cat: [original_cat, ...]}
# 保留原始 category 到 Qdrant cat 的映射, 方便 Stage 2/3/4 做精确反映射
RoomCatMapping = dict[str, dict[str, list[str]]]


@dataclass
class ResolveResult:
    """Stage 1 joint resolve 输出.

    字段:
      matched_by_room:  ★ 主结构: room_id → {qdrant_cat: [original_cat, ...]}
                        保留从原始 category 到 Qdrant cat 的映射关系;
                        只有用户表达过修改意图的房间才出现, 没出现的房间视为"不动"
      matched_room_ids: 扁平视图, matched_by_room.keys() 排序后
      skipped_unknown_cats: [(room_id, struct_cat)] 无法 1:1 映射到 Qdrant 144 cat 的项;
                            用于诊断和错误信息, 让用户知道哪些家具当前换不了
      prior_user_turns: 输入的最近 5 条 user 提问 (debug)
      room_assets_map:  输入的每房间映射: room_id → {qdrant_cat: [original_cat, ...]} (debug)
      active_focus:     输入的上一轮映射 (room_id → {qdrant_cat: [original_cat, ...]});
                        不是本轮输出; debug/上下文
      user_input:       原始 query (debug)
      llm_raw:          LLM #0 的原始响应 (debug)
      fallback:         bool, 是否走了兜底 (LLM 失败 / 结果空)
    """
    matched_by_room: RoomCatMapping = field(default_factory=dict)
    matched_room_ids: list[str] = field(default_factory=list)
    skipped_unknown_cats: list[tuple[str, str]] = field(default_factory=list)
    prior_user_turns: list[str] = field(default_factory=list)
    room_assets_map: RoomCatMapping = field(default_factory=dict)
    active_focus: RoomCatMapping = field(default_factory=dict)
    user_input: str = ""
    llm_raw: dict | None = None
    fallback: bool = False

    def summary(self) -> dict[str, Any]:
        return {
            "matched_by_room": self.matched_by_room,
            "matched_room_ids": self.matched_room_ids,
            "skipped_unknown_cats": self.skipped_unknown_cats[:20],
            "fallback": self.fallback,
        }


# ===========================================================================
# ★ 卡点 3: 固定资产替换入口
# ===========================================================================

@dataclass
class FixedReplacement:
    """固定资产替换的最小描述 (卡点 3 对照组).

    不走 Stage 2 检索, 直接吃这个 list 跑 Stage 4 + render.
    """
    room_id: str
    rule_furniture_index: int
    new_model_id: str
    new_payload: dict[str, Any] | None = None   # 可选: 提前注入, 跳过 Qdrant get_asset
