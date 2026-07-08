from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any, cast

import httpx

from wechat_agent.api.app import validate_runtime_settings
from wechat_agent.api.errors import sanitize_error_payload, sanitize_error_text
from wechat_agent.config import Settings, get_settings, secret_value
from wechat_agent.domain import WeChatDraftArticle
from wechat_agent.wechat.browser_fallback import build_browser_draft_fallback
from wechat_agent.wechat.client import AsyncHTTPClient, WeChatClient
from wechat_agent.wechat.publisher import BrowserDraftFallback, WeChatDraftSubmission
from wechat_agent.wechat.token_cache import InMemoryWeChatTokenCache


@dataclass(frozen=True)
class SmokeResult:
    ok: bool
    name: str
    steps: list[str]
    details: dict[str, Any]


@dataclass(frozen=True)
class WeChatAPISmokeOptions:
    mode: str = "mock"
    allow_create_draft: bool = False
    allow_publish: bool = False
    publish_id: str | None = None
    title: str = "WeChat Agent Smoke Test"
    thumb_media_id: str | None = None


async def run_config_smoke(settings: Settings | None = None) -> SmokeResult:
    settings = settings or get_settings()
    validate_runtime_settings(settings)
    return SmokeResult(
        ok=True,
        name="config",
        steps=["validated-runtime-settings"],
        details={"environment": settings.environment},
    )


async def run_wechat_api_smoke(
    options: WeChatAPISmokeOptions,
    *,
    settings: Settings | None = None,
) -> SmokeResult:
    if options.mode == "mock":
        return await _run_mock_wechat_api_smoke(options)
    if options.mode == "real":
        return await _run_real_wechat_api_smoke(options, settings=settings or get_settings())
    raise ValueError("mode must be 'mock' or 'real'")


