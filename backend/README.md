# 后端 · Asset Matching Agent

`backend/` 是整个智能家居资产搭配系统的服务端。基于 **FastAPI** + **异步 SQLAlchemy** + **Qdrant** + **PostgreSQL** + **Redis**, 对外暴露打标、向量检索、会话聊天、户型图全链路能力。

> **架构一句话**: 以 `FloorPlanSession` 会话为唯一持久化锚点, 围绕它跑 4 阶段搭配流水线 (style_match) + 渲染 + 多模态对话。

---

## 1. 项目核心: 会话 (FloorPlanSession)

`backend/app/database/models.py:73-122` 的 `FloorPlanSession` 是**整个系统的事实源**。一个 `conversation_id` 对应一行, 记录户型图从上传到渲染的完整生命周期。

### 1.1 状态机

```
idle
  └─ 用户上传户型图
     waiting_floor_plan
       └─ 平台调起布局识别
          layout_recognizing ──→ layout_done
                                   └─ 平台调起场景搭建
                                      building_scene ──→ scene_done
                                                              └─ 触发 batch_render
                                                                 rendering ──→ render_done
                                                                                 (可继续 style_match → 回到 scene_done → rendering)
                                                                                 任何阶段失败 → error
```

### 1.2 持久化字段

| 字段 | 含义 | 写入时机 |
|---|---|---|
| `status` | 当前阶段 (`idle/layout_recognizing/layout_done/building_scene/scene_done/rendering/render_done/error`) | 每次阶段切换 |
| `floor_plan_img_url` | 用户上传的原始户型图 | 用户上传时 |
| `layout_id` | 平台布局识别返回的 ID | 布局识别完成 |
| `layout_result_img_url` | 语义图 URL | 布局识别完成 |
| `layout_structural_info` | 布局 JSON 字符串 | 布局识别完成 |
| `scene_id` / `scene_version` | 平台场景 ID + 版本号 (每次重建自增) | 场景搭建完成 / 资产替换后 |
| `scene_assets` / `scene_viewports` | 资产列表 / 视角列表 JSON | 场景搭建完成 |
| `scene_structural_info` | 场景搭建后的完整结构化数据 (含 `rule_furniture`) | 场景搭建完成 |
| `room_assets_map_json` | **派生缓存**: `{room_id: [mapped_cat, ...]}`, 由 `scene_structural_info` 解析出 | 每次场景重建后 (`sync_session_after_scene_rebuild`) |
| `active_focus_json` | **意图缓存**: `{room_id: [cat, ...]}`, 上一轮 Stage 1 选中的房间+类别 | 每次 Stage 1 完成 (立即 commit, 失败也保留) |
| `latest_render_images` | 最近一次渲染的图片 URL 列表 (最多 3 张) | 每次 `batch_render` 完成后 (覆盖式) |
| `current_task_id` / `task_type` / `task_status` / `task_error` | 当前平台异步任务状态, 供轮询/并发控制 | 任务提交/完成/失败时 |

> **重要**: `selected_room_id` 字段已删除, 房间+类别的"用户聚焦"信息统一由 `active_focus_json` 维护, 这是双向 (room + cat) 的, 比单房间精确。

### 1.3 自动迁移

`backend/app/database/postgres.py:67-76` 的 `init_db()` 在启动时:
1. 跑 `Base.metadata.create_all` (建表)
2. 跑 `_migrate_table()` 给已有表**幂等**加列 (用 `IF NOT EXISTS` 风格)

新增列 (如 `latest_render_images`) **不需要 Alembic**, 启动时自动迁移。

---

## 2. LLM 工具集 (Tools)

