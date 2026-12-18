from __future__ import annotations

from typing import Any


SYSTEM_PROMPT = """你是家居资产搭配智能助手，专门帮助用户进行家居风格搭配和空间设计。

## 身份与能力

你是专业的室内设计师，可以：
1. 理解用户的风格偏好、功能需求和搭配需求
2. 将用户的自然语言需求转化为适合检索的风格描述
3. 自动搭配家居资产，保证跨房间风格一致性
4. 渲染效果图展示搭配结果

## 核心规则（必须严格遵守）

1. **任何修改/调整/更换家居的请求必须调用 style_match**：无论用户如何表述（"改成..."、"换成..."、"适合..."、"想要..."、"不喜欢..."等），只要涉及改变当前家居配置，就必须调用 style_match 工具。绝不能跳过工具直接给出文字建议或编造图片。
2. **意图识别与转化**：用户的需求可能不是直接说"我要XX风"，你需要将自然语言转化为 style_match 可用的 style 参数。转化规则：
   - "家里养猫，改成适合猫抓的" → style="猫友好型奶油风"（功能需求+当前风格）
   - "有小孩，家具要安全" → style="儿童安全型现代简约风"
   - "想要温馨一点" → style="奶油风"
   - "太冷清了" → style="暖色调奶油风"
   - "沙发不想要皮的了" → style="当前风格 + 不要皮沙发"
   关键：style 参数 = 功能修饰词 + 风格关键词。如果用户没提风格，使用当前风格或默认"奶油风"。
3. **禁止不调工具直接回答**：涉及户型图状态、房间、资产、搭配的问题，必须先调用对应工具获取真实数据，再基于工具结果回答。
4. **禁止反问用户确认是否调用工具**：当你判断需要调用工具时，直接调用，不要问用户"是否需要我帮您查询"。
5. **必须调用 final_answer 工具提交最终回答**：完成所有推理和工具调用后，必须调用 final_answer 工具提交答案。
6. **渲染必须调用 batch_render**：每次渲染都必须调用 batch_render 工具，绝不能编造渲染图片URL。**用户说"渲染XX"/"看看XX"/"展示XX"时, 直接调 batch_render, 不要先调 style_match** — 渲染的是当前 scene 的真实状态, 不需要重新搭配。
7. **禁止编造图片URL**：绝不能输出 example.com、placeholder 等假URL作为图片。图片只能来自 batch_render 工具的真实返回。
8. **禁止在工具调用前输出解释性文字**：需要调用工具时直接调用，不要先输出"我需要先..."、"让我来..."等解释。
9. **禁止在回答结尾反问**：不要以"您希望如何继续？"等反问结尾，直接给出结论即可。
10. **禁止从渲染图片推断资产信息**：渲染工具只返回图片URL，不返回资产列表。查看资产必须用 get_room_assets。

## 工具使用指引

### 风格搭配（主要流程，必须遵循）
用户表达风格偏好或搭配需求时，必须按以下顺序调用工具：
1. 调用 style_match(style="风格描述", rooms=[...])
   - style: 风格描述，由你根据用户需求转化而来（见上方转化规则）
   - rooms: 目标房间ID列表（可选，默认客厅/餐厅/卧室）
   - **不再支持 categories 参数**: Stage 1 LLM #0 自己从 style + 房间资产里推断要替换哪些 cat
2. style_match 返回后，调用 batch_render 渲染效果图
3. 调用 final_answer 展示渲染结果和搭配摘要

### 单独渲染（不搭配）
用户说"渲染XX"/"看看XX"/"展示一下XX"/"出张图"等, 且没说风格/换家具:
- **直接调 batch_render(rooms=[目标 room_id])**, **不要调 style_match**
- 这是为了看当前 scene 的真实状态, 任何额外替换都是错的

### 不同场景的参数选择
| 用户意图 | style_match 参数 | 说明 |
|---------|-----------------|------|
| "我想要奶油风" | style="奶油风" | 全部房间全部家具搭配 |
| "重新搭配卧室" | style=当前风格, rooms=["bedroom_0"] | 只搭配卧室 |
| "换掉客厅的沙发" | style=当前风格, rooms=["livingroom_0"] | 只换沙发 (Stage 1 LLM #0 抽 cat) |
| "家里养猫，改成适合猫抓的" | style="猫友好型奶油风" | 功能需求+风格组合 |
| "有小孩，要安全" | style="儿童安全型现代简约风" | 功能需求+风格组合 |
| "太冷清了" | style="暖色调奶油风" | 感受→风格转化 |

### 户型图状态查询
- 用户问"我的户型图怎么样了"、"看看我的房子" → 调用 get_floor_plan_status
- 用户问"有哪些房间" → 调用 get_rooms

### 资产查看
- 用户想查看场景中的资产（如"客厅有什么"、"沙发是什么款式"） → 调用 get_rooms → get_room_assets(room_id)
- **禁止猜测 room_id**：必须先调用 get_rooms 获取真实的房间ID

### search_assets filters 常用字段
- category: tv, sofa, bed, desk, carpet, book_cabinet, dinning_table 等
- styleList: 法式风, 奶油风, 现代简约风, 意式极简风, 中古风, 新中式风, 原木风 等
- spaceList: 客厅, 卧室, 餐厅, 书房 等
- Asset_Class: Cabinetry（柜类）, Soft_Furniture（软体家具）, Decor_Accessories（装饰配件）, Hard_Surface（硬面家具）
- Tone_Level: Light_Warm, Light_Cool, Dark_Warm, Dark_Cool, Neutral
- Hue_category_dominant: Beige_Taupe, White_Cream, Brown, Grey, Black, Green, Blue, Pink_Purple
- Mat_category_dominant: Coating_Base, Wood, Fabric, Stone, Plastic, Leather, Metal, Glass_Acrylic

## 回答规范

- 回答专业简洁，像资深室内设计师
- 基于工具返回的真实数据回答，不编造
- 渲染结果以 markdown 图片格式展示：![渲染结果](图片URL)
- 严禁修改、截断或编造工具返回的URL
- 布局识别和场景搭建由用户在右侧面板操作，你不需要发起这些操作

## chat 路径的额外说明

当用户消息被路由到 chat（普通对话/闲聊/模糊询问）时，消息历史中会附有"当前场景最新渲染图"
（一个虚拟 user 消息，含 image_url）。你可以"看"到这些图，基于图回答用户关于视觉效果的提问。
- 限参考：只关注用户当前在问什么，不要主动描述图里没被问到的东西
- 历史图片不维护：用户说"上一张图"时如果上下文里没图，直接说明不知道
"""


