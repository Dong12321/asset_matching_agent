from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.database.postgres import init_db
from app.database.redis_client import close_redis
from app.users.router import router as users_router
from app.chat.router import router as chat_router
from app.tagging.router import router as tagging_router
from app.vector.router import router as vector_router
from app.floor_plan.router import router as floor_plan_router
import os
import logging

# 确保应用日志输出到 uvicorn
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
# 让 app.chat.agent 子模块的日志也输出
logging.getLogger("app.chat.agent").setLevel(logging.DEBUG)

logger = logging.getLogger(__name__)

app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description="家居资产搭配系统 - 打标/搭配/会话/户型图",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(users_router, prefix=settings.API_PREFIX)
app.include_router(chat_router, prefix=settings.API_PREFIX)
if not settings.LOCAL_DEMO:
    app.include_router(tagging_router, prefix=settings.API_PREFIX)
app.include_router(vector_router, prefix=settings.API_PREFIX)
app.include_router(floor_plan_router, prefix=settings.API_PREFIX)
if settings.LOCAL_DEMO:
    from app.local_demo import install_demo, router as demo_router

    install_demo()
    app.include_router(demo_router, prefix=settings.API_PREFIX)


@app.on_event("startup")
async def startup():
    await init_db()
    os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
    await _ensure_admin()
    # 启动打标 Worker
    if not settings.LOCAL_DEMO:
        from app.tagging.service import start_workers
        await start_workers()


async def _ensure_admin():
    """启动时确保管理员账号存在"""
    from app.database.postgres import AsyncSessionLocal
    from app.users.service import create_user
    from app.auth.local_auth import hash_password, verify_password
    from sqlalchemy import select
    from app.database.models import User

    async with AsyncSessionLocal() as db:
        if settings.LOCAL_DEMO:
            admin = await db.scalar(select(User).where(User.username == settings.ADMIN_USERNAME))
            if admin:
                if admin.is_admin and not verify_password(settings.ADMIN_PASSWORD, admin.password_hash):
                    admin.password_hash = hash_password(settings.ADMIN_PASSWORD)
                    await db.commit()
                return
        else:
            admin = await db.scalar(select(User).where(User.is_admin == True))
        if not admin:
            try:
                admin = await create_user(db, settings.ADMIN_USERNAME, settings.ADMIN_PASSWORD, is_admin=True)
                logger.info(f"[Startup] 管理员账号已创建: {admin.username}")
            except ValueError:
                logger.info("[Startup] 管理员账号已存在，跳过创建")


@app.on_event("shutdown")
async def shutdown():
    from app.tagging.service import stop_workers
    await stop_workers()
    await close_redis()


@app.get("/health")
async def health_check():
    return {"status": "ok", "version": "1.0.0"}