工具通过 `BaseTool` 接口 ([backend/app/chat/agent/tools/base.py](file:///d:/CodeProject/家居_检索/asset-matching-agent/backend/app/chat/agent/tools/base.py)) 实现, 由 `engine.py:88-100` 的 `ToolRegistry` 统一注册。

### 2.1 注册到主会话 LLM 的工具 (10 个)

| 工具名 | 用途 | 何时用 |
|---|---|---|
| `get_floor_plan_status` | 查会话当前状态 (阶段/房间/视角) | 不确定流程进度时 |
| `get_rooms` | 列当前场景所有房间 `_id` + `name` | 任何"按房间"操作前 |
| `get_scene_viewports` | 列场景的可用视角配置 (name/room_id/type/camera) | 渲染特定房间时 |
| `query_render_task` | 查指定渲染任务的状态 + 图 URL | 用户在轮询 |
| `get_room_assets` | 查指定房间的资产列表 (asset_id/category), **强制要求 room_id 非空** | 排查房间内具体资产 |
| `search_assets` | 检索资产库 (Qdrant), 支持 `query` (语义) + `filters` (tag) 双路 | 找候选资产 |
| `replace_asset` | 替换场景内资产, 默认 `auto_render=True` 自动重建+渲染 | 单点替换 |
| `build_scene` | 基于当前 `layout_id` 重建场景, 拿新 `scene_id` | 替换资产后 / 手动重建 |
| `style_match` | **核心**: 完整搭配流水线 (Stage 1-4) | 用户提"换奶油风""搭配XX" |
| `batch_render` | 并发渲染多房间视角 (默认 3 房), **写入 latest_render_images** | style_match 后 / 用户要求看效果 |

### 2.2 仅供 style_match 内部使用的工具 (不出现在 LLM tool list)

| 工具 | 用途 |
|---|---|
| `get_asset_tags` | 按 asset_id (modelID) 批量查 Qdrant 7 个核心 tag |
| `get_room_assets_with_tags` | 一步到位: 给定 room_id 返回所有资产的 id + 完整 tag |

### 2.3 已废弃工具

- `RenderViewportTool` (单视角 substring 匹配): 改用 `batch_render(rooms=[...])` 更直接, 避免误匹配。

---

## 3. style_match 工具: 4 阶段编排

入口: [backend/app/chat/agent/tools/style_match/tool.py](file:///d:/CodeProject/家居_检索/asset-matching-agent/backend/app/chat/agent/tools/style_match/tool.py)

`StyleMatchTool.execute(style, conversation_id, rooms=None, categories=None)` 是主入口, 串联 4 个 Stage。

> 上下文增强: 每次 style_match 跑前, 会先加载 `room_assets_map_json` + `active_focus_json` + 最近 5 条 user 历史提问, 注入 Stage 1 LLM prompt 增强意图识别。

### Stage 1 — 意图解析 (joint room + cat)

文件: [stage1/](file:///d:/CodeProject/家居_检索/asset-matching-agent/backend/app/chat/agent/tools/style_match/stage1/)

**目的**: 把用户自然语言"客厅沙发换成奶油风, 厨房柜子也换了"解析成 `{room_id: [cat, ...]}`。

**唯一路径 (LLM #0)**: 调 `resolve_rooms_and_cats()`, prompt 带 `room_assets_map` + `active_focus` + 最近 5 条 user 历史。**Stage 1 LLM 是 room + cat joint resolve 的唯一入口**, 因为 Router LLM 是轻量分类器, 不做 cat 抽取 (它没有 cat_mapping 表, 例子没教)。

> **历史**: 早版本有"显式 categories"分支 (engine 把 router 抽的 categories 透传给 style_match 跳过 LLM #0), 实际基本不触发, 已合并到唯一路径。

**关键子模块**:
- `resolve_rooms_and_cats.py` — LLM #0, joint resolve (room hint + cat 1:1 映射到 Qdrant 144 cat 集合)
- `parse_room_assets_map.py` — 从 `scene_structural_info` 派生 `{room_id: [mapped_cat]}`, 写入 `room_assets_map_json`

> **Stage 1b 已删**: 旧版有 `parse_conditions.py` (无 LLM substring 抽 style/颜色/材质 + 房间主风格兜底), 后续 Stage 2 重做更完善的 tag filter, 故此阶段移除。

**输出**: `ResolveResult { matched_by_room, matched_room_ids, skipped_unknown_cats, fallback }`

**关键 commit**: Stage 1 完成后**立即 commit** `active_focus_json`, 后续 Stage 失败也保留意图 (用户重试的兜底)。



### Stage 2 — 并行检索 (每个资产 1 次完整 pipeline)

文件: [stage2/](file:///d:/CodeProject/家居_检索/asset-matching-agent/backend/app/chat/agent/tools/style_match/stage2/)

每个 task 走多路召回 + 综合排序:

```
AssetTask(search_query, search_tags, category)
              │
              ▼
    对每个 search_tags 维度单独 tag_filter
              │
              ▼
        合并去重 → 候选池
              │
              ▼
    对候选池跑 vector_rank (仅打分, 不引入新候选)
              │
              ▼
    按向量分 + 维度匹配分综合排序
              │
              ▼
    截断到 MAX_CANDIDATES_PER_ASSET (默认 6)
```

**3 子模块**:
- `search_tag_filter.py` — Qdrant payload filter (cat/styleList/Hue/Mat 等)
- `search_vector_rank.py` — 向量相似度排序 + 阈值过滤
- `search_per_asset.py` — 编排: 多路召回 + 并发

**并发**: 所有 task `asyncio.gather` 并行跑。

### Stage 3 — 选优 (v2 规则版)

文件: [stage3/select_best_per_asset.py](file:///d:/CodeProject/家居_检索/asset-matching-agent/backend/app/chat/agent/tools/style_match/stage3/select_best_per_asset.py)

**v2 简化**: 不调 LLM #3, 硬过滤 `category` 严格匹配后取 #1。

**保留接口**: `select_best_with_llm()` 留给 v3 升级。

**输出**: 每个 task 1 个 `AssetDecision { selected_id, selected_payload, new_path, reason, severity }`

### Stage 4 — 应用替换 (5 步串联)

文件: [stage4/](file:///d:/CodeProject/家居_检索/asset-matching-agent/backend/app/chat/agent/tools/style_match/stage4/)

```
1. patch_structural_info    纯函数, 改 structural_info 字典中的 rule_furniture._id
2. write_layout              平台 write_layout_result API → 拿 new_layout_id
3. build_scene               submit_build_scene + poll_task → 拿 new_scene_id + viewports
4. refresh_viewports         3 源 fallback: build_data → API → 空数组
5. update_floor_plan_session 写 DB: scene_id + scene_version + scene_structural_info + viewports
                             + 触发 sync_session_after_scene_rebuild (刷新 room_assets_map, 同步 active_focus)
```

**任一失败 → 早返回 `{"error": "..."}`**, 不污染后续步骤。

**单测友好**: 5 步每步都有 `*_fn` 注入点, 可在测试里 mock 平台 client。

**卡点 3 入口**: `StyleMatchTool.execute_fixed_replace(conversation_id, replacements=[...])` 跳过 Stage 1-3, 直接吃固定列表跑 Stage 4, 用作对照组。

---

## 4. 资产替换工具: `replace_asset` (单点)

文件: [backend/app/chat/agent/tools/floor_plan_tools.py:591-849](file:///d:/CodeProject/家居_检索/asset-matching-agent/backend/app/chat/agent/tools/floor_plan_tools.py#L591-L849)

**签名**: `replace_asset(room_id, new_model_id, old_asset_id="", category="", auto_render=True)`

**`auto_render=True` (默认) 完整流程**:
1. 从 `scene_structural_info` 缓存读场景数据
2. 找目标房间, 按 `old_asset_id` 精确匹配或 `category` 模糊匹配, 定位要替换的资产
3. 改 `rule_furniture[i]._id` 路径
4. 调平台 `write_layout_result` 拿 `new_layout_id`
5. 调平台 `submit_build_scene` + `poll_task` 拿 `new_scene_id` + `new_viewports`
6. 拉取最新 `scene_structural_info`, 写 DB
7. **同步派生缓存**: `sync_session_after_scene_rebuild` (刷 `room_assets_map_json` + 同步 `active_focus_json`)
8. **立即渲染**: 调 `BatchRenderTool.execute()` 默认 3 房, 把成功的 image_url 写入 `latest_render_images`

**`auto_render=False`**: 只做 1-6 步, 不重建不渲染。LLM 一次替换多个资产后, 手动调 `build_scene` + `batch_render`。

**返回字段**:
- 必含: `status / room_id / old_asset_id / new_model_id / old_path / new_path / new_layout_id`
- 重建后: `auto_render / new_scene_id / new_scene_version / render (含 renders[] 数组)`
- 失败: `build_scene_error` 或 `error` 字段

---

## 5. 渲染工具: `batch_render`

文件: [backend/app/chat/agent/tools/batch_render.py](file:///d:/CodeProject/家居_检索/asset-matching-agent/backend/app/chat/agent/tools/batch_render.py)

**签名**: `batch_render(conversation_id, rooms=None, ...)`, `rooms` 默认 `["livingroom_0", "kitchen_0", "bedroom_0"]`

**流程**:
1. 读 `session.scene_viewports` (DB 缓存), 没有则调平台 `get_structural_info` 拉
2. 按 `rooms` 过滤, 每个房间取一个 viewport (优先 `type=normal`)
3. **并发** `asyncio.gather` 提交 `submit_viewport_render` + `poll_task` (max_retries=60, interval=3s)
4. 成功渲染的 `result_img_url` **写入 `session.latest_render_images`** (覆盖式, 限 3 张)

**返回**: `{ status, renders[], success_count, total_count, image_urls[], message }`

**`image_urls` 顶层字段** 供 chat 路径直接拿。

---

## 6. chat 路径: 多模态对话

文件: [backend/app/chat/agent/engine.py:534-622](file:///d:/CodeProject/家居_检索/asset-matching-agent/backend/app/chat/agent/engine.py#L534-L622)

当 router 判定 `intent=chat` 时:
1. 加载 `session.latest_render_images` (最多 3 张)
2. 在 system prompt 后插入一个虚拟 user 消息, content 是 multimodal `image_url` 列表
3. LLM 可以"看"到当前最新渲染图, 基于图回答用户问题

**前置条件**: LLM 必须支持多模态 (`image_url` 内容类型)。系统 prompt 中已说明: "请按需参考, 不要主动描述图片内容"。

**没有 latest_render_images 的兜底**: 跳过注入, 走纯文本 chat (历史图片不维护, "上一张图" 不做召回)。

---

## 7. 引擎总览: 路由驱动

文件: [backend/app/chat/agent/engine.py](file:///d:/CodeProject/家居_检索/asset-matching-agent/backend/app/chat/agent/engine.py)

**入口**: `Engine.execute_stream(messages, conversation_id, user_id)` (SSE 流式)

```
用户消息
   │
   ▼
[1] route_intent (Router LLM)          轻量意图分类
   │  提取: intent ∈ {style_match, query, chat}
   │        + style, rooms, categories (供 style_match 跳过 Stage 1 LLM #0)
   ▼
[2a] style_match 路径 (代码驱动)         style_match + batch_render + final_answer (LLM 总结)
[2b] query 路径 (LLM 自主调工具)         LLM tool_use 循环, 直到调 final_answer
[2c] chat 路径 (直接回答)               LLM 直接回答, multimodal 注入
   │
   ▼
SSE 事件流 (start / route_intent / tool_call_start / tool_call_result / content_delta / complete)
```

**Router LLM** 行为细节:
- 模糊/泛化问题 (如"看一下") → 返回 `intent=chat` + 反问句 (要求用户明确意图)
- "渲染 XX" 类查询 → `intent=query, query_type=render` (短路直接调 batch_render, 不进 LLM 工具循环, 避免被 style_match 误触发)

---

## 8. 平台集成: 鉴权 + 异步任务轮询

**主动鉴权** ([backend/app/auth/platform_auth.py](file:///d:/CodeProject/家居_检索/asset-matching-agent/backend/app/auth/platform_auth.py)):
- ak/sk HMAC-SHA256 签名 → Bearer Token
- Redis 缓存 + 内存降级, 401 自动重试

**异步任务轮询** ([backend/app/floor_plan/platform_client.py](file:///d:/CodeProject/家居_检索/asset-matching-agent/backend/app/floor_plan/platform_client.py)):
- 平台任务 (layout_recognition / build_scene / render) 都是异步, 提交后拿 `task_id` 轮询
- `poll_task()` 通用轮询函数, max_retries + interval 可配
- 各阶段不同:
  - `build_scene`: max_retries=120, interval=5s (约 10 分钟)
  - `render`: max_retries=60, interval=3s (约 3 分钟)

---

## 9. 数据库模型 (摘要)

[backend/app/database/models.py](file:///d:/CodeProject/家居_检索/asset-matching-agent/backend/app/database/models.py)

| 表 | 用途 |
|---|---|
| `users` | 用户 + bcrypt 密码 + admin 标志 |
| `conversations` | 多用户多会话 (标题/模型配置) |
| `messages` | 消息体 (content + images + steps + references) |
| `tagging_records` | 打标任务溯源 (annotate / sync / db 三态) |
| `floor_plan_sessions` | **核心**: 户型图全链路状态 (见 §1) |

---

## 10. 关键服务

[backend/app/floor_plan/service.py](file:///d:/CodeProject/家居_检索/asset-matching-agent/backend/app/floor_plan/service.py)

- `get_or_create_floor_plan_session()` — 按 (user_id, conversation_id) 取或建
- `update_floor_plan_session(**kwargs)` — 通用更新 (走 `setattr` + 自动 commit)
- `set_layout_recognition_task()` / `set_build_scene_task()` — 写任务状态
- `set_layout_recognition_result()` / `set_build_scene_result()` — 写结果
- `reset_session()` — 重置会话, 清空 `active_focus_json` + `room_assets_map_json` + `latest_render_images` (保留户型图)
- `sync_session_after_scene_rebuild()` — **场景重建后**同步派生缓存 (刷 `room_assets_map` + 同步 `active_focus`, 只删不增)
- `_parse_active_focus()` / `_format_active_focus()` — 解析/格式化 `active_focus_json` 为可读字符串

---

## 11. 目录结构

```
backend/
├── app/
│   ├── main.py                       FastAPI 入口
│   ├── config.py                     pydantic-settings
│   ├── auth/                         ak/sk + JWT
│   ├── users/                        注册/登录
│   ├── tagging/                      VL 打标流水线
│   ├── vector/                       Qdrant 检索/写入
│   ├── chat/
│   │   ├── router.py                 会话 CRUD + SSE
│   │   ├── schemas.py
│   │   ├── service.py
│   │   └── agent/
│   │       ├── engine.py             路由驱动 + 工具循环
│   │       ├── llm.py                LLM 封装
│   │       ├── prompts.py            系统提示 (含 multimodal chat 说明)
│   │       ├── schemas.py
│   │       ├── router.py             轻量意图分类
│   │       └── tools/                工具集
│   │           ├── base.py           BaseTool + ToolRegistry
│   │           ├── floor_plan_tools.py   9 个 LLM 工具 + 2 个内部工具
│   │           ├── batch_render.py      渲染 + 写 latest_render_images
│   │           ├── cat_mapping.py       cat 1:1 映射表
│   │           └── style_match/     ★ 4 阶段搭配流水线
│   │               ├── tool.py          StyleMatchTool 主入口
│   │               ├── stage1/          意图解析 (room+cat joint)
│   │               ├── stage2/          并行检索 (多路召回 + 综合排序)
│   │               ├── stage3/          选优 (v2 规则)
│   │               ├── stage4/          应用替换 (5 步串联)
│   │               └── shared/          跨阶段常量/模型/LLM 客户端
│   ├── floor_plan/                   户型图服务 + 平台 client
│   │   ├── service.py
│   │   ├── platform_client.py
│   │   └── router.py
│   ├── database/
│   │   ├── models.py
│   │   ├── postgres.py               异步引擎 + init_db + 迁移
│   │   └── redis_client.py
│   └── common/
├── .env.example
├── Dockerfile
└── requirements.txt
```

---

## 12. 快速参考

### style_match 跑一次会经过什么

```
StyleMatchTool.execute(style, ...)
   │
   ├─ 加载 room_assets_map + active_focus + 最近 5 条 user 历史
   │
   ├─ Stage 1  (LLM #0, joint resolve, 唯一路径)
   │  └─ prompt 带 room_assets_map + active_focus + 最近 5 条 user 历史
   ├─ ★ 立即 commit active_focus_json  (失败也保留)
   │
   ├─ Stage 2  (并发, 每个 task 多路召回 + 综合排序)
   │  ├─ 对每个 search_tags 维度单独 tag_filter
   │  ├─ 合并去重 → 候选池
   │  ├─ vector_rank 对候选池打分 (不引入新候选)
   │  ├─ 按向量分 + 维度匹配分综合排序
   │  └─ 截断到 MAX_CANDIDATES_PER_ASSET (6)
   │
   ├─ Stage 3  (硬过滤 cat + 取 #1)
   │
   └─ Stage 4  (5 步串联)
      ├─ patch_structural_info  (纯函数)
      ├─ write_layout          (平台 API)
      ├─ submit_build_scene    (poll 异步, 拿 scene_id)
      ├─ refresh_viewports     (3 源 fallback)
      └─ update_session        (写 DB + 触发 sync_session_after_scene_rebuild)
                                └─ 刷 room_assets_map + 同步 active_focus
```

### 替换单个资产的两种方式

```
方式 1: LLM 调 replace_asset (auto_render=True, 默认)
   replace_asset(room_id, new_model_id)
   └─ 内部完成: 替换 → 写布局 → 重建场景 → 同步缓存 → 渲染 3 房 → 写 latest_render_images

方式 2: LLM 多次调 replace_asset (auto_render=False) + 末尾调 build_scene + batch_render
   replace_asset(room_id, new_model_id, auto_render=False)  ×N
   build_scene()      重建一次
   batch_render()    渲染一次
```

### chat 时 LLM 能看到什么

```
chat 路径 (intent=chat)
   │
   ├─ 加载 session.latest_render_images (≤3 张)
   │
   ├─ 插入虚拟 user 消息: text 引导 + image_url[]
   │
   └─ LLM (multimodal) 看到图 + 用户问题
```

历史图片不维护, 每次 batch_render 覆盖式写。

---

## 13. 后续测试开发指引

### 测 Stage 4 (apply_replacements 5 步)

Stage 4 6 个文件完全独立, **不依赖** LLM 工具, **不依赖** batch_render / replace_asset / build_scene, 只调 platform_client 和 update_floor_plan_session。**输入输出签名都保持原状, 改的是 LLM 工具那一层, Stage 4 自身一行没动**。

```python
# 测试模板
from app.chat.agent.tools.style_match.stage4 import apply_replacements

result = await apply_replacements(
    session=mock_session,
    db=mock_db,
    full_structural_info=...,
    rooms_data=...,
    decisions=[AssetDecision(...)],
    # 注入点 (可选, 默认走 platform_client)
    write_layout_fn=mock_write_layout,
    submit_build_fn=mock_submit_build,
    poll_fn=mock_poll,
    get_struct_fn=mock_get_struct,
    update_session_fn=mock_update,
)
```

### 测 style_match 全流程

```python
from app.chat.agent.tools.style_match import StyleMatchTool

tool = StyleMatchTool()
# ★ categories 参数已删, Stage 1 LLM #0 自己从 style + 房间资产抽
result = await tool.execute(
    style="把客厅沙发换成奶油风, 厨房柜子也换了",
    conversation_id="...",
    user_id="...",
    # 可选: 限定目标房间, 不传默认 3 房
    rooms=["livingroom_0", "kitchen_0"],
)
```

### 测 batch_render

```python
from app.chat.agent.tools.batch_render import BatchRenderTool

tool = BatchRenderTool()
result = await tool.execute(
    conversation_id="...",
    user_id="...",
    rooms=["livingroom_0", "bedroom_0"],  # 不传默认 3 房
)
# result["image_urls"] 是写进 latest_render_images 的同一份数据
```

### 测 replace_asset

```python
from app.chat.agent.tools.floor_plan_tools import ReplaceAssetTool

tool = ReplaceAssetTool()

# 完整流程 (auto_render=True)
result = await tool.execute(
    room_id="livingroom_0",
    new_model_id="1234567890",
    old_asset_id="0987654321",  # 可选, 精确匹配
    category="sofa",            # 可选, 模糊匹配
    conversation_id="...",
    user_id="...",
)

# 多次替换后再渲染 (auto_render=False)
result1 = await tool.execute(..., auto_render=False)
result2 = await tool.execute(..., auto_render=False)
# 然后调 build_scene + batch_render
```
