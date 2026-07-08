import asyncio
from typing import Any

import httpx
import pytest

from wechat_agent.domain import WeChatDraftArticle
from wechat_agent.wechat.browser_fallback import (
    BrowserDraftAutomation,
    BrowserDraftAutomationConfig,
    BrowserDraftStatus,
)
from wechat_agent.wechat.client import WeChatAPIError
from wechat_agent.wechat.publisher import WeChatDraftSubmission, WeChatPublisher


class FakeLocator:
    def __init__(self, page: "FakePage", selector: str) -> None:
        self.page = page
        self.selector = selector
        self.first = self

    async def count(self) -> int:
        return 1 if self.selector in self.page.available_selectors else 0

    async def fill(self, value: str, **_kwargs: Any) -> None:
        self.page.fills.append((self.selector, value))

    async def click(self, **_kwargs: Any) -> None:
        self.page.clicks.append(self.selector)

    async def is_visible(self, **_kwargs: Any) -> bool:
        return self.selector in self.page.visible_selectors

    async def evaluate(self, _expression: str, arg: Any | None = None, **_kwargs: Any) -> None:
        self.page.evaluations.append((self.selector, arg))


class FakePage:
    def __init__(self) -> None:
        self.available_selectors = {
            "[data-testid='title']",
            "[data-testid='author']",
            "[data-testid='digest']",
            "[data-testid='editor']",
            "[data-testid='save']",
        }
        self.visible_selectors: set[str] = set()
        self.urls: list[str] = []
        self.fills: list[tuple[str, str]] = []
        self.evaluations: list[tuple[str, Any | None]] = []
        self.clicks: list[str] = []
        self.screenshots: list[dict[str, Any]] = []

    async def goto(self, url: str, **_kwargs: Any) -> None:
        self.urls.append(url)

    def locator(self, selector: str) -> FakeLocator:
        return FakeLocator(self, selector)

    async def screenshot(self, **kwargs: Any) -> bytes:
        self.screenshots.append(kwargs)
        return b"screenshot"


class FakeHTTPClient:
    def __init__(self, responses: list[httpx.Response]) -> None:
        self.responses = responses

    async def get(self, _url: str, **_kwargs: Any) -> httpx.Response:
        return self.responses.pop(0)

    async def post(self, _url: str, **_kwargs: Any) -> httpx.Response:
        return self.responses.pop(0)


class FakeBrowserFallback:
    def __init__(self) -> None:
        self.calls: list[WeChatDraftArticle] = []

    async def submit(self, article: WeChatDraftArticle) -> WeChatDraftSubmission:
        self.calls.append(article)
        return WeChatDraftSubmission(draft_media_id="browser-draft:test", publish_id=None)


def article() -> WeChatDraftArticle:
    return WeChatDraftArticle(
        title="Browser fallback title",
        content="<p>Browser fallback body</p>",
        thumb_media_id="thumb-media-id",
        author="Codex",
        digest="Digest",
    )


def test_browser_fallback_fills_and_saves_when_allowed() -> None:
    page = FakePage()
    automation = BrowserDraftAutomation(
        page=page,
        config=BrowserDraftAutomationConfig(
            editor_url="https://mp.weixin.qq.com/cgi-bin/appmsg",
            allow_save=True,
            title_selectors=("[data-testid='title']",),
            author_selectors=("[data-testid='author']",),
            digest_selectors=("[data-testid='digest']",),
            content_selectors=("[data-testid='editor']",),
            save_button_selectors=("[data-testid='save']",),
            risk_selectors=("[data-testid='captcha']",),
            success_selectors=(),
            screenshot_dir=None,
        ),
    )

    result = asyncio.run(automation.submit(article()))

    assert result.status == BrowserDraftStatus.SAVED
    assert result.manual_required is False
    assert result.draft_media_id.startswith("browser-draft:")
    assert page.urls == ["https://mp.weixin.qq.com/cgi-bin/appmsg"]
    assert ("[data-testid='title']", "Browser fallback title") in page.fills
    assert ("[data-testid='editor']", "<p>Browser fallback body</p>") in page.evaluations
    assert ("[data-testid='digest']", "Digest") in page.fills
    assert page.clicks == ["[data-testid='save']"]


def test_browser_fallback_dry_run_does_not_click_save() -> None:
    page = FakePage()
    automation = BrowserDraftAutomation(
        page=page,
        config=BrowserDraftAutomationConfig(
            editor_url="https://mp.weixin.qq.com/cgi-bin/appmsg",
            allow_save=False,
            title_selectors=("[data-testid='title']",),
            content_selectors=("[data-testid='editor']",),
            save_button_selectors=("[data-testid='save']",),
            risk_selectors=(),
            success_selectors=(),
            screenshot_dir=None,
        ),
    )

    result = asyncio.run(automation.submit(article()))

    assert result.status == BrowserDraftStatus.DRY_RUN
    assert result.manual_required is False
    assert page.clicks == []


def test_browser_fallback_stops_for_risk_before_save() -> None:
    page = FakePage()
    page.available_selectors.add("[data-testid='captcha']")
    page.visible_selectors.add("[data-testid='captcha']")
    automation = BrowserDraftAutomation(
        page=page,
        config=BrowserDraftAutomationConfig(
            editor_url="https://mp.weixin.qq.com/cgi-bin/appmsg",
            allow_save=True,
            title_selectors=("[data-testid='title']",),
            content_selectors=("[data-testid='editor']",),
            save_button_selectors=("[data-testid='save']",),
            risk_selectors=("[data-testid='captcha']",),
            success_selectors=(),
            screenshot_dir=None,
        ),
    )

    result = asyncio.run(automation.submit(article()))

    assert result.status == BrowserDraftStatus.MANUAL_REQUIRED
    assert result.manual_required is True
    assert "manual" in (result.message or "")
    assert page.clicks == []


def test_wechat_publisher_falls_back_to_browser_for_permission_error() -> None:
    fake_http = FakeHTTPClient(
        [
            httpx.Response(200, json={"access_token": "token", "expires_in": 7200}),
            httpx.Response(200, json={"errcode": 48001, "errmsg": "api unauthorized"}),
        ]
    )
    fallback = FakeBrowserFallback()
    publisher = WeChatPublisher(
        app_id="appid",
        app_secret="secret",
        base_url="https://api.weixin.qq.com",
        http_client=fake_http,
        browser_fallback=fallback,
    )

    result = asyncio.run(publisher.submit(article(), publish=False))

    assert result.draft_media_id == "browser-draft:test"
    assert result.publish_id is None
    assert len(fallback.calls) == 1


def test_wechat_publisher_does_not_fall_back_for_publish_request() -> None:
    fake_http = FakeHTTPClient(
        [
            httpx.Response(200, json={"access_token": "token", "expires_in": 7200}),
            httpx.Response(200, json={"errcode": 48001, "errmsg": "api unauthorized"}),
        ]
    )
    fallback = FakeBrowserFallback()
    publisher = WeChatPublisher(
        app_id="appid",
        app_secret="secret",
        base_url="https://api.weixin.qq.com",
        http_client=fake_http,
        browser_fallback=fallback,
    )

    with pytest.raises(WeChatAPIError):
        asyncio.run(publisher.submit(article(), publish=True))

    assert fallback.calls == []
