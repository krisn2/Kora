"""In-memory state backends for zero-dependency local dev and unit tests."""

import time
from typing import Any


class MemoryCallSessionStore:
    def __init__(self) -> None:
        self._items: dict[str, tuple[dict[str, Any], float]] = {}

    def _evict_expired(self) -> None:
        now = time.monotonic()
        expired = [k for k, (_, exp) in self._items.items() if exp <= now]
        for k in expired:
            self._items.pop(k, None)

    async def set(self, call_sid: str, session: dict[str, Any], ttl_seconds: int = 3600) -> None:
        self._evict_expired()
        self._items[call_sid] = (dict(session), time.monotonic() + ttl_seconds)

    async def get(self, call_sid: str) -> dict[str, Any] | None:
        self._evict_expired()
        pair = self._items.get(call_sid)
        return dict(pair[0]) if pair else None

    async def update(self, call_sid: str, patch: dict[str, Any]) -> None:
        self._evict_expired()
        pair = self._items.get(call_sid)
        if not pair:
            return
        updated = {**pair[0], **patch}
        self._items[call_sid] = (updated, pair[1])

    async def delete(self, call_sid: str) -> None:
        self._items.pop(call_sid, None)

    async def size(self) -> int:
        self._evict_expired()
        return len(self._items)


class MemoryTtsAudioCache:
    def __init__(self) -> None:
        self._items: dict[str, tuple[bytes, float]] = {}

    async def get(self, key: str) -> bytes | None:
        pair = self._items.get(key)
        if not pair:
            return None
        if pair[1] <= time.monotonic():
            self._items.pop(key, None)
            return None
        return pair[0]

    async def set(self, key: str, audio: bytes, ttl_seconds: int = 86400) -> None:
        if not audio:
            return
        self._items[key] = (audio, time.monotonic() + ttl_seconds)


class MemoryRateLimiter:
    def __init__(self) -> None:
        self._windows: dict[str, tuple[float, int]] = {}

    async def is_rate_limited(self, key: str, window_seconds: int, max_requests: int) -> bool:
        now = time.monotonic()
        entry = self._windows.get(key)
        if not entry or now - entry[0] >= window_seconds:
            self._windows[key] = (now, 1)
            return False
        count = entry[1] + 1
        self._windows[key] = (entry[0], count)
        return count > max_requests


class MemoryOneTimeTokenStore:
    def __init__(self) -> None:
        self._tokens: dict[str, tuple[dict[str, Any], float]] = {}

    async def issue(self, token: str, payload: dict[str, Any], ttl_seconds: int = 120) -> None:
        self._tokens[token] = (dict(payload), time.monotonic() + ttl_seconds)

    async def consume(self, token: str) -> dict[str, Any] | None:
        pair = self._tokens.pop(token, None)
        if not pair or pair[1] <= time.monotonic():
            return None
        return dict(pair[0])
