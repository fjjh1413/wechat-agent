from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import RLock
from typing import Protocol


class WeChatTokenCache(Protocol):
    def get(
        self,
        cache_key: str,
        *,
        min_ttl_seconds: int = 0,
        now: datetime | None = None,
    ) -> str | None: ...

    def set(
        self,
        cache_key: str,
        access_token: str,
        *,
        expires_in_seconds: int,
        now: datetime | None = None,
    ) -> None: ...

    def invalidate(self, cache_key: str) -> None: ...


@dataclass(frozen=True)
class CachedWeChatToken:
    access_token: str
    expires_at: datetime


class InMemoryWeChatTokenCache:
    def __init__(self) -> None:
        self._lock = RLock()
        self._tokens: dict[str, CachedWeChatToken] = {}

    def get(
        self,
        cache_key: str,
        *,
        min_ttl_seconds: int = 0,
        now: datetime | None = None,
    ) -> str | None:
        current_time = _utc_now(now)
        min_ttl = timedelta(seconds=max(min_ttl_seconds, 0))
        with self._lock:
            cached = self._tokens.get(cache_key)
            if cached is None:
                return None
            if cached.expires_at <= current_time + min_ttl:
                self._tokens.pop(cache_key, None)
                return None
            return cached.access_token

    def set(
        self,
        cache_key: str,
        access_token: str,
        *,
        expires_in_seconds: int,
        now: datetime | None = None,
    ) -> None:
        current_time = _utc_now(now)
        expires_in = timedelta(seconds=max(expires_in_seconds, 0))
        with self._lock:
            self._tokens[cache_key] = CachedWeChatToken(
                access_token=access_token,
                expires_at=current_time + expires_in,
            )

    def invalidate(self, cache_key: str) -> None:
        with self._lock:
            self._tokens.pop(cache_key, None)


def _utc_now(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(UTC)
    if now.tzinfo is None:
        return now.replace(tzinfo=UTC)
    return now.astimezone(UTC)
