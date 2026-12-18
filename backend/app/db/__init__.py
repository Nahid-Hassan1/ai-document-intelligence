from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from ..config import app_settings
from .models import Base


@lru_cache
def get_engine(url: str | None = None) -> Engine:
    return create_engine(url or app_settings().database_url, pool_pre_ping=True, pool_size=10, max_overflow=20)


def session_factory(engine: Engine | None = None) -> sessionmaker[Session]:
    return sessionmaker(bind=engine or get_engine(), expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request."""
    with session_factory()() as session:
        yield session


def init_db(engine: Engine | None = None) -> None:
    """Create the pgvector extension and all tables (idempotent). Alembic handles later changes."""
    engine = engine or get_engine()
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(engine)
