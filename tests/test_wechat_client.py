import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest

from wechat_agent.domain import WeChatDraftArticle
from wechat_agent.wechat.client import WeChatAPIError, WeChatClient, WeChatErrorCategory
from wechat_agent.wechat.token_cache import InMemoryWeChatTokenCache


class FakeHTTPClient:
    def __init__(self, responses: list[httpx.Response]) -> None:
        self.responses = responses
        self.calls: list[dict[str, Any]] = []

    async def get(self, url: str, **kwargs: Any) -> httpx.Response:
        self.calls.append({"method": "GET", "url": url, **kwargs})
        return self.responses.pop(0)

    async def post(self, url: str, **kwargs: Any) -> httpx.Response:
        self.calls.append({"method": "POST", "url": url, **kwargs})
        return self.responses.pop(0)


def test_get_access_token_sends_wechat_credentials() -> None:
    fake_http = FakeHTTPClient(
        [httpx.Response(200, json={"access_token": "token", "expires_in": 7200})]
    )
    client = WeChatClient(app_id="appid", app_secret="secret", http_client=fake_http)

    token = asyncio.run(client.get_access_token())

    assert token == "token"
    assert fake_http.calls == [
        {
            "method": "GET",
            "url": "https://api.weixin.qq.com/cgi-bin/token",
            "params": {
                "grant_type": "client_credential",
                "appid": "appid",
                "secret": "secret",
            },
        }
    ]


def test_get_access_token_uses_shared_cache() -> None:
    fake_http = FakeHTTPClient(
        [httpx.Response(200, json={"access_token": "cached-token", "expires_in": 7200})]
    )
    token_cache = InMemoryWeChatTokenCache()
    client = WeChatClient(
        app_id="appid",
        app_secret="secret",
        http_client=fake_http,
        token_cache=token_cache,
    )

    first_token = asyncio.run(client.get_access_token())
    second_token = asyncio.run(client.get_access_token())

    assert first_token == "cached-token"
    assert second_token == "cached-token"
    assert len(fake_http.calls) == 1


def test_get_access_token_refreshes_near_expiry() -> None:
    fake_http = FakeHTTPClient(
        [
            httpx.Response(200, json={"access_token": "short-token", "expires_in": 60}),
            httpx.Response(200, json={"access_token": "fresh-token", "expires_in": 7200}),
        ]
    )
    token_cache = InMemoryWeChatTokenCache()
    client = WeChatClient(
        app_id="appid",
        app_secret="secret",
        http_client=fake_http,
        token_cache=token_cache,
        token_refresh_margin_seconds=300,
    )

    first_token = asyncio.run(client.get_access_token())
    second_token = asyncio.run(client.get_access_token())

    assert first_token == "short-token"
    assert second_token == "fresh-token"
    assert len(fake_http.calls) == 2


def test_add_draft_posts_article_payload() -> None:
    fake_http = FakeHTTPClient([httpx.Response(200, json={"errcode": 0, "media_id": "draft-id"})])
    client = WeChatClient(app_id="appid", app_secret="secret", http_client=fake_http)
    article = WeChatDraftArticle(
        title="title",
        content="<p>content</p>",
        thumb_media_id="cover-id",
    )

    media_id = asyncio.run(client.add_draft("token", [article]))

    assert media_id == "draft-id"
    assert fake_http.calls[0]["method"] == "POST"
    assert fake_http.calls[0]["url"] == "https://api.weixin.qq.com/cgi-bin/draft/add"
    assert fake_http.calls[0]["params"] == {"access_token": "token"}
    assert fake_http.calls[0]["json"]["articles"][0]["title"] == "title"


def test_add_draft_refreshes_token_and_retries_on_expired_token() -> None:
    fake_http = FakeHTTPClient(
        [
            httpx.Response(200, json={"errcode": 42001, "errmsg": "access_token expired"}),
            httpx.Response(200, json={"access_token": "fresh-token", "expires_in": 7200}),
            httpx.Response(200, json={"errcode": 0, "media_id": "draft-id"}),
        ]
    )
    client = WeChatClient(
        app_id="appid",
        app_secret="secret",
        http_client=fake_http,
        token_cache=InMemoryWeChatTokenCache(),
        retry_backoff_seconds=0,
    )
    article = WeChatDraftArticle(
        title="title",
        content="<p>content</p>",
        thumb_media_id="cover-id",
    )

    media_id = asyncio.run(client.add_draft("expired-token", [article]))

    assert media_id == "draft-id"
    assert fake_http.calls[0]["params"] == {"access_token": "expired-token"}
    assert fake_http.calls[1]["method"] == "GET"
    assert fake_http.calls[2]["params"] == {"access_token": "fresh-token"}


