from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol, cast

from wechat_agent.domain import WeChatDraftArticle
from wechat_agent.wechat.publisher import WeChatDraftSubmission


class BrowserDraftStatus(StrEnum):
    DRY_RUN = "dry_run"
    SAVED = "saved"
    MANUAL_REQUIRED = "manual_required"


class BrowserFallbackError(RuntimeError):
    pass


class BrowserLocator(Protocol):
    first: BrowserLocator

    async def count(self) -> int: ...

    async def fill(self, value: str, **kwargs: Any) -> None: ...

    async def click(self, **kwargs: Any) -> None: ...

    async def is_visible(self, **kwargs: Any) -> bool: ...

    async def evaluate(self, expression: str, arg: Any | None = None, **kwargs: Any) -> Any: ...


class BrowserPage(Protocol):
    async def goto(self, url: str, **kwargs: Any) -> Any: ...

    def locator(self, selector: str) -> BrowserLocator: ...

    async def screenshot(self, **kwargs: Any) -> bytes: ...


CONTENT_SETTER_SCRIPT = """(element, html) => {
  if ("value" in element) {
    element.value = html;
  } else {
    element.innerHTML = html;
  }
  element.dispatchEvent(new Event("input", { bubbles: true }));
  element.dispatchEvent(new Event("change", { bubbles: true }));
}"""


@dataclass(frozen=True)
class BrowserDraftAutomationConfig:
    editor_url: str
    allow_save: bool = False
    timeout_ms: int = 30_000
    title_selectors: tuple[str, ...] = (
        "[placeholder*='\u6807\u9898']",
        "input[placeholder*='\u6807\u9898']",
        "textarea[placeholder*='\u6807\u9898']",
    )
    author_selectors: tuple[str, ...] = (
        "[placeholder*='\u4f5c\u8005']",
        "input[placeholder*='\u4f5c\u8005']",
    )
    digest_selectors: tuple[str, ...] = (
        "[placeholder*='\u6458\u8981']",
        "textarea[placeholder*='\u6458\u8981']",
    )
    content_selectors: tuple[str, ...] = (
        "[contenteditable='true']",
        "div[contenteditable='true']",
        "textarea[placeholder*='\u6b63\u6587']",
    )
    save_button_selectors: tuple[str, ...] = (
        "button:has-text('\u4fdd\u5b58')",
        "a:has-text('\u4fdd\u5b58')",
        "text=\u4fdd\u5b58",
    )
    risk_selectors: tuple[str, ...] = (
        "text=\u9a8c\u8bc1\u7801",
        "text=\u5b89\u5168\u9a8c\u8bc1",
        "text=\u626b\u7801",
        "text=\u98ce\u9669",
        "iframe[src*='captcha']",
        "[class*='captcha']",
        "[class*='verify']",
    )
    success_selectors: tuple[str, ...] = (
        "text=\u4fdd\u5b58\u6210\u529f",
        "text=\u5df2\u4fdd\u5b58",
    )
    screenshot_dir: Path | None = Path("artifacts/wechat-browser")


@dataclass(frozen=True)
class BrowserDraftAutomationResult:
    draft_media_id: str
    status: BrowserDraftStatus
    manual_required: bool = False
    message: str | None = None
    screenshot_path: Path | None = None


