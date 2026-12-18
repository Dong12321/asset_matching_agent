import uuid
from datetime import datetime, timezone

from sqlalchemy import String, Boolean, DateTime, Integer, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database.postgres import Base


def _uuid() -> str:
    return str(uuid.uuid4())


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(256), default="新对话")
    model_config: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    conversation_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, default="")
    images: Mapped[str] = mapped_column(Text, default="[]")
    steps: Mapped[str] = mapped_column(Text, default="[]")
    references: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class TaggingRecord(Base):
    """打标任务记录，用于溯源"""
    __tablename__ = "tagging_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    batch_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    model_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    # 打标状态
    annotate_status: Mapped[str] = mapped_column(String(16), default="pending")  # pending/success/failed
    annotate_error: Mapped[str] = mapped_column(Text, default="")
    annotation_result: Mapped[str] = mapped_column(Text, default="")  # VL 原始 JSON
    # 平台同步
    sync_status: Mapped[str] = mapped_column(String(16), default="pending")  # pending/success/failed/skipped
    sync_error: Mapped[str] = mapped_column(Text, default="")
    # 入库状态
    db_status: Mapped[str] = mapped_column(String(16), default="pending")  # pending/success/failed/skipped
    db_error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))


class FloorPlanSession(Base):
    """户型图处理会话状态，服务重启后依然保留"""
    __tablename__ = "floor_plan_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    conversation_id: Mapped[str] = mapped_column(String(36), nullable=False, unique=True, index=True)

    # 当前状态
    status: Mapped[str] = mapped_column(String(32), default="idle")  # idle/waiting_floor_plan/layout_recognizing/layout_done/building_scene/scene_done/rendering/render_done/error

    # 户型图信息
    floor_plan_img_url: Mapped[str] = mapped_column(Text, default="")  # 用户上传的原始户型图URL

    # 布局识别结果
    layout_id: Mapped[str] = mapped_column(String(128), default="")
    layout_result_img_url: Mapped[str] = mapped_column(Text, default="")  # 语义图URL
    layout_structural_info: Mapped[str] = mapped_column(Text, default="")  # JSON字符串

    # 场景搭建结果
    scene_id: Mapped[str] = mapped_column(String(128), default="")
    scene_version: Mapped[int] = mapped_column(Integer, default=0)
    scene_assets: Mapped[str] = mapped_column(Text, default="")  # JSON字符串，资产列表
    scene_viewports: Mapped[str] = mapped_column(Text, default="")  # JSON字符串，视角列表
    scene_structural_info: Mapped[str] = mapped_column(Text, default="")  # JSON字符串，场景搭建后的完整结构化数据（含rule_furniture）
    # 派生缓存: room_assets_map, 由 scene_structural_info 解析出, cat 用映射后的标准名
    # 形态: {room_id: [mapped_cat_name, ...]}
    # 失效时机: 每次渲染完成后 (与 scene_structural_info 同步刷新)
    room_assets_map_json: Mapped[str] = mapped_column(Text, default="")
    # Stage 1 输出状态: active_focus, 上一轮聚焦的 (room_id → [cat])
    # 替代 selected_room_id (单房间), 升级为 room + cat 双向
    # 失效时机: 每次 Stage 1 完成后 (写入)
    active_focus_json: Mapped[str] = mapped_column(Text, default="")
    design_style: Mapped[int] = mapped_column(Integer, default=0)  # 设计风格

    # ★ chat 路径用: 最近一次渲染的图片 URL 列表
    # 形态: ["https://...volces.com/.../1.png", ...]
    # 写入时机: batch_render 完成后 (覆盖式)
    # 用途: chat LLM 注入 multimodal, 限 3 张, 跟 batch_render 默认 3 房对应
    # 历史图片不保留 (特例, 用户提"上一张图" 不做召回)
    latest_render_images: Mapped[str] = mapped_column(Text, default="[]")

    # A3 参考图理解留痕。只保存结构化特征和诊断信息，不保存 base64 图片数据。
    # 形态: reference_schema.A3-v1 JSON；每次新的参考图请求覆盖上一份结果。
    reference_image_understanding_json: Mapped[str] = mapped_column(Text, default="{}")

    # 当前进行中的任务
    current_task_id: Mapped[str] = mapped_column(String(128), default="")
    task_type: Mapped[str] = mapped_column(String(32), default="")  # layout_recognition / build_scene / render
    task_status: Mapped[str] = mapped_column(String(16), default="")  # pending/running/success/failed
    task_error: Mapped[str] = mapped_column(Text, default="")

    # ★ 移除 selected_room_id 字段 (功能由 active_focus_json 接管)
    #   旧 selected_room_id 是 active_focus_json 的单房间投影, 现在直接读 active_focus_json

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
