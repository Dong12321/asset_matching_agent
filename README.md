# 家居资产搭配系统 (Asset Matching Agent)

家居资产智能化平台，集成资产打标、向量检索、智能搭配与对话式交互，提供从图片标注到空间搭配的全链路能力。

[家具检索实战记录](backend/furniture_bge/README.md) · 用 BGE 做中文检索微调，查看资产补齐、训练过程和退步案例。

[家具意图识别实验](backend/furniture_sft/README.md) · 在本机微调 Qwen，区分查看与修改，检查模型能否保留房间和材质要求。

## 系统架构

```
┌──────────────────────────────────────────────────────────────────┐
│                        Docker Compose                            │
│                                                                  │
│  ┌──────────────────────┐  ┌───────────────┐  ┌──────────────┐ │
│  │     Backend          │  │   Qdrant      │  │   Redis      │ │
│  │   FastAPI :8080      │←→│   向量库 :6333│  │   缓存 :6379 │ │
│  └──────────┬───────────┘  └───────────────┘  └──────────────┘ │
│             │                                                    │
│  ┌──────────┴───────────┐                                       │
│  │   PostgreSQL         │                                       │
│  │   用户/会话/任务 :5432│                                       │
│  └──────────────────────┘                                       │
└──────────────────────────────────────────────────────────────────┘
             │
             │ 主动调用（ak/sk 鉴权）
             ↓
   ┌────────────────────┐
   │  资产管理平台       │
   │  (外部系统)         │
   └────────────────────┘
```

## 核心模块

### 1. 鉴权系统

| 场景 | 方式 | 说明 |
|------|------|------|
| 主动调用资产管理平台 | ak/sk → Bearer Token | HMAC-SHA256 签名，自动刷新，Redis 缓存 + 内存降级，401 自动重试 |
| 打标接口（被动） | 固定 Bearer Token | 环境变量 `TAGGING_API_TOKEN` 配置，供外部平台调用 |
| 用户会话 | JWT | 用户登录签发，支持多用户隔离 |

**主动鉴权流程：**

```
业务请求 → get_token() → Redis 有缓存? → 是 → 直接使用
                                     → 否 → ak/sk HMAC-SHA256 签名 → /api/auth/akLogin → 缓存 (TTL = 有效期 - 5min)
         → 发送请求 → 401? → invalidate() + 自动重试
```

Redis 不可用时自动降级为内存缓存，确保本地开发无需 Redis 也能运行。

### 2. 打标模块

接收资产管理平台发起的批量打标请求，自动完成标注并回写结果。

**接口：** `POST /api/v1/tagging/batch`

```json
// 请求
{
  "modelIDList": ["283983938", "283983939"]
}

// 响应（立即返回）
{
  "code": 200,
  "data": {
    "task_id": "tag_20260604_abc123",
    "status": "processing",
    "total": 2
  }
}
```

**内部编排流程：**

```
接收 modelIDList → 创建异步任务 → 立即返回 task_id
        ↓ (后台逐条处理)
1. ak/sk 鉴权获取 Token
2. 调用 /api/model/detail 获取模型详情 + 图片 URL
3. 下载图片 → 图片预处理（缩放/压缩）
4. VL 模型打标（qwen3-vl-plus）→ 结构化标签 + Dense_Caption
5. 层级结构 → 扁平 cutomizedParamList 转换
6. 调用 /api/model/batch/updateParam 回写对方平台
7. 写入本地 Qdrant 向量库（Dense_Caption → Embedding → upsert）
```

**查询接口：** `GET /api/v1/tagging/task/{task_id}`

### 3. 用户管理

简洁的用户体系，支持注册/登录/管理员角色。

| 接口 | 方法 | 说明 |
|------|------|------|
| `/api/v1/users/register` | POST | 注册 |
| `/api/v1/users/login` | POST | 登录 → 返回 JWT |
| `/api/v1/users/me` | GET | 当前用户信息（需 JWT） |

密码使用 bcrypt 哈希存储。

### 4. 向量检索模块

基于 Qdrant 的资产向量检索，支持打标结果入库和语义搜索。

| 接口 | 方法 | 说明 |
|------|------|------|
| `/api/v1/vector/search` | POST | 语义搜索资产 |
| `/api/v1/vector/upsert` | POST | 写入/更新资产向量 |

**检索链路：** 查询文本 → Embedding 向量化 → Qdrant COSINE 检索 → 返回匹配结果

### 5. 会话模块

对话式交互界面，支持 Agent 工具调用、SSE 流式输出、图片上传。

