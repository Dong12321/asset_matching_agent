"""意图路由模块：LLM 只负责理解意图+提取参数，代码决定调用哪个工具。

路由流程：
1. 将用户消息 + 上下文发给 LLM，要求输出 JSON 格式的意图分类
2. 代码解析 JSON，根据 intent 类型决定执行路径
3. 不再依赖 LLM 自主选择工具
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.chat.agent.llm import agent_llm

logger = logging.getLogger(__name__)

# 意图类型
INTENT_STYLE_MATCH = "style_match"      # 风格搭配/修改/替换
INTENT_QUERY = "query"                   # 查询户型图/房间/资产状态
INTENT_CHAT = "chat"                     # 普通对话（打招呼/闲聊/感谢等）

_ROUTE_PROMPT = """你是一个意图分类器。根据用户消息和当前户型图状态，判断用户意图并提取参数。

## 意图类型

1. **style_match** — 用户想修改/调整/更换家居风格或家具。包括：
   - 直接说风格："我想要奶油风"、"换成意式极简"
   - 功能需求："家里养猫，改成适合猫抓的"、"有小孩要安全"
   - 感受描述："太冷清了"、"想要温馨一点"
   - 局部替换："沙发不想要皮的了"、"换掉客厅的茶几"
   - 任何涉及"改成"、"换成"、"适合"、"想要"、"不喜欢"、"换掉"等改变当前配置的表述
   - **重要: "渲染XX"/"看看XX"/"展示XX" 不属于 style_match, 属于 query** (query_type=render)

2. **query** — 用户想查看/了解当前状态。包括：
   - "我的户型图怎么样了"、"有哪些房间"
   - "客厅有什么家具"、"沙发是什么款式"
   - "看看我的房子"
   - **"渲染XX"/"出张图"/"展示一下XX"** → query_type="render", 这是只渲染当前 scene, 不做任何替换
   - **关于已有渲染图/图片的问题**: "这张图片是哪个房间的"、"这三张图分别是哪间房"、"这个效果图对应哪个空间" → query_type="image_analysis", 不做渲染也不做替换

3. **chat** — 普通对话，不涉及户型图操作。包括：
   - 打招呼、感谢、闲聊
   - 询问你的能力（"你能做什么"）

## 输出格式

只输出一个 JSON，不要其他文字：
```json
{
  "intent": "style_match|query|chat",
  "style": "风格描述（仅 style_match 需要）",
  "rooms": ["room_id列表（可选）"],
  "query_type": "status|rooms|assets|render|image_analysis（仅 query 需要）"
}
```

### style 参数规则
- style 字段应完整保留用户的原始需求描述，不要添加默认值。
- 如果用户提到了具体条件（如颜色、材质、风格），直接保留原话。
- 不要臆测用户没提到的条件，不要添加默认风格。

### 当前户型图状态
{floor_plan_context}

### 用户消息
{user_message}"""


async def route_intent(
    user_message: str,
    floor_plan_context: str = "",
) -> dict[str, Any]:
    """意图路由：返回结构化的意图分类和参数

    Returns:
        {
            "intent": "style_match" | "query" | "chat",
            "style": str,           # style_match 时的风格描述
            "rooms": list[str],     # 目标房间
            "query_type": str,      # query 时的查询类型
        }
    """
    prompt = (
        _ROUTE_PROMPT.replace("{floor_plan_context}", floor_plan_context or "未获取")
        .replace("{user_message}", user_message)
    )

    try:
        response = agent_llm.client.chat.completions.create(
            model=agent_llm.model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,  # 低温度，确保输出稳定
            max_tokens=512,
        )

        content = response.choices[0].message.content or ""
        logger.info(f"[route_intent] raw LLM output: {content}")

        # 提取 JSON
        json_match = re.search(r"```(?:json)?\s*([\s\S]*?)```", content)
        if json_match:
            content = json_match.group(1).strip()

        start = content.find("{")
        end = content.rfind("}") + 1
        if start >= 0 and end > start:
            result = json.loads(content[start:end])
        else:
            logger.warning(f"[route_intent] no JSON found, fallback to chat")
            return {"intent": INTENT_CHAT}

        intent = result.get("intent", INTENT_CHAT)
        # 校验 intent 值
        if intent not in (INTENT_STYLE_MATCH, INTENT_QUERY, INTENT_CHAT):
            intent = INTENT_CHAT

        return {
            "intent": intent,
            "style": result.get("style", ""),
            "rooms": result.get("rooms") or [],
            "query_type": result.get("query_type", ""),
        }

    except Exception as e:
        logger.error(f"[route_intent] failed: {e}")
        return {"intent": INTENT_CHAT, "model_unavailable": True}