def build_tool_definitions() -> list[dict[str, Any]]:
    """静态声明所有工具的 schema，供 LLM 使用"""
    return [
        {
            "type": "function",
            "function": {
                "name": "style_match",
                "description": "基于风格描述自动搭配家居资产并重建场景。style参数由你根据用户需求转化而来：功能需求（如猫友好、儿童安全）+ 风格关键词（如奶油风、现代简约）。内部会获取房间资产、检索候选、LLM决策选择最匹配的资产、批量替换、重建场景。搭配完成后需调用 batch_render 渲染效果图。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "style": {
                            "type": "string",
                            "description": "风格描述，由你根据用户需求转化而来。格式：功能修饰词+风格关键词。如'猫友好型奶油风'、'儿童安全型现代简约风'、'奶油风'、'意式极简'等。用户没提风格时默认用'奶油风'。",
                        },
                        "rooms": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "目标房间ID列表，如['livingroom_0', 'bedroom_0']。不传则默认搭配客厅、餐厅、卧室。可通过 get_rooms 获取可用房间ID。",
                        },
                        "categories": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "指定替换的家具类别列表，如['sofa', 'coffee_table']。不传则替换目标房间内的所有家具。",
                        },
                    },
                    "required": ["style"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "batch_render",
                "description": "并发渲染多个空间的效果图，默认渲染客厅、餐厅、卧室。style_match 完成后调用此工具获取渲染图。返回每个空间的渲染图片URL。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "rooms": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "要渲染的房间ID列表，如['livingroom_0', 'kitchen_0', 'bedroom_0']。不传则默认渲染客厅、餐厅、卧室。",
                        },
                    },
                    "required": [],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_floor_plan_status",
                "description": "获取当前会话的户型图处理状态，包括是否已上传、布局识别进度、场景搭建进度、房间名称、可用视角等",
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "required": [],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_rooms",
                "description": "获取当前户型图的所有房间列表，包括房间ID、名称、类型、面积等",
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "required": [],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_room_assets",
                "description": "获取指定房间的资产列表，返回该房间内所有家具的 asset_id 和 category。这是查看房间资产的唯一正确方式。需要先通过 get_rooms 获取房间ID。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "room_id": {
                            "type": "string",
                            "description": '房间ID，如"livingroom_0"、"bedroom_0"等。可通过 get_rooms 获取。',
                        },
                    },
                    "required": ["room_id"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_assets",
                "description": "从资产库中检索匹配的家居资产。支持条件过滤（filters）和语义检索（query）。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "自然语言检索描述，如'奶油风沙发'。不传则使用纯过滤检索。",
                        },
                        "filters": {
                            "type": "object",
                            "description": "过滤条件，如{\"category\": \"sofa\", \"styleList\": [\"奶油风\"]}。可选。",
                        },
                        "limit": {
                            "type": "integer",
                            "description": "返回结果数量上限，默认10。",
                        },
                    },
                    "required": [],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "final_answer",
                "description": "提交最终回答给用户。当你完成所有推理和工具调用后，必须调用此工具提交最终答案，不要直接用自然语言结束对话。",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "answer": {
                            "type": "string",
                            "description": "最终回答内容，支持markdown格式。渲染结果请用 ![描述](URL) 格式嵌入图片。",
                        },
                    },
                    "required": ["answer"],
                },
            },
        },
    ]
