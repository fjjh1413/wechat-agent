import pytest
from fastapi.testclient import TestClient

from wechat_agent.api.app import create_app
from wechat_agent.config import Settings, get_settings
from wechat_agent.domain import WeChatDraftArticle
from wechat_agent.wechat.publisher import WeChatDraftSubmission


class FakeDraftPublisher:
    def __init__(self) -> None:
        self.calls: list[tuple[WeChatDraftArticle, bool]] = []

    async def submit(
        self,
        article: WeChatDraftArticle,
        *,
        publish: bool = False,
    ) -> WeChatDraftSubmission:
        self.calls.append((article, publish))
        return WeChatDraftSubmission(
            draft_media_id="draft-media-id",
            publish_id="publish-id" if publish else None,
        )


def test_health_route_returns_ok() -> None:
    client = TestClient(create_app())

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_create_draft_blocks_direct_publish_without_workflow_approval(
    attach_test_database,
) -> None:
    app = create_app()
    attach_test_database(app)
    client = TestClient(app)

    response = client.post(
        "/wechat/drafts",
        json={
            "publish": True,
            "human_reviewed": False,
            "article": {
                "title": "Draft title",
                "content": "<p>content</p>",
                "thumb_media_id": "cover-media-id",
            },
        },
    )

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Publishing requires an approved and locked workflow article"
    )


def test_create_draft_uses_configured_wechat_publisher(
    monkeypatch: pytest.MonkeyPatch,
    attach_test_database,
) -> None:
    fake_publisher = FakeDraftPublisher()
    app = create_app()
    attach_test_database(app)
    app.dependency_overrides[get_settings] = lambda: Settings(
        wechat_app_id="appid",
        wechat_app_secret="secret",
        human_review_required=False,
    )
    monkeypatch.setattr(
        "wechat_agent.api.routes.build_wechat_publisher",
        lambda _settings: fake_publisher,
    )
    client = TestClient(app)

    response = client.post(
        "/wechat/drafts",
        json={
            "publish": True,
            "article": {
                "title": "Draft title",
                "content": "<p>content</p>",
                "thumb_media_id": "cover-media-id",
            },
        },
    )

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Publishing requires an approved and locked workflow article"
    )
    assert fake_publisher.calls == []


def test_create_draft_uses_configured_wechat_publisher_for_draft_only(
    monkeypatch: pytest.MonkeyPatch,
    attach_test_database,
) -> None:
    fake_publisher = FakeDraftPublisher()
    app = create_app()
    attach_test_database(app)
    app.dependency_overrides[get_settings] = lambda: Settings(
        wechat_app_id="appid",
        wechat_app_secret="secret",
        human_review_required=False,
    )
    monkeypatch.setattr(
        "wechat_agent.api.routes.build_wechat_publisher",
        lambda _settings: fake_publisher,
    )
    client = TestClient(app)

    response = client.post(
        "/wechat/drafts",
        json={
            "article": {
                "title": "Draft title",
                "content": "<p>content</p>",
                "thumb_media_id": "cover-media-id",
            },
        },
    )

    assert response.status_code == 200
    assert response.json() == {
        "draft_media_id": "draft-media-id",
        "publish_id": None,
        "method": "api",
        "status": None,
        "manual_required": False,
        "message": None,
        "screenshot_path": None,
    }
    assert fake_publisher.calls[0][0].title == "Draft title"
    assert fake_publisher.calls[0][1] is False
