import os
from pathlib import Path
from secrets import token_urlsafe
from pydantic_settings import BaseSettings


PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    # ===== 应用 =====
    APP_NAME: str = "Asset Matching Agent"
    DEBUG: bool = True
    API_PREFIX: str = "/api/v1"
    LOCAL_DEMO: bool = False
    LOCAL_DEMO_MATERIALS: str = ""
    PUBLIC_BASE_URL: str = ""  # 部署时的公网访问地址，如 https://your-domain.com，留空则使用 request.base_url

    # ===== 数据库 =====
    DB_DRIVER: str = "sqlite"  # sqlite 或 postgres
    DB_USER: str = "asset_admin"
    DB_PASSWORD: str = "asset_admin_123"
    DB_HOST: str = "localhost"
    DB_PORT: int = 5432
    DB_NAME: str = "asset_matching"

    @property
    def postgres_uri(self) -> str:
        return f"postgresql://{self.DB_USER}:{self.DB_PASSWORD}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"

    @property
    def postgres_async_uri(self) -> str:
        return f"postgresql+asyncpg://{self.DB_USER}:{self.DB_PASSWORD}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"

    @property
    def sqlite_uri(self) -> str:
        filename = "local-demo.db" if self.LOCAL_DEMO else "app.db"
        return f"sqlite+aiosqlite:///{PROJECT_ROOT / 'data' / filename}"

    @property
    def db_uri(self) -> str:
        if self.DB_DRIVER == "postgres":
            return self.postgres_async_uri
        return self.sqlite_uri

    # ===== Redis =====
    REDIS_URL: str = "redis://localhost:6379/0"

    # ===== 用户管理 =====
    ALLOW_REGISTER: bool = False
    ADMIN_USERNAME: str = "admin"
    ADMIN_PASSWORD: str = "Ama@2024!Sec"

    # ===== JWT =====
    JWT_SECRET: str = "change-me-to-a-secure-random-string"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_HOURS: int = 24

    # ===== 打标接口固定 Token =====
    TAGGING_API_TOKEN: str = "fixed-tagging-token-change-me"
    TAGGING_RECORD_RETENTION_DAYS: int = 30  # 打标记录保留天数，0=永久保留

    # ===== 资产管理平台（主动鉴权）=====
    PLATFORM_AK: str = ""
    PLATFORM_SK: str = ""
    PLATFORM_BASE_URL: str = "https://mh-admin.x-era.com"
    PLATFORM_API_BASE_URL: str = "https://mh-algorithm-api.test.x-era.com"

    # ===== VL 模型 =====
    VL_API_KEY: str = ""
    VL_BASE_URL: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    VL_MODEL: str = "qwen3-vl-plus"

    # ===== LLM =====
    SILICON_API_KEY: str = ""
    SILICON_BASE_URL: str = "https://api.siliconflow.cn/v1"
    LLM_MODEL: str = "Qwen/Qwen2.5-32B-Instruct"
    LLM_TEMPERATURE: float = 0.6
    LLM_MAX_TOKENS: int = 4096

    # ===== Embedding & Rerank =====
    EMBEDDING_MODEL: str = "text-embedding-v4"
    EMBEDDING_API_KEY: str = ""  # 留空则复用 VL_API_KEY
    EMBEDDING_BASE_URL: str = ""  # 留空则复用 VL_BASE_URL
    RERANKER_MODEL: str = ""

    # ===== Qdrant =====
    QDRANT_HOST: str = "localhost"
    QDRANT_PORT: int = 6333
    QDRANT_API_KEY: str = ""
    QDRANT_COLLECTION: str = "assets"
    QDRANT_SEARCH_COLLECTION: str = "assets_payload"

    # ===== 模型调用 =====
    MODEL_API_RETRIES: int = 3
    MODEL_API_TIMEOUT: int = 60
    MODEL_API_MAX_CONCURRENCY: int = 3
    MODEL_API_RETRY_BASE_DELAY: float = 0.5

    # ===== style_match 工具 =====
    STYLE_MATCH_ROOM_COORDINATION: bool = False  # Stage 3 是否启用房间级搭配

    # ===== 文件上传 =====
    UPLOAD_DIR: str = str(PROJECT_ROOT / "uploads")
    MAX_UPLOAD_SIZE_MB: int = 20

    class Config:
        env_file = PROJECT_ROOT / ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"


if os.getenv("AMA_LOCAL_DEMO") == "1":
    settings = Settings(
        _env_file=PROJECT_ROOT / ".local-demo.env",
        LOCAL_DEMO=True,
        DB_DRIVER="sqlite",
        PUBLIC_BASE_URL="",
        ADMIN_USERNAME="admin",
        ADMIN_PASSWORD="1234",
        JWT_SECRET=token_urlsafe(32),
        UPLOAD_DIR=str(PROJECT_ROOT / "data" / "local-demo" / "uploads"),
    )
else:
    settings = Settings()
