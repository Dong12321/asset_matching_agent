import os
from pathlib import Path

from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase

from app.config import settings, PROJECT_ROOT

# SQLite 需要确保 data 目录存在
if settings.DB_DRIVER == "sqlite":
    db_dir = Path(PROJECT_ROOT) / "data"
    db_dir.mkdir(parents=True, exist_ok=True)

connect_args = {}
if settings.DB_DRIVER == "sqlite":
    connect_args = {"check_same_thread": False}

engine = create_async_engine(
    settings.db_uri,
    echo=False,
    pool_size=10 if settings.DB_DRIVER == "postgres" else 5,
    max_overflow=20 if settings.DB_DRIVER == "postgres" else 0,
    connect_args=connect_args,
)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


async def get_db():
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()


async def _migrate_table(conn, table_name: str, column_name: str, column_type: str, default: str) -> None:
    """通用迁移：为指定表添加列（如果不存在）"""
    if settings.DB_DRIVER == "sqlite":
        result = await conn.execute(
            __import__('sqlalchemy').text(f"PRAGMA table_info({table_name})")
        )
        columns = [row[1] for row in result]
    else:
        result = await conn.execute(
            __import__('sqlalchemy').text(
                f"SELECT column_name FROM information_schema.columns WHERE table_name='{table_name}'"
            )
        )
        columns = [row[0] for row in result]
    if column_name not in columns:
        await conn.execute(
            __import__('sqlalchemy').text(
                f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_type} DEFAULT {default}"
            )
        )


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # 迁移：messages 表添加 images 列
        await _migrate_table(conn, "messages", "images", "TEXT", "'[]'")
        # 迁移：floor_plan_sessions 表添加可能缺失的列
        await _migrate_table(conn, "floor_plan_sessions", "scene_structural_info", "TEXT", "''")
        await _migrate_table(conn, "floor_plan_sessions", "room_assets_map_json", "TEXT", "''")
        await _migrate_table(conn, "floor_plan_sessions", "active_focus_json", "TEXT", "''")
        await _migrate_table(conn, "floor_plan_sessions", "design_style", "INTEGER", "0")
        # ★ chat 路径用: 最近渲染图 URL 列表 (chat LLM 注入 multimodal)
        await _migrate_table(conn, "floor_plan_sessions", "latest_render_images", "TEXT", "'[]'")
        # A3: 最近一次参考图的结构化理解结果（不存图片本体）
        await _migrate_table(
            conn, "floor_plan_sessions", "reference_image_understanding_json", "TEXT", "'{}'"
        )