def test_upload_cover_thumb_posts_permanent_thumb_material(tmp_path: Path) -> None:
    cover = tmp_path / "cover.jpg"
    cover.write_bytes(b"cover image")
    fake_http = FakeHTTPClient(
        [httpx.Response(200, json={"errcode": 0, "media_id": "thumb-media-id"})]
    )
    client = WeChatClient(app_id="appid", app_secret="secret", http_client=fake_http)

    media_id = asyncio.run(client.upload_cover_thumb("token", cover))

    assert media_id == "thumb-media-id"
    assert fake_http.calls[0]["method"] == "POST"
    assert fake_http.calls[0]["url"] == "https://api.weixin.qq.com/cgi-bin/material/add_material"
    assert fake_http.calls[0]["params"] == {"access_token": "token", "type": "thumb"}
    media_file = fake_http.calls[0]["files"]["media"]
    assert media_file[0] == "cover.jpg"
    assert media_file[2] == "image/jpeg"


def test_upload_article_image_posts_uploadimg_with_mime_type(tmp_path: Path) -> None:
    body_image = tmp_path / "body.png"
    body_image.write_bytes(b"body image")
    fake_http = FakeHTTPClient(
        [httpx.Response(200, json={"errcode": 0, "url": "https://mmbiz.qpic.cn/body.png"})]
    )
    client = WeChatClient(app_id="appid", app_secret="secret", http_client=fake_http)

    image_url = asyncio.run(client.upload_article_image("token", body_image))

    assert image_url == "https://mmbiz.qpic.cn/body.png"
    assert fake_http.calls[0]["url"] == "https://api.weixin.qq.com/cgi-bin/media/uploadimg"
    assert fake_http.calls[0]["params"] == {"access_token": "token"}
    media_file = fake_http.calls[0]["files"]["media"]
    assert media_file[0] == "body.png"
    assert media_file[2] == "image/png"


def test_publish_draft_returns_publish_id() -> None:
    fake_http = FakeHTTPClient(
        [httpx.Response(200, json={"errcode": 0, "publish_id": "publish-id"})]
    )
    client = WeChatClient(app_id="appid", app_secret="secret", http_client=fake_http)

    publish_id = asyncio.run(client.publish_draft("token", "draft-media-id"))

    assert publish_id == "publish-id"
    assert fake_http.calls[0]["url"] == "https://api.weixin.qq.com/cgi-bin/freepublish/submit"
    assert fake_http.calls[0]["json"] == {"media_id": "draft-media-id"}


def test_publish_draft_retries_retriable_wechat_error() -> None:
    fake_http = FakeHTTPClient(
        [
            httpx.Response(200, json={"errcode": -1, "errmsg": "system busy"}),
            httpx.Response(200, json={"errcode": 0, "publish_id": "publish-id"}),
        ]
    )
    client = WeChatClient(
        app_id="appid",
        app_secret="secret",
        http_client=fake_http,
        retry_backoff_seconds=0,
    )

    publish_id = asyncio.run(client.publish_draft("token", "draft-media-id"))

    assert publish_id == "publish-id"
    assert len(fake_http.calls) == 2


def test_permission_error_is_mapped_and_not_retried() -> None:
    fake_http = FakeHTTPClient(
        [httpx.Response(200, json={"errcode": 48001, "errmsg": "api unauthorized"})]
    )
    client = WeChatClient(app_id="appid", app_secret="secret", http_client=fake_http)

    with pytest.raises(WeChatAPIError) as exc_info:
        asyncio.run(client.publish_draft("token", "draft-media-id"))

    assert exc_info.value.errcode == 48001
    assert exc_info.value.category == WeChatErrorCategory.PERMISSION
    assert exc_info.value.retriable is False
    assert len(fake_http.calls) == 1


def test_content_risk_error_is_mapped_as_blocking() -> None:
    fake_http = FakeHTTPClient(
        [httpx.Response(200, json={"errcode": 87014, "errmsg": "risky content"})]
    )
    client = WeChatClient(app_id="appid", app_secret="secret", http_client=fake_http)
    article = WeChatDraftArticle(
        title="title",
        content="<p>content</p>",
        thumb_media_id="cover-id",
    )

    with pytest.raises(WeChatAPIError) as exc_info:
        asyncio.run(client.add_draft("token", [article]))

    assert exc_info.value.category == WeChatErrorCategory.CONTENT_RISK
    assert exc_info.value.retriable is False


def test_rate_limit_error_is_mapped_as_retriable() -> None:
    fake_http = FakeHTTPClient(
        [httpx.Response(200, json={"errcode": 45009, "errmsg": "api freq out of limit"})]
    )
    client = WeChatClient(
        app_id="appid",
        app_secret="secret",
        http_client=fake_http,
        max_retries=0,
    )

    with pytest.raises(WeChatAPIError) as exc_info:
        asyncio.run(client.publish_draft("token", "draft-media-id"))

    assert exc_info.value.category == WeChatErrorCategory.RATE_LIMITED
    assert exc_info.value.retriable is True


def test_wechat_api_error_is_raised_for_nonzero_errcode() -> None:
    fake_http = FakeHTTPClient(
        [httpx.Response(200, json={"errcode": 48001, "errmsg": "api unauthorized"})]
    )
    client = WeChatClient(app_id="appid", app_secret="secret", http_client=fake_http)

    with pytest.raises(WeChatAPIError) as exc_info:
        asyncio.run(client.publish_draft("token", "draft-media-id"))

    assert exc_info.value.errcode == 48001
    assert "api unauthorized" in str(exc_info.value)
