from collections.abc import Iterator

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from wechat_agent.api.app import create_app, validate_runtime_settings
from wechat_agent.config import Settings, get_settings
from wechat_agent.persistence.dependencies import get_db_session
from wechat_agent.persistence.models import AuditLogRecord, Base


def build_secured_client() -> tuple[TestClient, sessionmaker[Session]]:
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
    app.dependency_overrides[get_settings] = lambda: Settings(
        api_auth_enabled=True,
        api_auth_keys="primary-secret,secondary-secret",
    )
    app.dependency_overrides[get_db_session] = override_db_session
    return TestClient(app), session_factory


def test_health_remains_public_when_api_auth_is_enabled() -> None:
    client, _session_factory = build_secured_client()

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]


def test_protected_routes_require_valid_api_key() -> None:
    client, _session_factory = build_secured_client()

    missing = client.post("/jobs", json={"topic": "Secure workflow"})
    wrong = client.post(
        "/jobs",
        json={"topic": "Secure workflow"},
        headers={"X-API-Key": "wrong-secret"},
    )

    assert missing.status_code == 401
    assert wrong.status_code == 401


def test_rate_limit_blocks_repeated_requests() -> None:
    client = TestClient(
        create_app(
            Settings(
                api_auth_enabled=False,
                api_rate_limit_enabled=True,
                api_rate_limit_requests=2,
                api_rate_limit_window_seconds=60,
            )
        )
    )

    first = client.get("/openapi.json")
    second = client.get("/openapi.json")
    third = client.get("/openapi.json")

    assert first.status_code != 429
    assert second.status_code != 429
    assert third.status_code == 429
    assert third.json() == {"detail": "Rate limit exceeded"}
    assert third.headers["Retry-After"]
    assert third.headers["X-RateLimit-Remaining"] == "0"


def test_production_app_disables_public_openapi_docs() -> None:
    app = create_app(
        Settings(
            environment="production",
            api_auth_enabled=True,
            api_auth_keys="a" * 32,
            database_url="postgresql+psycopg://prod_user:prod_password@db:5432/wechat_agent",
            wechat_app_id="wx-app-id",
            wechat_app_secret="s" * 32,
            default_search_provider="exa",
            exa_api_key="e" * 32,
        )
    )
    client = TestClient(app)

    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404


def test_valid_api_key_allows_write_and_records_audit_log() -> None:
    client, session_factory = build_secured_client()

    response = client.post(
        "/jobs",
        json={"topic": "Secure workflow", "model": "openai/gpt-5-mini"},
        headers={"X-API-Key": "primary-secret"},
    )

    assert response.status_code == 201
    assert response.headers["X-Request-ID"]
    job_id = response.json()["id"]
    with session_factory() as session:
        audit_logs = list(session.scalars(select(AuditLogRecord)).all())

    assert len(audit_logs) == 1
    audit_log = audit_logs[0]
    assert audit_log.action == "job.create"
    assert audit_log.resource_type == "job"
    assert audit_log.resource_id == job_id
    assert audit_log.outcome == "success"
    assert audit_log.actor.startswith("api-key:")
    assert audit_log.request_id == response.headers["X-Request-ID"]
    assert "primary-secret" not in audit_log.actor
    assert audit_log.metadata_json == {"topic": "Secure workflow"}


def test_production_runtime_rejects_disabled_api_auth() -> None:
    settings = Settings(environment="production", api_auth_enabled=False)

    try:
        validate_runtime_settings(settings)
    except RuntimeError as exc:
        assert "API auth must be enabled" in str(exc)
    else:
        raise AssertionError("production startup accepted disabled API auth")


def test_production_runtime_rejects_disabled_hardening() -> None:
    settings = Settings(
        environment="production",
        api_auth_enabled=True,
        api_auth_keys="a" * 32,
        security_headers_enabled=False,
        api_rate_limit_enabled=False,
    )

    try:
        validate_runtime_settings(settings)
    except RuntimeError as exc:
        message = str(exc)
        assert "SECURITY_HEADERS_ENABLED must be true" in message
        assert "API_RATE_LIMIT_ENABLED must be true" in message
    else:
        raise AssertionError("production startup accepted disabled hardening")
