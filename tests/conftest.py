from collections.abc import Callable, Iterator

import pytest
from fastapi import FastAPI
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from wechat_agent.config import get_settings
from wechat_agent.persistence.dependencies import get_db_session
from wechat_agent.persistence.models import Base


@pytest.fixture(autouse=True)
def disable_api_auth_for_existing_tests(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("API_AUTH_ENABLED", "false")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def attach_test_database() -> Callable[[FastAPI], sessionmaker[Session]]:
    def attach(app: FastAPI) -> sessionmaker[Session]:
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

        app.dependency_overrides[get_db_session] = override_db_session
        return session_factory

    return attach
