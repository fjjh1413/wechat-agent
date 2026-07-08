from fastapi.testclient import TestClient

from wechat_agent.agent.dependencies import get_article_generator
from wechat_agent.api.app import create_app
from wechat_agent.domain import (
    ArticleDraftRequest,
    ResearchRequest,
    ResearchResponse,
    SourceDocument,
    WeChatDraftArticle,
)
from wechat_agent.research.dependencies import get_research_service


class FakeResearchService:
    def __init__(self) -> None:
        self.calls: list[ResearchRequest] = []

    async def research(self, request: ResearchRequest) -> ResearchResponse:
        self.calls.append(request)
        source = SourceDocument(
            url="https://example.com/source",
            title="Source title",
            content="Source content for generation",
            credibility_score=0.88,
        )
        return ResearchResponse(
            provider=request.provider,
            query_count=len(request.queries),
            sources=[source],
        )


class FakeArticleGenerator:
    def __init__(self) -> None:
        self.calls: list[tuple[ArticleDraftRequest, str]] = []

    async def generate(self, request: ArticleDraftRequest, *, model: str) -> WeChatDraftArticle:
        self.calls.append((request, model))
        return WeChatDraftArticle(
            title="Generated draft",
            digest="Generated digest",
            content="<p>Generated body</p>",
            thumb_media_id=request.thumb_media_id,
            author=request.author,
        )


def test_research_sources_route_returns_provider_results(attach_test_database) -> None:
    app = create_app()
    attach_test_database(app)
    fake_research = FakeResearchService()
    app.dependency_overrides[get_research_service] = lambda: fake_research
    client = TestClient(app)

    response = client.post(
        "/research/sources",
        json={
            "queries": ["AI workflow"],
            "provider": "firecrawl",
            "max_results": 2,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "firecrawl"
    assert body["query_count"] == 1
    assert body["sources"][0]["title"] == "Source title"
    assert fake_research.calls[0].max_results == 2


def test_article_draft_route_fetches_sources_when_research_queries_are_provided(
    attach_test_database,
) -> None:
    app = create_app()
    attach_test_database(app)
    fake_research = FakeResearchService()
    fake_generator = FakeArticleGenerator()
    app.dependency_overrides[get_research_service] = lambda: fake_research
    app.dependency_overrides[get_article_generator] = lambda: fake_generator
    client = TestClient(app)

    response = client.post(
        "/articles/drafts",
        json={
            "topic": "AI workflow",
            "thumb_media_id": "cover-media-id",
            "research_queries": ["AI workflow latest"],
            "research_provider": "exa",
            "research_max_results": 4,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["source_count"] == 1
    assert fake_research.calls[0].provider == "exa"
    assert fake_research.calls[0].max_results == 4
    assert fake_generator.calls[0][0].sources[0].title == "Source title"