| 接口 | 方法 | 说明 |
|------|------|------|
| `/api/v1/chat/conversations` | POST | 创建会话 |
| `/api/v1/chat/conversations` | GET | 列出会话 |
| `/api/v1/chat/conversations/{id}` | DELETE | 删除会话 |
| `/api/v1/chat/conversations/{id}/messages` | POST | 发送消息（SSE 流式） |
| `/api/v1/chat/models` | GET | 可用模型列表 |
| `/api/v1/chat/models/config` | PUT | 切换模型配置 |

Agent 引擎支持多轮工具调用循环与流式输出，工具集预留扩展位。

## 项目结构

```
asset_matching_agent/
├── backend/
│   ├── app/
│   │   ├── __init__.py
│   │   ├── main.py                    # FastAPI 入口，路由注册，生命周期
│   │   ├── config.py                  # pydantic-settings 配置
│   │   ├── auth/                      # 鉴权
│   │   │   ├── platform_auth.py       # 主动鉴权：ak/sk → Token 自动刷新
│   │   │   ├── local_auth.py          # 被动鉴权：固定Token + JWT
│   │   │   └── dependencies.py        # FastAPI Depends 注入
│   │   ├── users/                     # 用户管理
│   │   │   ├── router.py              # 注册/登录/个人信息
│   │   │   ├── schemas.py
│   │   │   └── service.py
│   │   ├── tagging/                   # 打标模块
│   │   │   ├── router.py              # 批量打标 + 任务状态查询
│   │   │   ├── schemas.py
│   │   │   ├── service.py             # 编排：获取详情→打标→回写→入库
│   │   │   ├── annotation_engine.py   # VL 模型调用与 Prompt
│   │   │   ├── platform_client.py     # 调用资产管理平台 API
│   │   │   └── result_converter.py    # 层级标签 → 扁平 KeyValue
│   │   ├── chat/                      # 会话模块
│   │   │   ├── router.py              # 会话 CRUD + 消息 SSE
│   │   │   ├── schemas.py
│   │   │   ├── service.py
│   │   │   └── agent/
│   │   │       ├── engine.py          # Agent 循环（思考→工具→输出）
│   │   │       ├── llm.py             # LLM 调用封装
│   │   │       ├── prompts.py         # 系统提示词
│   │   │       ├── schemas.py
│   │   │       └── tools/             # 工具集（预留扩展）
│   │   │           └── base.py
│   │   ├── vector/                    # 向量检索
│   │   │   ├── router.py              # 搜索 + 写入接口
│   │   │   ├── service.py             # Embedding 生成 + 检索逻辑
│   │   │   └── store.py               # Qdrant 客户端封装
│   │   ├── database/                  # 数据层
│   │   │   ├── models.py              # SQLAlchemy ORM 模型
│   │   │   ├── postgres.py            # 异步引擎（支持 PostgreSQL/SQLite）
│   │   │   └── redis_client.py        # Redis 连接 + 可用性检测
│   │   └── common/
│   │       └── response.py            # 统一响应格式
│   ├── .env.example                   # 环境变量模板
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/                          # React + TypeScript + Vite
│   ├── src/
│   │   ├── api/
│   │   │   └── index.ts               # API 层（auth/chat/tagging/vector）
│   │   ├── stores/
│   │   │   ├── authStore.ts           # 用户鉴权状态
│   │   │   ├── chatStore.ts           # 会话 + SSE 流式状态
│   │   │   └── modelStore.ts          # 模型配置状态
│   │   ├── pages/
│   │   │   ├── LoginPage.tsx          # 登录/注册
│   │   │   └── ChatPage.tsx           # 主聊天界面
│   │   ├── components/
│   │   │   ├── Sidebar.tsx            # 侧边栏（会话列表 + 用户信息）
│   │   │   ├── ChatArea.tsx           # 聊天区域
│   │   │   ├── ChatInput.tsx          # 输入框 + 图片上传
│   │   │   ├── ChatMessage.tsx        # 消息渲染（Markdown + 步骤）
│   │   │   ├── StreamingIndicator.tsx # 流式输出指示器
│   │   │   └── ModelConfigPanel.tsx   # 模型配置面板
│   │   ├── App.tsx                    # 路由 + 路由守卫
│   │   ├── main.tsx                   # 入口
│   │   └── index.css                  # 全局样式 + Tailwind
│   ├── Dockerfile                     # 多阶段构建 → Nginx
│   ├── nginx.conf                     # SPA 回退 + API 反代 + SSE
│   ├── vite.config.ts
│   ├── tailwind.config.js
│   ├── tsconfig.json
│   └── package.json
├── docker-compose.yml                 # 全栈编排
├── .gitignore
└── README.md
```

## 快速开始

