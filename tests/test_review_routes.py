from collections.abc import Iterator

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from wechat_agent.api.app import create_app
from wechat_agent.domain import WeChatDraftArticle
from wechat_agent.persistence.dependencies import get_db_session
from wechat_agent.persistence.models import ArticleStatus, AuditLogRecord, Base, JobStatus
from wechat_agent.persistence.repositories import ArticleRepository, JobRepository


def build_review_client() -> tuple[TestClient, sessionmaker[Session], str, str]:
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    with session_factory() as session:
        job = JobRepository(session).create_job(topic="AI workflow")
        article = ArticleRepository(session).create_article(
            article=WeChatDraftArticle(
                title="AI workflow draft",
                content="<p>Draft body</p>",
                thumb_media_id="cover-media-id",
            ),
            sources=[],
            job_id=job.id,
        )
        article.status = ArticleStatus.IN_REVIEW
        job_id = job.id
        article_id = article.id
        session.commit()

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
    return TestClient(app), session_factory, job_id, article_id


def test_review_route_approves_and_locks_article() -> None:
    client, session_factory, job_id, article_id = build_review_client()

    approve = client.post(
        f"/articles/{article_id}/reviews",
        json={
            "action": "approve",
            "reviewer": "editor@example.com",
            "comment": "Ready",
        },
    )
    lock = client.post(
        f"/articles/{article_id}/reviews",
        json={
            "action": "lock",
            "reviewer": "editor@example.com",
        },
    )

    assert approve.status_code == 200
    assert approve.json()["article_status"] == "approved"
    assert lock.status_code == 200
    assert lock.json()["article_status"] == "locked"
    with session_factory() as session:
        article = ArticleRepository(session).get_article(article_id)
        job = JobRepository(session).get_job(job_id)
        audit_actions = [record.action for record in session.scalars(select(AuditLogRecord)).all()]
    assert article is not None
    assert article.status == ArticleStatus.LOCKED
    assert job is not None
    assert job.status == JobStatus.APPROVED
    assert audit_actions == ["article.review.approve", "article.review.lock"]


def test_review_route_rejects_article_to_needs_revision() -> None:
    client, session_factory, job_id, article_id = build_review_client()

    response = client.post(
        f"/articles/{article_id}/reviews",
        json={
            "action": "reject",
            "reviewer": "editor@example.com",
            "comment": "Missing source attribution",
        },
    )

    assert response.status_code == 200
    assert response.json()["article_status"] == "rejected"
    with session_factory() as session:
        job = JobRepository(session).get_job(job_id)
    assert job is not None
    assert job.status == JobStatus.NEEDS_REVISION
    assert job.error_message == "Missing source attribution"


def test_editing_locked_article_invalidates_approval() -> None:
    client, session_factory, job_id, article_id = build_review_client()
    client.post(
        f"/articles/{article_id}/reviews",
        json={"action": "approve", "reviewer": "editor@example.com"},
    )
    client.post(
        f"/articles/{article_id}/reviews",
        json={"action": "lock", "reviewer": "editor@example.com"},
    )

    response = client.patch(
        f"/articles/{article_id}",
        json={
            "content": "<p>Edited draft body</p>",
            "reviewer": "writer@example.com",
            "comment": "Fix wording",
        },
    )

    assert response.status_code == 200
    assert response.json()["article_status"] == "needs_revision"
    with session_factory() as session:
        article = ArticleRepository(session).get_article(article_id)
        job = JobRepository(session).get_job(job_id)
    assert article is not None
    assert article.status == ArticleStatus.NEEDS_REVISION
    assert job is not None
    assert job.status == JobStatus.NEEDS_REVISION


def test_lock_requires_current_content_approval() -> None:
    client, _session_factory, _job_id, article_id = build_review_client()
    client.post(
        f"/articles/{article_id}/reviews",
        json={"action": "approve", "reviewer": "editor@example.com"},
    )
    client.patch(
        f"/articles/{article_id}",
        json={
            "content": "<p>Edited after approval</p>",
            "reviewer": "writer@example.com",
        },
    )

    response = client.post(
        f"/articles/{article_id}/reviews",
        json={"action": "lock", "reviewer": "editor@example.com"},
    )

    assert response.status_code == 409
    assert "current approved content" in response.json()["detail"]
