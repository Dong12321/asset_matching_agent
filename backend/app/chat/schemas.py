from pydantic import BaseModel
from typing import Any


class ConversationCreate(BaseModel):
    title: str = "新对话"
    model_config: dict[str, Any] = {}


class ConversationOut(BaseModel):
    id: str
    title: str
    model_config: dict[str, Any] = {}
    created_at: str
    updated_at: str


class MessageCreate(BaseModel):
    content: str


class MessageOut(BaseModel):
    id: str
    conversation_id: str
    role: str
    content: str
    images: list[str] = []
    steps: list[dict[str, Any]] = []
    references: list[dict[str, Any]] = []
    created_at: str
