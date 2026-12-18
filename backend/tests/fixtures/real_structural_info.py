"""real_structural_info fixture: structural_info / room / rule_furniture / session 工厂.

★ 跟项目代码里使用的 structural_info 字段 1:1 对齐, 不掺幻觉.
"""
from __future__ import annotations

from typing import Any


def make_rule_furniture(
    category: str = "sofa",
    raw_id: str = "/Z/003Prod_Model_test_vrscene/Old/old_sofa_11111111111111111/old_sofa_11111111111111111.vrscene",
    model_name: str = "old_sofa_0001",
) -> dict[str, Any]:
    """★ 一条 rule_furniture: 平台原始 _id + cat + modelName."""
    return {
        "category": category,
        "_id": raw_id,
        "modelName": model_name,
    }


def make_room(
    room_id: str = "livingroom_0",
    rule_furniture: list[dict[str, Any]] | None = None,
    name: str = "客厅",
) -> dict[str, Any]:
    """★ 一个 room: _id + name + rule_furniture 列表."""
    if rule_furniture is None:
        rule_furniture = [
            make_rule_furniture(category="sofa", raw_id=_raw_id("old_sofa", "11111111111111111")),
            make_rule_furniture(category="carpet", raw_id=_raw_id("old_carpet", "22222222222222222")),
        ]
    return {
        "_id": room_id,
        "name": name,
        "rule_furniture": rule_furniture,
    }


def _raw_id(name: str, model_id: str) -> str:
    """构造一个合法的 _id (走 _extract_asset_id 能解出数字 ID)."""
    return f"/Z/003Prod_Model_test_vrscene/Old/{name}_{model_id}/{name}_{model_id}.vrscene"


def make_structural_info(
    rooms: list[dict[str, Any]] | None = None,
    *,
    scale: float = 1.0,
    all_room: bool = True,
    total_area: float = 80.0,
    valid: bool = True,
    viewports: list[dict] | None = None,
) -> dict[str, Any]:
    """★ 完整 structural_info: 顶层 scale/all_room/total_area/valid + rooms + viewports.

    ★ apply_replacements 时写回时必须保留顶层字段, 不能只塞 {"rooms": [...]}.
    """
    if rooms is None:
        rooms = [
            make_room("livingroom_0", name="客厅"),
            make_room("bedroom_0", name="主卧"),
        ]
    si: dict[str, Any] = {
        "rooms": rooms,
        "scale": scale,
        "all_room": all_room,
        "total_area": total_area,
        "valid": valid,
    }
    if viewports is not None:
        si["viewports"] = viewports
    return si


def make_minimal_structural_info(rooms: list[dict] | None = None) -> dict[str, Any]:
    """★ 只有 rooms 字段的 structural_info (测 fallback 路径)."""
    if rooms is None:
        rooms = [make_room("livingroom_0")]
    return {"rooms": rooms}


# ===========================================================================
# Session / DB 工厂
# ===========================================================================

class FakeSession:
    """★ 一个 mock session, 字段跟 db FloorPlanSession 一致."""
    def __init__(
        self,
        conversation_id: str = "conv_test_001",
        user_id: str = "user_test_001",
        scene_id: str = "scene_old_001",
        scene_version: int = 1,
        status: str = "scene_done",
        scene_structural_info: str | None = None,
        scene_viewports: str | None = None,
    ):
        self.conversation_id = conversation_id
        self.user_id = user_id
        self.scene_id = scene_id
        self.scene_version = scene_version
        self.status = status
        self.scene_structural_info = scene_structural_info
        self.scene_viewports = scene_viewports

    # 更新后会被 update_floor_plan_session 改这些字段
    def __repr__(self):
        return (
            f"FakeSession(scene_id={self.scene_id!r}, scene_version={self.scene_version}, "
            f"status={self.status!r})"
        )


class FakeDB:
    """★ 一个 mock db session. 没用上 (代码只 await 业务方法) 但要传得进去."""
    async def __aenter__(self): return self
    async def __aexit__(self, *args): return None
    async def commit(self): pass
