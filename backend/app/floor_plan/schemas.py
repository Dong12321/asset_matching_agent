from __future__ import annotations

from pydantic import BaseModel
from typing import Optional, List, Dict, Any


class FloorPlanSessionOut(BaseModel):
    """户型图会话状态输出"""
    id: str
    conversation_id: str
    status: str
    floor_plan_img_url: str = ""
    layout_id: str = ""
    layout_result_img_url: str = ""
    scene_id: str = ""
    scene_version: int = 0
    current_task_id: str = ""
    task_type: str = ""
    task_status: str = ""
    task_error: str = ""
    # ★ 旧 selected_room_id 已删, 由 active_focus_json 接管 (Stage 1 完成时维护)
    created_at: str = ""
    updated_at: str = ""

    class Config:
        from_attributes = True


class LayoutRecognitionSubmit(BaseModel):
    """布局识别任务提交"""
    floor_plan_img_url: str


class BuildSceneSubmit(BaseModel):
    """场景搭建任务提交"""
    layout_id: str
    design_style: int = 0  # 0=随机风格


class ViewportRenderSubmit(BaseModel):
    """视角渲染任务提交"""
    scene_id: str
    scene_version: int = 1
    viewport: Dict[str, Any]


class TaskQuery(BaseModel):
    """任务查询"""
    task_id: str


# ★ 旧 SelectRoomRequest 已删 (selected_room_id 字段下线, 房间由 Stage 1 自动解析)


class FloorPlanStatusResponse(BaseModel):
    """户型图处理状态响应"""
    status: str
    message: str
    can_proceed: bool
    floor_plan_img_url: Optional[str] = None
    layout_id: Optional[str] = None
    layout_result_img_url: Optional[str] = None
    scene_id: Optional[str] = None
    scene_version: Optional[int] = None
    design_style: Optional[int] = None
    # ★ 旧 selected_room_id 已删, 改返 active_focus
    active_focus: Optional[Dict[str, List[str]]] = None
    reference_image_understanding: Optional[Dict[str, Any]] = None
    scene_room_ids: list[str] = []
    current_task_id: Optional[str] = None
    task_type: Optional[str] = None
    task_status: Optional[str] = None
    task_error: Optional[str] = None
