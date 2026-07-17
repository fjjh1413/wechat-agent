from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from hashlib import sha256
from time import monotonic

from fastapi import Request, Response
from fastapi.responses import JSONResponse

from wechat_agent.api.security import API_KEY_HEADER_NAME

_DEFAULT_EXEMPT_PATHS = frozenset({"/health"})
_SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; "
        "base-uri 'self'; "
        "object-src 'none'; "
        "frame-ancestors 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


async def security_headers_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    response = await call_next(request)
    for header, value in _SECURITY_HEADERS.items():
        response.headers.setdefault(header, value)
    if getattr(request.app.state, "security_hsts_enabled", False):
        response.headers.setdefault(
            "Strict-Transport-Security",
            "max-age=31536000; includeSubDomains",
        )
    return response


@dataclass
class RateLimitBucket:
    reset_at: float
    count: int = 0


class InMemoryRateLimiter:
    def __init__(
        self,
        *,
        requests: int,
        window_seconds: int,
        exempt_paths: frozenset[str] = _DEFAULT_EXEMPT_PATHS,
    ) -> None:
        self.requests = requests
        self.window_seconds = window_seconds
        self.exempt_paths = exempt_paths
        self._buckets: dict[str, RateLimitBucket] = {}

    async def middleware(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        if request.url.path in self.exempt_paths:
            return await call_next(request)

        now = monotonic()
        self._prune_expired(now)
        bucket_key = self._bucket_key(request)
        bucket = self._buckets.get(bucket_key)
        if bucket is None or bucket.reset_at <= now:
            bucket = RateLimitBucket(reset_at=now + self.window_seconds)
            self._buckets[bucket_key] = bucket

        if bucket.count >= self.requests:
            retry_after = max(1, round(bucket.reset_at - now))
            return JSONResponse(
                status_code=429,
                content={"detail": "Rate limit exceeded"},
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(self.requests),
                    "X-RateLimit-Remaining": "0",
                    "X-RateLimit-Reset": str(retry_after),
                },
            )

        bucket.count += 1
        response = await call_next(request)
        remaining = max(0, self.requests - bucket.count)
        reset_after = max(0, round(bucket.reset_at - now))
        response.headers["X-RateLimit-Limit"] = str(self.requests)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        response.headers["X-RateLimit-Reset"] = str(reset_after)
        return response

    def _bucket_key(self, request: Request) -> str:
        api_key = request.headers.get(API_KEY_HEADER_NAME)
        if api_key:
            return "api-key:" + sha256(api_key.encode()).hexdigest()[:16]
        forwarded_for = request.headers.get("x-forwarded-for")
        if forwarded_for:
            return "ip:" + forwarded_for.split(",", maxsplit=1)[0].strip()
        client = request.client.host if request.client else "unknown"
        return f"ip:{client}"

    def _prune_expired(self, now: float) -> None:
        expired_keys = [key for key, bucket in self._buckets.items() if bucket.reset_at <= now]
        for key in expired_keys:
            del self._buckets[key]