async def _run_mock_wechat_api_smoke(options: WeChatAPISmokeOptions) -> SmokeResult:
    steps: list[str] = []
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        requests.append(path)
        if path == "/cgi-bin/token":
            return httpx.Response(200, json={"access_token": "mock-token", "expires_in": 7200})
        if request.url.params.get("access_token") != "mock-token":
            return httpx.Response(200, json={"errcode": 40001, "errmsg": "invalid token"})
        if path == "/cgi-bin/draft/add":
            return httpx.Response(200, json={"errcode": 0, "media_id": "mock-draft-media-id"})
        if path == "/cgi-bin/freepublish/submit":
            return httpx.Response(200, json={"errcode": 0, "publish_id": "mock-publish-id"})
        if path == "/cgi-bin/freepublish/get":
            return httpx.Response(
                200,
                json={
                    "errcode": 0,
                    "publish_id": "mock-publish-id",
                    "publish_status": 0,
                },
            )
        return httpx.Response(404, json={"errcode": 404, "errmsg": "not found"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = WeChatClient(
            app_id="mock-app-id",
            app_secret="mock-app-secret",
            http_client=cast(AsyncHTTPClient, http_client),
            token_cache=InMemoryWeChatTokenCache(),
            retry_backoff_seconds=0,
        )
        access_token = await client.get_access_token()
        steps.append("token")
        article = _smoke_article(options, options.thumb_media_id or "mock-thumb-media-id")
        draft_media_id = await client.add_draft(access_token, [article])
        steps.append("draft")
        publish_id = await client.publish_draft(access_token, draft_media_id)
        steps.append("publish-submit")
        status = await client.get_publish_status(access_token, publish_id)
        steps.append("publish-status")

    return SmokeResult(
        ok=True,
        name="wechat-api-mock",
        steps=steps,
        details={
            "draft_media_id": draft_media_id,
            "publish_id": publish_id,
            "publish_status": status.get("publish_status"),
            "requests": requests,
        },
    )


async def _run_real_wechat_api_smoke(
    options: WeChatAPISmokeOptions,
    *,
    settings: Settings,
) -> SmokeResult:
    if options.allow_publish and not options.allow_create_draft:
        raise RuntimeError("--allow-publish requires --allow-create-draft")

    app_secret = secret_value(settings.wechat_app_secret)
    if not settings.wechat_app_id or not app_secret:
        raise RuntimeError("WECHAT_APP_ID and WECHAT_APP_SECRET are required")

    steps: list[str] = []
    details: dict[str, Any] = {}
    async with WeChatClient(
        app_id=settings.wechat_app_id,
        app_secret=app_secret,
        base_url=settings.wechat_api_base_url,
        token_cache=InMemoryWeChatTokenCache(),
    ) as client:
        access_token = await client.get_access_token()
        steps.append("token")
        if options.publish_id:
            status = await client.get_publish_status(access_token, options.publish_id)
            steps.append("publish-status")
            details["publish_status"] = sanitize_error_payload(status)

        if options.allow_create_draft:
            thumb_media_id = options.thumb_media_id or settings.default_thumb_media_id
            draft_media_id = await client.add_draft(
                access_token,
                [_smoke_article(options, thumb_media_id)],
            )
            steps.append("draft")
            details["draft_media_id"] = draft_media_id
            if options.allow_publish:
                publish_id = await client.publish_draft(access_token, draft_media_id)
                steps.append("publish-submit")
                details["publish_id"] = publish_id
    return SmokeResult(ok=True, name="wechat-api-real", steps=steps, details=details)


async def run_chrome_dry_run_smoke(
    *,
    settings: Settings | None = None,
    fallback: BrowserDraftFallback | None = None,
    title: str = "WeChat Agent Chrome Dry Run",
    content: str = "<p>Chrome dry-run smoke test. Do not publish.</p>",
) -> SmokeResult:
    settings = settings or get_settings()
    fallback = fallback or build_browser_draft_fallback(
        cdp_url=settings.wechat_browser_cdp_url,
        editor_url=settings.wechat_browser_editor_url,
        allow_save=False,
        timeout_ms=settings.wechat_browser_timeout_ms,
        screenshot_dir=settings.wechat_browser_screenshot_dir,
    )
    submission = await fallback.submit(
        WeChatDraftArticle(
            title=title,
            content=content,
            thumb_media_id=settings.default_thumb_media_id,
            author=settings.default_author,
            digest="Chrome dry-run smoke test",
        )
    )
    return SmokeResult(
        ok=True,
        name="chrome-dry-run",
        steps=["browser-fill-dry-run"],
        details=_submission_details(submission),
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        result = asyncio.run(_run_from_args(args))
    except Exception as exc:
        _print_json(
            {
                "ok": False,
                "error": sanitize_error_text(str(exc)),
                "type": type(exc).__name__,
            },
            stream=sys.stderr,
        )
        return 1

    _print_json(asdict(result))
    return 0


async def _run_from_args(args: argparse.Namespace) -> SmokeResult:
    if args.command == "config":
        return await run_config_smoke()
    if args.command == "wechat-api":
        return await run_wechat_api_smoke(
            WeChatAPISmokeOptions(
                mode=args.mode,
                allow_create_draft=args.allow_create_draft,
                allow_publish=args.allow_publish,
                publish_id=args.publish_id,
                title=args.title,
                thumb_media_id=args.thumb_media_id,
            )
        )
    if args.command == "chrome-dry-run":
        return await run_chrome_dry_run_smoke(title=args.title, content=args.content)
    raise ValueError(f"Unsupported command: {args.command}")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="wechat-agent-smoke")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("config")

    wechat_api = subparsers.add_parser("wechat-api")
    wechat_api.add_argument("--mode", choices=("mock", "real"), default="mock")
    wechat_api.add_argument("--allow-create-draft", action="store_true")
    wechat_api.add_argument("--allow-publish", action="store_true")
    wechat_api.add_argument("--publish-id")
    wechat_api.add_argument("--title", default="WeChat Agent Smoke Test")
    wechat_api.add_argument("--thumb-media-id")

    chrome = subparsers.add_parser("chrome-dry-run")
    chrome.add_argument("--title", default="WeChat Agent Chrome Dry Run")
    chrome.add_argument("--content", default="<p>Chrome dry-run smoke test. Do not publish.</p>")
    return parser


def _smoke_article(options: WeChatAPISmokeOptions, thumb_media_id: str) -> WeChatDraftArticle:
    return WeChatDraftArticle(
        title=options.title,
        content="<p>WeChat Agent smoke test. Safe draft payload.</p>",
        thumb_media_id=thumb_media_id,
        author="WeChat Agent",
        digest="Smoke test draft",
    )


def _submission_details(submission: WeChatDraftSubmission) -> dict[str, Any]:
    return {
        "draft_media_id": submission.draft_media_id,
        "publish_id": submission.publish_id,
        "method": submission.method,
        "status": submission.status,
        "manual_required": submission.manual_required,
        "message": submission.message,
        "screenshot_path": submission.screenshot_path,
    }


def _print_json(payload: dict[str, Any], *, stream: Any | None = None) -> None:
    stream = stream or sys.stdout
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True), file=stream)


if __name__ == "__main__":
    raise SystemExit(main())
