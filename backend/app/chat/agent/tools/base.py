from __future__ import annotations

import json
from abc import ABC, abstractmethod
from typing import Any


class BaseTool(ABC):
    name: str = ""
    description: str = ""

    @abstractmethod
    async def execute(self, **kwargs: Any) -> dict[str, Any]:
        ...


class FinalAnswerTool(BaseTool):
    name = "final_answer"
    description = "提交最终回答给用户。当你完成所有推理和工具调用后，必须调用此工具提交最终答案，不要直接用自然语言结束对话。"

    async def execute(self, **kwargs: Any) -> dict[str, Any]:
        answer = kwargs.get("answer", "")
        references = kwargs.get("references", [])
        return {"answer": answer, "references": references, "is_final": True}


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, BaseTool] = {}

    def register(self, tool: BaseTool) -> None:
        self._tools[tool.name] = tool

    def get(self, name: str) -> BaseTool | None:
        return self._tools.get(name)

    async def execute_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        tool = self.get(name)
        if not tool:
            return {"error": f"工具 {name} 不存在"}
        try:
            return await tool.execute(**args)
        except Exception as e:
            return {"error": f"工具执行失败: {e}"}


def create_tool_registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(FinalAnswerTool())
    return registry
