import logging

import redis.asyncio as redis

from app.config import settings

logger = logging.getLogger(__name__)

redis_client: redis.Redis | None = None
_redis_available: bool = False


async def get_redis() -> redis.Redis | None:
    global redis_client, _redis_available
    if redis_client is not None:
        return redis_client
    try:
        redis_client = redis.from_url(settings.REDIS_URL, decode_responses=True)
        await redis_client.ping()
        _redis_available = True
        return redis_client
    except Exception as e:
        logger.warning(f"Redis 不可用，将使用内存缓存: {e}")
        redis_client = None
        _redis_available = False
        return None


async def close_redis():
    global redis_client
    if redis_client is not None:
        await redis_client.close()
        redis_client = None


def is_redis_available() -> bool:
    return _redis_available
