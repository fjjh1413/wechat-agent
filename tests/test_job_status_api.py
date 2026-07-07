from collections.abc import Iterator

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from wechat_agent.api.app import create_app
from wechat_agent.persistence.dependencies import get_db_session
from wechat_agent.persistence.models import Base


def build_job_client() -> TestClient:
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
    return TestClient(app)


def test_create_and_get_job() -> None:
    client = build_job_client()

    create_response = client.post(
        "/jobs",
        json={
            "topic": "AI publishing workflow",
            "model": "openai/gpt-5-mini",
            "search_provider": "tavily",
        },
    )

    assert create_response.status_code == 201
    created = create_response.json()
    assert created["id"]
    assert created["topic"] == "AI publishing workflow"
    assert created["status"] == "created"
    assert created["model"] == "openai/gpt-5-mini"
    assert created["search_provider"] == "tavily"
    assert created["created_at"]
    assert created["updated_at"]
    assert created["completed_at"] is None

    get_response = client.get(f"/jobs/{created['id']}")

    assert get_response.status_code == 200
    assert get_response.json()["id"] == created["id"]


def test_list_jobs_returns_paginated_jobs_filtered_by_status() -> None:
    client = build_job_client()
    first = client.post("/jobs", json={"topic": "First topic"}).json()
    second = client.post("/jobs", json={"topic": "Second topic"}).json()
    client.patch(f"/jobs/{second['id']}/status", json={"status": "researching"})

    response = client.get("/jobs", params={"status": "created", "page": 1, "page_size": 10})

    assert response.status_code == 200
    body = response.json()
    assert body["pagination"] == {
        "page": 1,
        "page_size": 10,
        "total_items": 1,
        "total_pages": 1,
    }
    assert [job["id"] for job in body["data"]] == [first["id"]]


def test_job_status_transition_allows_next_valid_state() -> None:
    client = build_job_client()
    created = client.post("/jobs", json={"topic": "AI publishing workflow"}).json()

    response = client.patch(
        f"/jobs/{created['id']}/status",
        json={"status": "researching"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "researching"
    assert body["completed_at"] is None


def test_job_status_transition_rejects_invalid_jump() -> None:
    client = build_job_client()
    created = client.post("/jobs", json={"topic": "AI publishing workflow"}).json()

    response = client.patch(
        f"/jobs/{created['id']}/status",
        json={"status": "published"},
    )

    assert response.status_code == 409
    assert "Cannot transition job" in response.json()["detail"]


def test_job_status_transition_marks_terminal_states_completed() -> None:
    client = build_job_client()
    created = client.post("/jobs", json={"topic": "AI publishing workflow"}).json()

    response = client.patch(
        f"/jobs/{created['id']}/status",
        json={"status": "failed", "error_message": "No usable sources found"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "failed"
    assert body["error_message"] == "No usable sources found"
    assert body["completed_at"]
