import mimetypes
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol

import httpx

from wechat_agent.domain import WeChatDraftArticle
from wechat_agent.wechat.payloads import build_draft_payload, build_publish_payload


class AsyncHTTPClient(Protocol):
    async def get(self, url: str, **kwargs: Any) -> httpx.Response: ...

    async def post(self, url: str, **kwargs: Any) -> httpx.Response: ...


class WeChatAPIError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        errcode: int | None = None,
        payload: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.errcode = errcode
        self.payload = payload or {}


class WeChatClient:
    def __init__(
        self,
        *,
        app_id: str,
        app_secret: str,
        base_url: str = "https://api.weixin.qq.com",
        timeout: float = 10.0,
        http_client: AsyncHTTPClient | None = None,
    ) -> None:
        self.app_id = app_id
        self.app_secret = app_secret
        self.base_url = base_url.rstrip("/")
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(timeout=timeout)

    async def aclose(self) -> None:
        if self._owns_client and hasattr(self._client, "aclose"):
            await self._client.aclose()

    async def __aenter__(self) -> "WeChatClient":
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.aclose()

    async def get_access_token(self) -> str:
        response = await self._client.get(
            self._url("/cgi-bin/token"),
            params={
                "grant_type": "client_credential",
                "appid": self.app_id,
                "secret": self.app_secret,
            },
        )
        data = self._parse_response(response)
        token = data.get("access_token")
        if not token:
            raise WeChatAPIError("WeChat token response did not include access_token", payload=data)
        return str(token)

    async def upload_article_image(self, access_token: str, image_path: Path) -> str:
        with image_path.open("rb") as media:
            response = await self._client.post(
                self._url("/cgi-bin/media/uploadimg"),
                params={"access_token": access_token},
                files={"media": (image_path.name, media, _guess_media_type(image_path))},
            )
        data = self._parse_response(response)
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
        with image_path.open("rb") as media:
            response = await self._client.post(
                self._url("/cgi-bin/material/add_material"),
                params={"access_token": access_token, "type": media_type},
                files={"media": (image_path.name, media, _guess_media_type(image_path))},
            )
        data = self._parse_response(response)
        media_id = data.get("media_id")
        if not media_id:
            raise WeChatAPIError("WeChat material response did not include media_id", payload=data)
        return str(media_id)

    async def add_draft(self, access_token: str, articles: Sequence[WeChatDraftArticle]) -> str:
        response = await self._client.post(
            self._url("/cgi-bin/draft/add"),
            params={"access_token": access_token},
            json=build_draft_payload(articles),
        )
        data = self._parse_response(response)
        media_id = data.get("media_id")
        if not media_id:
            raise WeChatAPIError("WeChat draft response did not include media_id", payload=data)
        return str(media_id)

    async def publish_draft(self, access_token: str, media_id: str) -> str:
        response = await self._client.post(
            self._url("/cgi-bin/freepublish/submit"),
            params={"access_token": access_token},
            json=build_publish_payload(media_id),
        )
        data = self._parse_response(response)
        publish_id = data.get("publish_id")
        if not publish_id:
            raise WeChatAPIError("WeChat publish response did not include publish_id", payload=data)
        return str(publish_id)

    async def get_publish_status(self, access_token: str, publish_id: str) -> dict[str, Any]:
        response = await self._client.post(
            self._url("/cgi-bin/freepublish/get"),
            params={"access_token": access_token},
            json={"publish_id": publish_id},
        )
        return self._parse_response(response)

    def _url(self, path: str) -> str:
        return f"{self.base_url}{path}"

    @staticmethod
    def _parse_response(response: httpx.Response) -> dict[str, Any]:
        if response.status_code >= 400:
            raise WeChatAPIError(
                f"WeChat HTTP request failed with status {response.status_code}",
                payload={"body": response.text},
            )
        data = response.json()
        if not isinstance(data, dict):
            raise WeChatAPIError("WeChat response was not a JSON object", payload={"data": data})

        errcode = data.get("errcode")
        if errcode is not None and str(errcode) != "0":
            message = str(data.get("errmsg") or "WeChat API returned an error")
            raise WeChatAPIError(message, errcode=int(str(errcode)), payload=data)
        return data


def _guess_media_type(path: Path) -> str:
    guessed, _encoding = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"
