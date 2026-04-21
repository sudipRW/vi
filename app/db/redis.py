from typing import Optional
import redis.asyncio as aioredis
from app.core.config import settings

redis_client: aioredis.Redis = aioredis.from_url(
    settings.REDIS_URL, encoding="utf-8", decode_responses=True
)

async def cache_get(key: str) -> Optional[str]:
    return await redis_client.get(key)

async def cache_set(key: str, value: str, ttl: int = 120) -> None:
    await redis_client.set(key, value, ex=ttl)

async def incr_with_expiry(key: str, window: int) -> int:
    pipe = redis_client.pipeline()
    pipe.incr(key)
    pipe.expire(key, window)
    results = await pipe.execute()
    return results[0]
