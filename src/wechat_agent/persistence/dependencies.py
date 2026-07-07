from collections.abc import Iterator
from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session, sessionmaker

from wechat_agent.config import Settings, get_settings
from wechat_agent.persistence.database import create_db_engine, create_session_factory


@lru_cache
def get_session_factory(database_url: str) -> sessionmaker[Session]:
    engine = create_db_engine(database_url)
    return create_session_factory(engine)


def get_db_session(settings: Annotated[Settings, Depends(get_settings)]) -> Iterator[Session]:
    session_factory = get_session_factory(settings.database_url)
    with session_factory() as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
