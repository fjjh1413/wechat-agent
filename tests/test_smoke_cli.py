import asyncio
import json
from typing import Any

import pytest

from wechat_agent.config import Settings
from wechat_agent.domain import WeChatDraftArticle
from wechat_agent.smoke import (
    WeChatAPISmokeOptions,
    main,
    run_chrome_dry_run_smoke,
    run_wechat_api_smoke,
)
from wechat_agent.wechat.publisher import WeChatDraftSubmission


def test_mock_wechat_api_smoke_runs_token_draft_publish_status_sequence() -> None:
    result = asyncio.run(run_wechat_api_smoke(WeChatAPISmokeOptions(mode="mock")))

    assert result.ok is True
    assert result.name == "wechat-api-mock"
    assert result.steps == ["token", "draft", "publish-submit", "publish-status"]
    assert result.details["draft_media_id"] == "mock-draft-media-id"
    assert result.details["publish_id"] == "mock-publish-id"


def test_real_wechat_api_smoke_rejects_publish_without_draft_before_network() -> None:
    with pytest.raises(RuntimeError, match="--allow-publish requires --allow-create-draft"):
        asyncio.run(
            run_wechat_api_smoke(
                WeChatAPISmokeOptions(mode="real", allow_publish=True),
                settings=Settings(),
            )
        )


def test_chrome_dry_run_smoke_forces_no_save(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    class FakeFallback:
        async def submit(self, article: WeChatDraftArticle) -> WeChatDraftSubmission:
            captured["article"] = article
            return WeChatDraftSubmission(
                draft_media_id="browser-draft:test",
                method="browser",
                status="dry_run",
                manual_required=False,
            )

    def fake_build_browser_draft_fallback(**kwargs: Any) -> FakeFallback:
        captured.update(kwargs)
        return FakeFallback()

    monkeypatch.setattr(
        "wechat_agent.smoke.build_browser_draft_fallback",
        fake_build_browser_draft_fallback,
    )

    result = asyncio.run(
        run_chrome_dry_run_smoke(settings=Settings(wechat_browser_allow_save=True))
    )

    assert result.ok is True
    assert result.name == "chrome-dry-run"
    assert captured["allow_save"] is False
    assert captured["article"].title == "WeChat Agent Chrome Dry Run"
    assert result.details["status"] == "dry_run"


def test_smoke_cli_prints_json_for_mock_wechat_api(capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = main(["wechat-api", "--mode", "mock"])

    captured = capsys.readouterr()
    body = json.loads(captured.out)
    assert exit_code == 0
    assert body["ok"] is True
    assert body["name"] == "wechat-api-mock"
