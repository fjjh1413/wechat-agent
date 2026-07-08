from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from wechat_agent.agent.draft_generator import ArticleGenerationError
from wechat_agent.api.app import create_app
from wechat_agent.config import Settings
from wechat_agent.domain import (
    ArticleDraftRequest,
    JobRunRequest,
    ResearchRequest,
    ResearchResponse,
    SourceDocument,
    WeChatDraftArticle,
)
from wechat_agent.persistence.dependencies import get_db_session
from wechat_agent.persistence.models import Base, JobStatus
from wechat_agent.persistence.repositories import JobRepository
from wechat_agent.research.providers import ResearchProviderError
from wechat_agent.wechat.client import WeChatAPIError, WeChatErrorCategory
from wechat_agent.worker.queue import get_job_task_queue
from wechat_agent.worker.tasks import WorkerServices, is_retriable_worker_error, run_job_task


class FakeTaskQueue:
    def __init__(self) -> None:
        self.calls: list[tuple[str, JobRunRequest]] = []

    def enqueue_run_job(self, job_id: str, request: JobRunRequest) -> str:
        self.calls.append((job_id, request))
        return "celery-task-id"


class FakeResearchService:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[ResearchRequest] = []

    async def research(self, request: ResearchRequest) -> ResearchResponse:
        self.calls.append(request)
        if self.fail:
            raise ResearchProviderError("temporary research outage")
        source = SourceDocument(
            url="https://example.com/source",
            title="Source title",
            content="Source body for worker",
            credibility_score=0.9,
        )
        return ResearchResponse(
            provider=request.provider,
            query_count=len(request.queries),
            sources=[source],
        )


class FakeArticleGenerator:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[tuple[ArticleDraftRequest, str]] = []

    async def generate(self, request: ArticleDraftRequest, *, model: str) -> WeChatDraftArticle:
        self.calls.append((request, model))
        if self.fail:
            raise ArticleGenerationError("temporary model outage")
        return WeChatDraftArticle(
            title="Worker generated draft",
            digest="Worker digest",
            content="<p>Worker body</p>",
            thumb_media_id=request.thumb_media_id,
            author=request.author,
        )


def build_client_with_queue(fake_queue: FakeTaskQueue) -> TestClient:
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
    app.dependency_overrides[get_job_task_queue] = lambda: fake_queue
    return TestClient(app)


def create_file_database(tmp_path: Path) -> tuple[str, str]:
    db_path = tmp_path / "worker.sqlite3"
    database_url = f"sqlite+pysqlite:///{db_path.as_posix()}"
    engine = create_engine(database_url)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        job = JobRepository(session).create_job(
            topic="AI worker workflow",
            model="openai/gpt-5-mini",
            search_provider="tavily",
        )
        job_id = job.id
        session.commit()
    return database_url, job_id


def test_enqueue_job_task_endpoint_returns_task_id_and_does_not_run_inline() -> None:
    fake_queue = FakeTaskQueue()
    client = build_client_with_queue(fake_queue)
    created = client.post("/jobs", json={"topic": "AI workflow"}).json()

    response = client.post(
        f"/jobs/{created['id']}/tasks",
        json={
            "thumb_media_id": "cover-media-id",
            "research_queries": ["AI workflow latest"],
        },
    )

    assert response.status_code == 202
    body = response.json()
    assert body["task_id"] == "celery-task-id"
    assert body["job"]["id"] == created["id"]
    assert body["job"]["status"] == "created"
    assert fake_queue.calls[0][0] == created["id"]
    assert fake_queue.calls[0][1].thumb_media_id == "cover-media-id"


def test_enqueue_job_task_endpoint_blocks_publish_without_human_review() -> None:
    fake_queue = FakeTaskQueue()
    client = build_client_with_queue(fake_queue)
    created = client.post("/jobs", json={"topic": "AI workflow"}).json()

    response = client.post(
        f"/jobs/{created['id']}/tasks",
        json={"thumb_media_id": "cover-media-id", "publish": True},
    )

    assert response.status_code == 409
    assert "human_reviewed=true" in response.json()["detail"]
    assert fake_queue.calls == []


def test_celery_task_executes_job_workflow_in_eager_mode(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url, job_id = create_file_database(tmp_path)
    fake_research = FakeResearchService()
    fake_generator = FakeArticleGenerator()
    settings = Settings(database_url=database_url, celery_task_always_eager=True)

    def fake_services(_settings: Settings, _session: Session) -> WorkerServices:
        return WorkerServices(
            research_service=fake_research,
            article_generator=fake_generator,
            publisher=None,
        )

    monkeypatch.setattr("wechat_agent.worker.tasks.get_settings", lambda: settings)
    monkeypatch.setattr("wechat_agent.worker.tasks.build_worker_services", fake_services)
    run_job_task.app.conf.task_always_eager = True
    run_job_task.app.conf.task_eager_propagates = True

    result = run_job_task.delay(
        job_id,
        JobRunRequest(
            thumb_media_id="cover-media-id",
            author="Codex",
            research_queries=["AI workflow latest"],
        ).model_dump(mode="json"),
    )

    payload = result.get(timeout=1)
    assert payload["job_id"] == job_id
    assert payload["status"] == "reviewing"
    assert payload["article_id"]
    assert payload["source_count"] == 1
    assert fake_research.calls[0].provider == "tavily"
    assert fake_generator.calls[0][0].sources[0].title == "Source title"

    engine = create_engine(database_url)
    with Session(engine) as session:
        saved_job = JobRepository(session).get_job(job_id)
    assert saved_job is not None
    assert saved_job.status == JobStatus.REVIEWING


def test_celery_task_retries_retriable_failures(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url, job_id = create_file_database(tmp_path)
    settings = Settings(database_url=database_url)

    def fake_services(_settings: Settings, _session: Session) -> WorkerServices:
        return WorkerServices(
            research_service=FakeResearchService(fail=True),
            article_generator=FakeArticleGenerator(),
            publisher=None,
        )

    retry_calls: list[dict[str, Any]] = []

    def fake_retry(**kwargs: Any) -> None:
        retry_calls.append(kwargs)
        raise RuntimeError("retry requested")

    monkeypatch.setattr("wechat_agent.worker.tasks.get_settings", lambda: settings)
    monkeypatch.setattr("wechat_agent.worker.tasks.build_worker_services", fake_services)
    monkeypatch.setattr(run_job_task, "retry", fake_retry)
    run_job_task.request.retries = 0
    run_job_task.max_retries = 3

    with pytest.raises(RuntimeError, match="retry requested"):
        run_job_task.run(
            job_id,
            JobRunRequest(
                thumb_media_id="cover-media-id",
                research_queries=["AI workflow latest"],
            ).model_dump(mode="json"),
        )

    assert retry_calls
    assert isinstance(retry_calls[0]["exc"], ResearchProviderError)

    engine = create_engine(database_url)
    with Session(engine) as session:
        saved_job = JobRepository(session).get_job(job_id)
    assert saved_job is not None
    assert saved_job.status == JobStatus.CREATED


def test_worker_only_retries_retriable_wechat_errors() -> None:
    permission_error = WeChatAPIError(
        "api unauthorized",
        errcode=48001,
        category=WeChatErrorCategory.PERMISSION,
        retriable=False,
    )
    server_error = WeChatAPIError(
        "system busy",
        errcode=-1,
        category=WeChatErrorCategory.SERVER,
        retriable=True,
    )

    assert is_retriable_worker_error(permission_error) is False
    assert is_retriable_worker_error(server_error) is True
