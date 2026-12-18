"""Redis-backed distributed session store, TTS audio cache, rate limiter, and token store."""

import json
import time
from typing import Any, cast

from redis.asyncio import Redis


class RedisCallSessionStore:
    def __init__(self, client: Redis, prefix: str = "kora:session:") -> None:
        self._client = client
        self._prefix = prefix

    def _key(self, call_sid: str) -> str:
        return f"{self._prefix}{call_sid}"

    async def set(self, call_sid: str, session: dict[str, Any], ttl_seconds: int = 3600) -> None:
        payload = {**session, "created_at": session.get("created_at", time.time())}
        await self._client.set(
            self._key(call_sid), json.dumps(payload, default=str), ex=ttl_seconds
        )

    async def get(self, call_sid: str) -> dict[str, Any] | None:
        raw = await self._client.get(self._key(call_sid))
        if not raw:
            return None
        return cast(dict[str, Any], json.loads(raw))

    async def update(self, call_sid: str, patch: dict[str, Any]) -> None:
        key = self._key(call_sid)
        raw = await self._client.get(key)
        if not raw:
            return
        data = json.loads(raw)
        data.update(patch)
        ttl = await self._client.ttl(key)
        ex = ttl if ttl and ttl > 0 else 3600
        await self._client.set(key, json.dumps(data, default=str), ex=ex)

    async def delete(self, call_sid: str) -> None:
        await self._client.delete(self._key(call_sid))

    async def size(self) -> int:
        count = 0
        async for _ in self._client.scan_iter(match=f"{self._prefix}*"):
            count += 1
        return count


class RedisTtsAudioCache:
    def __init__(self, client: Redis, prefix: str = "kora:tts:") -> None:
        self._client = client
        self._prefix = prefix

    async def get(self, key: str) -> bytes | None:
        val = await self._client.get(f"{self._prefix}{key}")
        if val is None:
            return None
        return bytes(val) if isinstance(val, (bytes, bytearray)) else str(val).encode("latin1")

    async def set(self, key: str, audio: bytes, ttl_seconds: int = 86400) -> None:
        if not audio:
            return
        await self._client.set(f"{self._prefix}{key}", audio, ex=ttl_seconds)


_RATE_LIMIT_LUA = """
local current = redis.call("INCR", KEYS[1])
if tonumber(current) == 1 then
    redis.call("EXPIRE", KEYS[1], tonumber(ARGV[1]))
end
return current
"""


class RedisRateLimiter:
    def __init__(self, client: Redis, prefix: str = "kora:rl:") -> None:
        self._client = client
        self._prefix = prefix

    async def is_rate_limited(self, key: str, window_seconds: int, max_requests: int) -> bool:
        bucket = int(time.time() // max(1, window_seconds))
        redis_key = f"{self._prefix}{key}:{bucket}"
        count = await self._client.eval(_RATE_LIMIT_LUA, 1, redis_key, str(max(1, window_seconds)))
        return int(count) > max_requests


class RedisOneTimeTokenStore:
    def __init__(self, client: Redis, prefix: str = "kora:ott:") -> None:
        self._client = client
        self._prefix = prefix

    async def issue(self, token: str, payload: dict[str, Any], ttl_seconds: int = 120) -> None:
        await self._client.set(
            f"{self._prefix}{token}", json.dumps(payload, default=str), ex=ttl_seconds
        )

    async def consume(self, token: str) -> dict[str, Any] | None:
        key = f"{self._prefix}{token}"
        raw = await self._client.getdel(key)
        if not raw:
            return None
        return cast(dict[str, Any], json.loads(raw))

