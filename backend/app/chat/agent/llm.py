from __future__ import annotations

import json
from typing import Any

from openai import AsyncOpenAI, OpenAI

from app.config import settings


class AgentLLM:
    """统一使用 qwen3-vl-plus，同时支持文本和图片.

    同时保留同步 client (兼容现有流式调用) 与异步 async_client (并发场景).
    """

    def __init__(self) -> None:
        self._client: OpenAI | None = None
        self._async_client: AsyncOpenAI | None = None

    @property
    def client(self) -> OpenAI:
        if self._client is None:
            self._client = OpenAI(
                api_key=settings.VL_API_KEY,
                base_url=settings.VL_BASE_URL,
            )
        return self._client

    @property
    def async_client(self) -> AsyncOpenAI:
        if self._async_client is None:
            self._async_client = AsyncOpenAI(
                api_key=settings.VL_API_KEY,
                base_url=settings.VL_BASE_URL,
            )
        return self._async_client

    @property
    def model(self) -> str:
        return settings.VL_MODEL

    def chat_stream(
        self,
        messages: list[dict[str, Any]],
        temperature: float = 0.6,
        max_tokens: int = 4096,
    ) -> Any:
        """流式调用，文本和图片统一走 qwen3-vl-plus"""
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        return self.client.chat.completions.create(**kwargs)


agent_llm = AgentLLM()
