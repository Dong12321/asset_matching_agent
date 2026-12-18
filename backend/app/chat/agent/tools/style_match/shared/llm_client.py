"""LLM 调用封装 (mock 边界).

所有 LLM 调用走这里. 单测 patch llm_client._llm_json 即可.
"""
from __future__ import annotations

import json
import logging
import re
import sys
from typing import Any

from app.chat.agent.llm import agent_llm

logger = logging.getLogger(__name__)


# ===========================================================================
# Windows GBK 兼容: 重设 stdout 为 utf-8
# ===========================================================================

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass


def safe_print(*args, **kwargs) -> None:
    """Windows GBK 安全打印 (LLM 输出可能含 emoji, 不会炸)."""
    try:
        print(*args, **kwargs)
    except UnicodeEncodeError:
        enc = (sys.stdout.encoding or "utf-8") if sys.stdout else "utf-8"
        safe = []
        for a in args:
            s = str(a)
            safe.append(s.encode(enc, errors="replace").decode(enc, errors="replace"))
        print(*safe, **kwargs)


# ===========================================================================
# JSON 抽取
# ===========================================================================

def extract_json(content: str) -> dict | None:
    """从 LLM 响应中抠 JSON.

    策略 (按顺序):
      1) 去掉 ```json ... ``` 包裹
      2) 直接 json.loads
      3) 兜底: 找第一个 { ... }
    """
    if not content:
        return None
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", content)
    if m:
        content = m.group(1).strip()
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{[\s\S]*\}", content)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            return None
    return None


# ===========================================================================
# LLM 调用
# ===========================================================================

async def llm_json(
    prompt: str,
    temperature: float = 0.1,
    max_tokens: int = 1024,
    llm_caller: Any | None = None,
) -> dict | None:
    """一次 LLM 调用, 强制返回 JSON dict.

    llm_caller: 测试时可注入 fake 函数 (mock 边界).
                默认走 agent_llm.client.chat.completions.create.
    """
    if llm_caller is not None:
        try:
            content = await llm_caller(prompt, temperature, max_tokens)
            return extract_json(content) if isinstance(content, str) else content
        except Exception as e:
            logger.warning(f"llm_caller failed: {e}")
            return None

    try:
        response = await agent_llm.async_client.chat.completions.create(
            model=agent_llm.model,
            messages=[{"role": "user", "content": prompt}],
            temperature=temperature,
            max_tokens=max_tokens,
        )
        content = response.choices[0].message.content or ""
        return extract_json(content)
    except Exception as e:
        logger.warning(f"LLM call failed: {e}")
        return None
