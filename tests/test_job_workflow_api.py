from collections.abc import Iterator

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from wechat_agent.agent.dependencies import get_article_generator
from wechat_agent.agent.draft_generator import ArticleGenerationError
from wechat_agent.api.app import create_app
from wechat_agent.domain import (
    ArticleDraftRequest,
    ResearchRequest,
    ResearchResponse,
    SourceDocument,
    WeChatDraftArticle,
)
from wechat_agent.persistence.dependencies import get_db_session
from wechat_agent.persistence.models import Base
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


class FailingArticleGenerator(FakeArticleGenerator):
    async def generate(self, request: ArticleDraftRequest, *, model: str) -> WeChatDraftArticle:
        raise ArticleGenerationError("LLM unavailable")


def build_workflow_client(
    fake_research: FakeResearchService,
    fake_generator: FakeArticleGenerator,
) -> TestClient:
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db_session() -> Iterator[Session]:
        with session_factory() as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    app = create_app()
    app.dependency_overrides[get_db_session] = override_db_session
    app.dependency_overrides[get_research_service] = lambda: fake_research
    app.dependency_overrides[get_article_generator] = lambda: fake_generator
    return TestClient(app)


def test_run_job_endpoint_researches_drafts_and_returns_reviewing_job() -> None:
    fake_research = FakeResearchService()
    fake_generator = FakeArticleGenerator()
    client = build_workflow_client(fake_research, fake_generator)
    created = client.post(
        "/jobs",
        json={
            "topic": "AI workflow",
            "model": "openai/gpt-5-mini",
            "search_provider": "firecrawl",
        },
    ).json()

    response = client.post(
        f"/jobs/{created['id']}/runs",
        json={
            "thumb_media_id": "cover-media-id",
            "author": "Codex",
            "research_queries": ["AI workflow latest"],
            "research_max_results": 2,
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["job"]["id"] == created["id"]
    assert body["job"]["status"] == "reviewing"
    assert body["article_id"]
    assert body["source_count"] == 1
    assert body["model"] == "openai/gpt-5-mini"
    assert fake_research.calls[0].provider == "firecrawl"
    assert fake_generator.calls[0][0].sources[0].title == "Source title"

    get_response = client.get(f"/jobs/{created['id']}")
    assert get_response.json()["status"] == "reviewing"


def test_run_job_endpoint_rejects_published_job() -> None:
    client = build_workflow_client(FakeResearchService(), FakeArticleGenerator())
    created = client.post("/jobs", json={"topic": "AI workflow"}).json()
    for next_status in ["drafting", "reviewing", "approved", "publishing", "published"]:
        client.patch(f"/jobs/{created['id']}/status", json={"status": next_status})

    response = client.post(
        f"/jobs/{created['id']}/runs",
        json={"thumb_media_id": "cover-media-id"},
    )

    assert response.status_code == 409
    assert "resumable" in response.json()["detail"]


def test_run_job_endpoint_persists_failed_status_when_generation_fails() -> None:
    client = build_workflow_client(FakeResearchService(), FailingArticleGenerator())
    created = client.post("/jobs", json={"topic": "AI workflow"}).json()

    response = client.post(
        f"/jobs/{created['id']}/runs",
        json={"thumb_media_id": "cover-media-id"},
    )

    assert response.status_code == 502
    assert response.json()["detail"] == "LLM unavailable"

    get_response = client.get(f"/jobs/{created['id']}")
    body = get_response.json()
    assert body["status"] == "failed"
    assert body["error_message"] == "LLM unavailable"
