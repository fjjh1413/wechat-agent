from fastapi.testclient import TestClient

from wechat_agent.agent.dependencies import get_article_generator
from wechat_agent.api.app import create_app
from wechat_agent.domain import ArticleDraftRequest, WeChatDraftArticle


class FakeArticleGenerator:
    def __init__(self) -> None:
        self.calls: list[tuple[ArticleDraftRequest, str]] = []

    async def generate(self, request: ArticleDraftRequest, *, model: str) -> WeChatDraftArticle:
        self.calls.append((request, model))
        return WeChatDraftArticle(
            title=f"{request.topic}: draft",
            digest="Structured draft digest",
            content="<p>Structured draft body</p>",
            thumb_media_id=request.thumb_media_id,
            author=request.author,
        )


def test_article_draft_route_uses_requested_model(attach_test_database) -> None:
    app = create_app()
    attach_test_database(app)
    fake_generator = FakeArticleGenerator()
    app.dependency_overrides[get_article_generator] = lambda: fake_generator
    client = TestClient(app)

    response = client.post(
        "/articles/drafts",
        json={
            "topic": "AI workflow",
            "thumb_media_id": "cover-media-id",
            "author": "Codex",
            "model": "anthropic/claude-sonnet-4",
            "sources": [],
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["model"] == "anthropic/claude-sonnet-4"
    assert body["source_count"] == 0
    assert body["article"]["title"] == "AI workflow: draft"
    assert fake_generator.calls[0][1] == "anthropic/claude-sonnet-4"


def test_article_draft_route_falls_back_to_default_model(attach_test_database) -> None:
    app = create_app()
    attach_test_database(app)
    fake_generator = FakeArticleGenerator()
    app.dependency_overrides[get_article_generator] = lambda: fake_generator
    client = TestClient(app)

    response = client.post(
        "/articles/drafts",
        json={
            "topic": "AI workflow",
            "thumb_media_id": "cover-media-id",
            "sources": [],
        },
    )

    assert response.status_code == 200
    assert response.json()["model"] == "openai/gpt-5-mini"
    assert fake_generator.calls[0][1] == "openai/gpt-5-mini"
