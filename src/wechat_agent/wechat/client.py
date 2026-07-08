import asyncio
import mimetypes
from collections.abc import Awaitable, Callable, Sequence
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

import httpx

from wechat_agent.domain import WeChatDraftArticle
from wechat_agent.wechat.payloads import build_draft_payload, build_publish_payload
from wechat_agent.wechat.token_cache import WeChatTokenCache


class AsyncHTTPClient(Protocol):
    async def get(self, url: str, **kwargs: Any) -> httpx.Response: ...

    async def post(self, url: str, **kwargs: Any) -> httpx.Response: ...


class WeChatErrorCategory(StrEnum):
    TOKEN_EXPIRED = "token_expired"
    RATE_LIMITED = "rate_limited"
    PERMISSION = "permission"
    CONTENT_RISK = "content_risk"
    INVALID_REQUEST = "invalid_request"
    SERVER = "server"
    UNKNOWN = "unknown"


class WeChatAPIError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        errcode: int | None = None,
        payload: dict[str, Any] | None = None,
        category: WeChatErrorCategory = WeChatErrorCategory.UNKNOWN,
        retriable: bool = False,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.errcode = errcode
        self.payload = payload or {}
        self.category = category
        self.retriable = retriable
        self.status_code = status_code


_TOKEN_EXPIRED_ERRCODES = {40001, 40014, 42001}
_RATE_LIMIT_ERRCODES = {45009, 45011, 45047}
_PERMISSION_ERRCODES = {40164, 48001, 48002, 48004, 89503}
_CONTENT_RISK_ERRCODES = {87014}
_SERVER_ERRCODES = {-1}
_RETRIABLE_CATEGORIES = {
    WeChatErrorCategory.TOKEN_EXPIRED,
    WeChatErrorCategory.RATE_LIMITED,
    WeChatErrorCategory.SERVER,
}

RequestFactory = Callable[[], Awaitable[httpx.Response]]
TokenRequestFactory = Callable[[str], Awaitable[httpx.Response]]


