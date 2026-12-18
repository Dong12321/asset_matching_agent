from __future__ import annotations

from typing import Any, Optional
from enum import Enum

from pydantic import BaseModel


class StepType(str, Enum):
    THINKING = "thinking"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    FINAL_ANSWER = "final_answer"
    ERROR = "error"


class AgentStep(BaseModel):
    step_type: StepType = StepType.THINKING
    content: str = ""
    tool_name: Optional[str] = None
    tool_args: Optional[dict[str, Any]] = None
    tool_result: Optional[dict[str, Any]] = None
    round_number: int = 0


class AgentState(BaseModel):
    query: str = ""
    steps: list[AgentStep] = []
    current_round: int = 0
    max_rounds: int = 20
    is_complete: bool = False
    final_answer: str = ""
    references: list[dict[str, Any]] = []