class BrowserDraftAutomation:
    def __init__(
        self,
        *,
        page: BrowserPage,
        config: BrowserDraftAutomationConfig,
    ) -> None:
        self.page = page
        self.config = config

    async def submit(self, article: WeChatDraftArticle) -> BrowserDraftAutomationResult:
        await self.page.goto(
            self.config.editor_url,
            wait_until="domcontentloaded",
            timeout=self.config.timeout_ms,
        )
        initial_screenshot_path = await self._capture_screenshot("opened")
        if await self._has_manual_gate():
            return BrowserDraftAutomationResult(
                draft_media_id=_browser_draft_id(article),
                status=BrowserDraftStatus.MANUAL_REQUIRED,
                manual_required=True,
                message="manual intervention required before editing WeChat draft",
                screenshot_path=initial_screenshot_path,
            )

        await self._fill_required("title", self.config.title_selectors, article.title)
        if article.author:
            await self._fill_optional(self.config.author_selectors, article.author)
        if article.digest:
            await self._fill_optional(self.config.digest_selectors, article.digest)
        await self._set_content_required(article.content)

        screenshot_path = await self._capture_screenshot("filled")
        if await self._has_manual_gate():
            return BrowserDraftAutomationResult(
                draft_media_id=_browser_draft_id(article),
                status=BrowserDraftStatus.MANUAL_REQUIRED,
                manual_required=True,
                message="manual intervention required before saving WeChat draft",
                screenshot_path=screenshot_path,
            )

        if not self.config.allow_save:
            return BrowserDraftAutomationResult(
                draft_media_id=_browser_draft_id(article),
                status=BrowserDraftStatus.DRY_RUN,
                screenshot_path=screenshot_path,
            )

        await self._click_required("save", self.config.save_button_selectors)
        saved_screenshot_path = await self._capture_screenshot("saved")
        if await self._has_manual_gate():
            return BrowserDraftAutomationResult(
                draft_media_id=_browser_draft_id(article),
                status=BrowserDraftStatus.MANUAL_REQUIRED,
                manual_required=True,
                message="manual intervention required after save attempt",
                screenshot_path=saved_screenshot_path,
            )
        return BrowserDraftAutomationResult(
            draft_media_id=_browser_draft_id(article),
            status=BrowserDraftStatus.SAVED,
            screenshot_path=saved_screenshot_path,
        )

    async def _fill_required(
        self,
        field_name: str,
        selectors: Sequence[str],
        value: str,
    ) -> None:
        if not await self._fill_first(selectors, value):
            raise BrowserFallbackError(f"WeChat editor field not found: {field_name}")

    async def _fill_optional(self, selectors: Sequence[str], value: str) -> None:
        await self._fill_first(selectors, value)

    async def _fill_first(self, selectors: Sequence[str], value: str) -> bool:
        for selector in selectors:
            locator = self.page.locator(selector).first
            if await locator.count() <= 0:
                continue
            await locator.fill(value, timeout=self.config.timeout_ms)
            return True
        return False

    async def _set_content_required(self, content_html: str) -> None:
        for selector in self.config.content_selectors:
            locator = self.page.locator(selector).first
            if await locator.count() <= 0:
                continue
            await locator.evaluate(
                CONTENT_SETTER_SCRIPT,
                content_html,
                timeout=self.config.timeout_ms,
            )
            return
        raise BrowserFallbackError("WeChat editor field not found: content")

    async def _click_required(self, field_name: str, selectors: Sequence[str]) -> None:
        for selector in selectors:
            locator = self.page.locator(selector).first
            if await locator.count() <= 0:
                continue
            await locator.click(timeout=self.config.timeout_ms)
            return
        raise BrowserFallbackError(f"WeChat editor action not found: {field_name}")

    async def _has_manual_gate(self) -> bool:
        for selector in self.config.risk_selectors:
            locator = self.page.locator(selector).first
            if await locator.count() <= 0:
                continue
            if await locator.is_visible(timeout=1_000):
                return True
        return False

    async def _capture_screenshot(self, suffix: str) -> Path | None:
        if self.config.screenshot_dir is None:
            return None
        self.config.screenshot_dir.mkdir(parents=True, exist_ok=True)
        path = self.config.screenshot_dir / f"wechat-browser-{_timestamp()}-{suffix}.png"
        await self.page.screenshot(path=str(path), full_page=True)
        return path


class PlaywrightWeChatBrowserDraftFallback:
    def __init__(self, *, config: BrowserDraftAutomationConfig, cdp_url: str) -> None:
        self.config = config
        self.cdp_url = cdp_url

    async def submit(self, article: WeChatDraftArticle) -> WeChatDraftSubmission:
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:  # pragma: no cover - exercised when dependency is missing.
            raise BrowserFallbackError(
                "Playwright is not installed. Install project dependencies first."
            ) from exc

        async with async_playwright() as playwright:
            browser = await playwright.chromium.connect_over_cdp(
                self.cdp_url,
                timeout=self.config.timeout_ms,
                no_defaults=True,
                is_local=True,
            )
            try:
                context = browser.contexts[0] if browser.contexts else await browser.new_context()
                page = cast(
                    BrowserPage,
                    context.pages[0] if context.pages else await context.new_page(),
                )
                result = await BrowserDraftAutomation(page=page, config=self.config).submit(article)
            finally:
                await browser.close()
        return WeChatDraftSubmission(
            draft_media_id=result.draft_media_id,
            publish_id=None,
            method="browser",
            status=result.status.value,
            manual_required=result.manual_required,
            message=result.message,
            screenshot_path=str(result.screenshot_path) if result.screenshot_path else None,
        )


def build_browser_draft_fallback(
    *,
    cdp_url: str,
    editor_url: str,
    allow_save: bool,
    timeout_ms: int,
    screenshot_dir: str | None,
) -> PlaywrightWeChatBrowserDraftFallback:
    return PlaywrightWeChatBrowserDraftFallback(
        cdp_url=cdp_url,
        config=BrowserDraftAutomationConfig(
            editor_url=editor_url,
            allow_save=allow_save,
            timeout_ms=timeout_ms,
            screenshot_dir=Path(screenshot_dir) if screenshot_dir else None,
        ),
    )


def _browser_draft_id(article: WeChatDraftArticle) -> str:
    digest = hashlib.sha256(f"{article.title}\0{article.content}".encode()).hexdigest()
    return f"browser-draft:{digest[:16]}"


def _timestamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