class WeChatClient:
    def __init__(
        self,
        *,
        app_id: str,
        app_secret: str,
        base_url: str = "https://api.weixin.qq.com",
        timeout: float = 10.0,
        http_client: AsyncHTTPClient | None = None,
        token_cache: WeChatTokenCache | None = None,
        token_refresh_margin_seconds: int = 300,
        max_retries: int = 2,
        retry_backoff_seconds: float = 0.25,
    ) -> None:
        self.app_id = app_id
        self.app_secret = app_secret
        self.base_url = base_url.rstrip("/")
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(timeout=timeout)
        self._token_cache = token_cache
        self._token_refresh_margin_seconds = max(token_refresh_margin_seconds, 0)
        self._max_retries = max(max_retries, 0)
        self._retry_backoff_seconds = max(retry_backoff_seconds, 0)

    async def aclose(self) -> None:
        if self._owns_client and hasattr(self._client, "aclose"):
            await self._client.aclose()

    async def __aenter__(self) -> "WeChatClient":
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.aclose()

    async def get_access_token(self, *, force_refresh: bool = False) -> str:
        if not force_refresh:
            cached_token = self._get_cached_access_token()
            if cached_token is not None:
                return cached_token

        data = await self._request_with_retries(
            lambda: self._client.get(
                self._url("/cgi-bin/token"),
                params={
                    "grant_type": "client_credential",
                    "appid": self.app_id,
                    "secret": self.app_secret,
                },
            )
        )
        token = data.get("access_token")
        if not token:
            raise WeChatAPIError("WeChat token response did not include access_token", payload=data)
        access_token = str(token)
        if self._token_cache is not None:
            self._token_cache.set(
                self._access_token_cache_key(),
                access_token,
                expires_in_seconds=_parse_expires_in_seconds(data),
            )
        return access_token

    async def upload_article_image(self, access_token: str, image_path: Path) -> str:
        async def request(token: str) -> httpx.Response:
            with image_path.open("rb") as media:
                return await self._client.post(
                    self._url("/cgi-bin/media/uploadimg"),
                    params={"access_token": token},
                    files={"media": (image_path.name, media, _guess_media_type(image_path))},
                )

        data = await self._request_with_access_token_retries(access_token, request)
        url = data.get("url")
        if not url:
            raise WeChatAPIError("WeChat image upload response did not include url", payload=data)
        return str(url)

    async def upload_cover_thumb(self, access_token: str, image_path: Path) -> str:
        return await self._add_permanent_material(
            access_token=access_token,
            image_path=image_path,
            media_type="thumb",
        )

    async def add_permanent_image(self, access_token: str, image_path: Path) -> str:
        return await self._add_permanent_material(
            access_token=access_token,
            image_path=image_path,
            media_type="image",
        )

    async def _add_permanent_material(
        self,
        *,
        access_token: str,
        image_path: Path,
        media_type: str,
    ) -> str:
        async def request(token: str) -> httpx.Response:
            with image_path.open("rb") as media:
                return await self._client.post(
                    self._url("/cgi-bin/material/add_material"),
                    params={"access_token": token, "type": media_type},
                    files={"media": (image_path.name, media, _guess_media_type(image_path))},
                )

        data = await self._request_with_access_token_retries(access_token, request)
        media_id = data.get("media_id")
        if not media_id:
            raise WeChatAPIError("WeChat material response did not include media_id", payload=data)
        return str(media_id)

    async def add_draft(self, access_token: str, articles: Sequence[WeChatDraftArticle]) -> str:
        data = await self._request_with_access_token_retries(
            access_token,
            lambda token: self._client.post(
                self._url("/cgi-bin/draft/add"),
                params={"access_token": token},
                json=build_draft_payload(articles),
            ),
        )
        media_id = data.get("media_id")
        if not media_id:
            raise WeChatAPIError("WeChat draft response did not include media_id", payload=data)
        return str(media_id)

    async def publish_draft(self, access_token: str, media_id: str) -> str:
        data = await self._request_with_access_token_retries(
            access_token,
            lambda token: self._client.post(
                self._url("/cgi-bin/freepublish/submit"),
                params={"access_token": token},
                json=build_publish_payload(media_id),
            ),
        )
        publish_id = data.get("publish_id")
        if not publish_id:
            raise WeChatAPIError("WeChat publish response did not include publish_id", payload=data)
        return str(publish_id)

    async def get_publish_status(self, access_token: str, publish_id: str) -> dict[str, Any]:
        return await self._request_with_access_token_retries(
            access_token,
            lambda token: self._client.post(
                self._url("/cgi-bin/freepublish/get"),
                params={"access_token": token},
                json={"publish_id": publish_id},
            ),
        )

    async def _request_with_retries(self, request_factory: RequestFactory) -> dict[str, Any]:
        for attempt in range(self._max_retries + 1):
            try:
                response = await request_factory()
                return self._parse_response(response)
            except WeChatAPIError as exc:
                if not self._should_retry(exc, attempt):
                    raise
                await self._sleep_before_retry(attempt)
            except httpx.TransportError as exc:
                if attempt >= self._max_retries:
                    raise WeChatAPIError(
                        "WeChat HTTP transport failed",
                        payload={"error": str(exc)},
                        category=WeChatErrorCategory.SERVER,
                        retriable=True,
                    ) from exc
                await self._sleep_before_retry(attempt)
        raise RuntimeError("unreachable retry state")

    async def _request_with_access_token_retries(
        self,
        access_token: str,
        request_factory: TokenRequestFactory,
    ) -> dict[str, Any]:
        current_token = access_token
        for attempt in range(self._max_retries + 1):
            try:
                response = await request_factory(current_token)
                return self._parse_response(response)
            except WeChatAPIError as exc:
                if not self._should_retry(exc, attempt):
                    raise
                if exc.category == WeChatErrorCategory.TOKEN_EXPIRED:
                    current_token = await self._access_token_for_retry(current_token)
                await self._sleep_before_retry(attempt)
            except httpx.TransportError as exc:
                if attempt >= self._max_retries:
                    raise WeChatAPIError(
                        "WeChat HTTP transport failed",
                        payload={"error": str(exc)},
                        category=WeChatErrorCategory.SERVER,
                        retriable=True,
                    ) from exc
                await self._sleep_before_retry(attempt)
        raise RuntimeError("unreachable retry state")

    async def _access_token_for_retry(self, expired_token: str) -> str:
        cached_token = self._get_cached_access_token()
        if cached_token is not None and cached_token != expired_token:
            return cached_token
        if self._token_cache is not None:
            self._token_cache.invalidate(self._access_token_cache_key())
        return await self.get_access_token(force_refresh=True)

    async def _sleep_before_retry(self, attempt: int) -> None:
        if self._retry_backoff_seconds <= 0:
            return
        await asyncio.sleep(self._retry_backoff_seconds * (2**attempt))

    def _should_retry(self, exc: WeChatAPIError, attempt: int) -> bool:
        return exc.retriable and attempt < self._max_retries

    def _get_cached_access_token(self) -> str | None:
        if self._token_cache is None:
            return None
        return self._token_cache.get(
            self._access_token_cache_key(),
            min_ttl_seconds=self._token_refresh_margin_seconds,
        )

    def _access_token_cache_key(self) -> str:
        return f"{self.base_url}|{self.app_id}"

    def _url(self, path: str) -> str:
        return f"{self.base_url}{path}"

    @staticmethod
    def _parse_response(response: httpx.Response) -> dict[str, Any]:
        if response.status_code >= 400:
            category = _category_for_http_status(response.status_code)
            raise WeChatAPIError(
                f"WeChat HTTP request failed with status {response.status_code}",
                payload={"body": response.text},
                category=category,
                retriable=_is_retriable_category(category),
                status_code=response.status_code,
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise WeChatAPIError(
                "WeChat response was not valid JSON",
                payload={"body": response.text},
            ) from exc
        if not isinstance(data, dict):
            raise WeChatAPIError("WeChat response was not a JSON object", payload={"data": data})

        errcode = data.get("errcode")
        if errcode is not None and str(errcode) != "0":
            parsed_errcode = _parse_errcode(errcode)
            category = _category_for_errcode(parsed_errcode)
            message = str(data.get("errmsg") or "WeChat API returned an error")
            raise WeChatAPIError(
                message,
                errcode=parsed_errcode,
                payload=data,
                category=category,
                retriable=_is_retriable_category(category),
            )
        return data


def _category_for_errcode(errcode: int | None) -> WeChatErrorCategory:
    if errcode in _TOKEN_EXPIRED_ERRCODES:
        return WeChatErrorCategory.TOKEN_EXPIRED
    if errcode in _RATE_LIMIT_ERRCODES:
        return WeChatErrorCategory.RATE_LIMITED
    if errcode in _PERMISSION_ERRCODES:
        return WeChatErrorCategory.PERMISSION
    if errcode in _CONTENT_RISK_ERRCODES:
        return WeChatErrorCategory.CONTENT_RISK
    if errcode in _SERVER_ERRCODES:
        return WeChatErrorCategory.SERVER
    if errcode is not None and 40000 <= errcode < 50000:
        return WeChatErrorCategory.INVALID_REQUEST
    return WeChatErrorCategory.UNKNOWN


def _category_for_http_status(status_code: int) -> WeChatErrorCategory:
    if status_code == 429:
        return WeChatErrorCategory.RATE_LIMITED
    if status_code in {401, 403}:
        return WeChatErrorCategory.PERMISSION
    if status_code >= 500:
        return WeChatErrorCategory.SERVER
    if 400 <= status_code < 500:
        return WeChatErrorCategory.INVALID_REQUEST
    return WeChatErrorCategory.UNKNOWN


def _is_retriable_category(category: WeChatErrorCategory) -> bool:
    return category in _RETRIABLE_CATEGORIES


def _parse_errcode(errcode: Any) -> int | None:
    try:
        return int(str(errcode))
    except (TypeError, ValueError):
        return None


def _parse_expires_in_seconds(data: dict[str, Any]) -> int:
    expires_in = data.get("expires_in", 7200)
    try:
        return int(str(expires_in))
    except (TypeError, ValueError) as exc:
        raise WeChatAPIError(
            "WeChat token response included invalid expires_in",
            payload=data,
            category=WeChatErrorCategory.INVALID_REQUEST,
        ) from exc


def _guess_media_type(path: Path) -> str:
    guessed, _encoding = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"
