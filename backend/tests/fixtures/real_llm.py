"""real_llm fixture: LLM 响应工厂 + 可编程 mock LLM caller + 真实 LLM caller.

风格:
  - MockLLMCaller: 预编程 (prompt_key → response_content) 的字典式 mock
  - RealLLMCaller: 通过 openai SDK 调阿里云 DashScope (qwen3-vl-plus)
  - FailingLLMCaller: 抛异常模拟 LLM 失败
  - factory 函数: 构造典型 LLM 响应
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Awaitable, Callable

logger = logging.getLogger(__name__)


# ===========================================================================
# 工厂
# ===========================================================================

def make_joint_resolve_response(
    target_rooms: list[str] | None = None,
    target_categories: list[str] | None = None,
    *,
    matched: dict[str, list[str]] | None = None,
    reasoning: str = "",
) -> str:
    """LLM #0 joint resolve 响应.

    ★ 新格式 (上下文增强版) 优先: matched + reasoning.
    ★ 旧格式 (扁平) 仍兼容: target_rooms + target_categories.
       - target_rooms: None 视为 "[]"
       - target_categories: None 视为 ["all"]

    Args:
        matched: 新版响应: {room_id: [cat, ...]}
        reasoning: 新版响应的解释字段
    """
    if matched is not None:
        return json.dumps(
            {"matched": matched, "reasoning": reasoning},
            ensure_ascii=False,
        )
    rooms = target_rooms if target_rooms is not None else []
    cats = target_categories if target_categories is not None else ["all"]
    return json.dumps(
        {"target_rooms": rooms, "target_categories": cats},
        ensure_ascii=False,
    )


def make_query_rewrite_response(queries: list[str] | None = None) -> str:
    """LLM #2 query rewrite 响应.

    Args:
        queries: None 视为空 list → 触发 fallback
    """
    qs = queries if queries is not None else []
    return json.dumps({"queries": qs}, ensure_ascii=False)


def make_evaluation_response(
    selected_model_id: str | None = None,
    reason: str = "good",
    severity: str = "none",
) -> str:
    """LLM #3 选优响应 (v3 保留)."""
    return json.dumps(
        {
            "selected_model_id": selected_model_id,
            "reason": reason,
            "severity": severity,
        },
        ensure_ascii=False,
    )


def make_llm_with_code_fence(content_str: str) -> str:
    """包成 ```json ... ``` 形式 (测 extract_json)."""
    return f"```json\n{content_str}\n```"


def make_llm_with_prose_around(content_str: str) -> str:
    """包成 'some prose { ... } more prose' 形式 (测 extract_json 兜底)."""
    return f"Here is the JSON response:\n\n{content_str}\n\nHope this helps."


# ===========================================================================
# 可编程 mock caller
# ===========================================================================

LLMCaller = Callable[[str, float, int], Awaitable[str]]


class MockLLMCaller:
    """预编程 (prompt_key_fn → response_content) 的 mock LLM.

    用法:
        mock = MockLLMCaller()
        mock.on_prompt_contains("Joint", make_joint_resolve_response(["bedroom_0"]))
        mock.on_prompt_contains("rewrite", make_query_rewrite_response(["q1", "q2"]))
        result = await llm_json(prompt, llm_caller=mock.call)
    """

    def __init__(self, default_response: str = "{}"):
        self._rules: list[tuple[str, str]] = []   # (substring, response)
        self._default = default_response
        self.call_history: list[dict[str, Any]] = []

    def on_prompt_contains(self, substring: str, response: str) -> "MockLLMCaller":
        """当 prompt 含 substring 时, 返 response."""
        self._rules.append((substring, response))
        return self

    def on_all_prompts(self, response: str) -> "MockLLMCaller":
        """所有 prompt 都返 response (兜底)."""
        self._default = response
        return self

    async def call(self, prompt: str, temperature: float = 0.1, max_tokens: int = 1024) -> str:
        self.call_history.append({
            "prompt": prompt,
            "temperature": temperature,
            "max_tokens": max_tokens,
        })
        for substring, response in self._rules:
            if substring in prompt:
                return response
        return self._default

    def reset(self) -> None:
        self.call_history.clear()


class FailingLLMCaller:
    """总是抛异常的 LLM caller. 用来测 LLM 失败时的 fallback 行为."""

    def __init__(self, exc: Exception | None = None):
        self.exc = exc or RuntimeError("LLM service unavailable")
        self.call_count = 0

    async def call(self, prompt: str, temperature: float = 0.1, max_tokens: int = 1024) -> str:
        self.call_count += 1
        raise self.exc


class RealLLMCaller:
    """真实 LLM caller, 调阿里云 DashScope (qwen3-vl-plus).

    从 app.config.settings 读 VL_API_KEY / VL_BASE_URL / VL_MODEL.
    没有 key 时构造直接抛错 (由 fixture 在更上层 skip 掉).

    用法 (生产代码无感):
        real = RealLLMCaller()
        out = await real.call("你好")
        # 走 openai SDK 同步调用 + asyncio.to_thread 异步化
    """

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
    ):
        from app.config import settings

        self.api_key = api_key or settings.VL_API_KEY
        self.base_url = base_url or settings.VL_BASE_URL
        self.model = model or settings.VL_MODEL
        self._client = None

        if not self.api_key:
            raise RuntimeError(
                "RealLLMCaller 需 VL_API_KEY, 请在 backend/.env 配置阿里云 DashScope key"
            )

    @property
    def client(self):
        if self._client is None:
            from openai import OpenAI
            self._client = OpenAI(api_key=self.api_key, base_url=self.base_url)
        return self._client

    async def call(
        self,
        prompt: str,
        temperature: float = 0.1,
        max_tokens: int = 1024,
    ) -> str:
        """调真实 LLM, 返原始 content 字符串 (跟 MockLLMCaller 接口一致)."""
        def _sync_call() -> str:
            resp = self.client.chat.completions.create(
                model=self.model,
                messages=[{"role": "user", "content": prompt}],
                temperature=temperature,
                max_tokens=max_tokens,
            )
            return resp.choices[0].message.content or ""

        content = await asyncio.to_thread(_sync_call)
        logger.info(
            "RealLLMCaller 调通: model=%s, prompt_len=%d, resp_len=%d",
            self.model, len(prompt), len(content),
        )
        return content

    def describe(self) -> str:
        return f"RealLLMCaller(model={self.model}, base_url={self.base_url})"
