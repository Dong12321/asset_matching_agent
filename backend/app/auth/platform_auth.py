import hashlib
import hmac
import logging
import threading
import time
from typing import Any

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


class PlatformTokenManager:
    """资产管理平台 Token 管理器：ak/sk 登录 + 自动刷新
    优先用 Redis 缓存，Redis 不可用时降级为内存缓存
    """

    def __init__(self) -> None:
        self._memory_token: str | None = None
        self._memory_expires_at: float = 0
        self._lock = threading.Lock()

    def _generate_signature(self, ak: str, sk: str, timestamp: str) -> str:
        content = f"{ak},{timestamp}"
        hmac_obj = hmac.new(sk.encode(), content.encode(), hashlib.sha256)
        return hmac_obj.hexdigest().lower()

    async def get_token(self) -> str:
        # 先尝试 Redis
        try:
            from app.database.redis_client import get_redis
            r = await get_redis()
            if r is not None:
                cached = await r.get("platform:token")
                if cached:
                    expires_str = await r.get("platform:token_expires_at")
                    if expires_str and time.time() < float(expires_str) - 300:
                        return cached
                return await self._fetch_and_cache_redis(r)
        except Exception:
            pass

        # 降级到内存缓存
        with self._lock:
            now = time.time()
            if self._memory_token and now < self._memory_expires_at - 300:
                return self._memory_token
            return await self._fetch_and_cache_memory()

    async def _fetch_and_cache_redis(self, r) -> str:
        token, expires_in = await self._do_login()
        expires_at = time.time() + expires_in
        pipe = r.pipeline()
        pipe.set("platform:token", token)
        pipe.set("platform:token_expires_at", str(expires_at))
        pipe.expire("platform:token", expires_in)
        pipe.expire("platform:token_expires_at", expires_in)
        await pipe.execute()
        return token

    async def _fetch_and_cache_memory(self) -> str:
        token, expires_in = await self._do_login()
        self._memory_token = token
        self._memory_expires_at = time.time() + expires_in
        return token

    async def _do_login(self) -> tuple[str, int]:
        ak = settings.PLATFORM_AK
        sk = settings.PLATFORM_SK
        base_url = settings.PLATFORM_BASE_URL

        if not ak or not sk:
            raise ValueError("PLATFORM_AK 和 PLATFORM_SK 未配置")

        timestamp = str(int(time.time()))
        signature = self._generate_signature(ak, sk, timestamp)

        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(
                f"{base_url}/api/auth/akLogin",
                json={"ak": ak, "timestamp": timestamp, "signature": signature},
            )
            resp.raise_for_status()
            data = resp.json()

        if data.get("code") != 200:
            raise RuntimeError(f"登录失败: {data.get('message')}")

        result = data.get("data", {})
        token = result.get("token")
        if not token:
            raise RuntimeError("登录响应中未包含 token")

        expire_at_str = result.get("expireAt")
        if expire_at_str:
            from datetime import datetime, timezone
            expire_at = datetime.fromisoformat(expire_at_str.replace("Z", "+00:00"))
            expires_in = max(60, int((expire_at - datetime.now(timezone.utc)).total_seconds()))
        else:
            expires_in = result.get("expires_in", 1800)

        logger.info(f"[TokenManager] Token 获取成功，有效期: {expires_in}秒")
        return token, expires_in

    async def invalidate(self) -> None:
        try:
            from app.database.redis_client import get_redis
            r = await get_redis()
            if r is not None:
                await r.delete("platform:token", "platform:token_expires_at")
        except Exception:
            pass
        with self._lock:
            self._memory_token = None
            self._memory_expires_at = 0


platform_token_manager = PlatformTokenManager()