### 环境要求

- Python 3.11+
- Docker & Docker Compose（生产部署）

### 配置

```bash
cp backend/.env.example backend/.env
# 编辑 .env 填入实际配置
```

**核心环境变量：**

```env
# ===== 数据库 =====
DB_DRIVER=sqlite              # 本地开发用 sqlite，Docker 部署用 postgres
DB_USER=asset_admin
DB_PASSWORD=asset_admin_123
DB_HOST=localhost
DB_PORT=5432
DB_NAME=asset_matching

# ===== Redis =====
REDIS_URL=redis://localhost:6379/0

# ===== 用户管理 =====
ALLOW_REGISTER=false          # 是否开放注册，默认关闭
ADMIN_USERNAME=admin          # 管理员用户名
ADMIN_PASSWORD=Ama@2024!Sec      # 管理员密码（首次启动自动创建，请及时修改）

# ===== JWT =====
JWT_SECRET=change-me-to-a-secure-random-string
JWT_EXPIRE_HOURS=24

# ===== 打标接口固定 Token =====
TAGGING_API_TOKEN=fixed-tagging-token-change-me

# ===== 资产管理平台（主动鉴权）=====
PLATFORM_AK=your_access_key
PLATFORM_SK=your_secret_key
PLATFORM_BASE_URL=https://mh-admin.x-era.com

# ===== VL 模型 =====
VL_API_KEY=your_dashscope_api_key
VL_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
VL_MODEL=qwen3-vl-plus

# ===== LLM =====
SILICON_API_KEY=your_siliconflow_api_key
SILICON_BASE_URL=https://api.siliconflow.cn/v1
LLM_MODEL=Qwen/Qwen2.5-32B-Instruct

# ===== Embedding =====
EMBEDDING_MODEL=BAAI/bge-large-zh-v1.5

# ===== Qdrant =====
QDRANT_HOST=localhost
QDRANT_PORT=6333
QDRANT_COLLECTION=assets
```

### 本地开发

```bash
cd backend
python -m venv venv
venv\Scripts\activate        # Windows
# source venv/bin/activate   # Linux/macOS
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8080
```

本地开发默认使用 SQLite，无需 PostgreSQL/Redis/Qdrant 也能启动。Redis 不可用时自动降级为内存缓存。

**默认管理员账号：** `admin` / `Ama@2024!Sec`（首次启动自动创建，可在 `.env` 中通过 `ADMIN_USERNAME` / `ADMIN_PASSWORD` 修改）

**注册功能默认关闭**，如需开放请在 `.env` 中设置 `ALLOW_REGISTER=true`。

### Docker 部署

```bash
# 构建并启动所有服务
docker compose up -d --build

# 查看日志
docker compose logs -f backend

# 停止
docker compose down
```

Docker 部署使用 PostgreSQL + Redis + Qdrant，通过 `docker-compose.yml` 编排。

## 外部接口对接

### 资产管理平台接口

| 接口 | 路径 | 用途 |
|------|------|------|
| ak/sk 登录 | `POST /api/auth/akLogin` | 获取 Bearer Token |
| 获取模型详情 | `POST /api/model/detail` | 获取图片 URL、渲染图、已有标签 |
| 批量更新参数 | `POST /api/model/batch/updateParam` | 回写打标结果 |

### 打标结果字段映射

| 打标输出路径 | 回写字段 (paramName) |
|-------------|---------------------|
| Asset_Class | Asset_Class |
| Global_Attributes.Color_Pattern.Tone_Level | Tone_Level |
| Global_Attributes.Color_Pattern.Hue_category_dominant | Hue_category_dominant |
| Global_Attributes.Color_Pattern.Surface_Pattern | Surface_Pattern |
| Global_Attributes.Material_Tactility.Mat_category_dominant | Mat_category_dominant |
| Global_Attributes.Material_Tactility.Mat_Tactility | Mat_Tactility |
| Global_Attributes.Material_Tactility.Complexity | Complexity |
| Category_Specific_Features.* | 对应字段名 |
| Dense_Caption | Dense_Caption |

## 技术栈

| 层级 | 技术 |
|------|------|
| 后端框架 | FastAPI + Uvicorn |
| 数据库 | PostgreSQL 16 / SQLite（本地） + SQLAlchemy async |
| 缓存 | Redis 7（可选，降级为内存缓存） |
| 向量库 | Qdrant |
| VL 模型 | qwen3-vl-plus (DashScope) |
| LLM | Qwen2.5-32B-Instruct (SiliconFlow) |
| Embedding | BAAI/bge-large-zh-v1.5 |
| 容器化 | Docker + Docker Compose |
