import asyncio
from pathlib import Path
from typing import Any

import httpx

from wechat_agent.config import Settings
from wechat_agent.domain import WeChatDraftArticle
from wechat_agent.wechat.browser_fallback import PlaywrightWeChatBrowserDraftFallback
from wechat_agent.wechat.media_pipeline import ArticleContentFormat
from wechat_agent.wechat.publisher import WeChatPublisher, build_wechat_publisher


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


def test_wechat_publisher_prepares_media_before_creating_draft(tmp_path: Path) -> None:
    body_image = tmp_path / "body.png"
    cover_image = tmp_path / "cover.jpg"
    body_image.write_bytes(b"body image")
    cover_image.write_bytes(b"cover image")
    fake_http = FakeHTTPClient(
        [
            httpx.Response(200, json={"access_token": "token", "expires_in": 7200}),
            httpx.Response(200, json={"errcode": 0, "url": "https://mmbiz.qpic.cn/body.png"}),
            httpx.Response(200, json={"errcode": 0, "media_id": "thumb-media-id"}),
            httpx.Response(200, json={"errcode": 0, "media_id": "draft-media-id"}),
            httpx.Response(200, json={"errcode": 0, "publish_id": "publish-id"}),
        ]
    )
    publisher = WeChatPublisher(
        app_id="appid",
        app_secret="secret",
        base_url="https://api.weixin.qq.com",
        content_format=ArticleContentFormat.HTML,
        image_base_dir=tmp_path,
        cover_image_path=cover_image,
        http_client=fake_http,
    )
    article = WeChatDraftArticle(
        title="AI workflow",
        digest="Digest",
        content='<h1>Title</h1><p>Body</p><img src="body.png" alt="Chart">',
        thumb_media_id="old-thumb-media-id",
        author="Codex",
    )

    result = asyncio.run(publisher.publish(article))

    assert result.draft_media_id == "draft-media-id"
    assert result.publish_id == "publish-id"
    assert fake_http.calls[1]["url"] == "https://api.weixin.qq.com/cgi-bin/media/uploadimg"
    assert fake_http.calls[2]["url"] == "https://api.weixin.qq.com/cgi-bin/material/add_material"
    assert fake_http.calls[2]["params"] == {"access_token": "token", "type": "thumb"}
    draft_call = fake_http.calls[3]
    payload_article = draft_call["json"]["articles"][0]
    assert draft_call["url"] == "https://api.weixin.qq.com/cgi-bin/draft/add"
    assert payload_article["thumb_media_id"] == "thumb-media-id"
    assert "https://mmbiz.qpic.cn/body.png" in payload_article["content"]
    assert 'src="body.png"' not in payload_article["content"]
    assert "style=" in payload_article["content"]


def test_build_wechat_publisher_uses_media_settings(tmp_path: Path) -> None:
    publisher = build_wechat_publisher(
        Settings(
            wechat_app_id="appid",
            wechat_app_secret="secret",
            wechat_article_content_format="markdown",
            wechat_article_image_base_dir=str(tmp_path / "assets"),
            wechat_cover_image_path=str(tmp_path / "cover.jpg"),
        )
    )

    assert publisher is not None
    assert publisher.content_format == ArticleContentFormat.MARKDOWN
    assert publisher.image_base_dir == tmp_path / "assets"
    assert publisher.cover_image_path == tmp_path / "cover.jpg"


def test_build_wechat_publisher_returns_none_without_credentials() -> None:
    assert build_wechat_publisher(Settings(wechat_app_id=None, wechat_app_secret=None)) is None


def test_build_wechat_publisher_configures_browser_fallback_when_enabled() -> None:
    publisher = build_wechat_publisher(
        Settings(
            wechat_app_id="appid",
            wechat_app_secret="secret",
            wechat_browser_fallback_enabled=True,
            wechat_browser_cdp_url="http://127.0.0.1:9333",
            wechat_browser_editor_url="https://mp.weixin.qq.com/editor",
            wechat_browser_allow_save=False,
            wechat_browser_screenshot_dir=None,
        )
    )

    assert publisher is not None
    assert isinstance(publisher.browser_fallback, PlaywrightWeChatBrowserDraftFallback)
    assert publisher.browser_fallback.cdp_url == "http://127.0.0.1:9333"
    assert publisher.browser_fallback.config.editor_url == "https://mp.weixin.qq.com/editor"
    assert publisher.browser_fallback.config.allow_save is False
