"""SQLAlchemy 2.0 session and engine lifecycle."""

from collections.abc import Generator
from typing import Any

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    """Declarative base for ORM models."""


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def init_db(database_url: str | None = None) -> sessionmaker[Session]:
    """Initialize SQLAlchemy engine, enforce SQLite FKs, and create tables."""
    global _engine, _session_factory
    url = database_url or get_settings().database_url
    connect_args: dict[str, Any] = (
        {"check_same_thread": False} if url.startswith("sqlite") else {}
    )
    _engine = create_engine(url, connect_args=connect_args, future=True)

    if url.startswith("sqlite"):

        @event.listens_for(_engine, "connect")
        def _enable_foreign_keys(dbapi_conn: Any, _record: Any) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    _session_factory = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=_engine)
    return _session_factory


def get_db() -> Generator[Session, None, None]:
    """Yield a database session per request."""
    if _session_factory is None:
        init_db()
    if _session_factory is None:
        msg = "Session factory not initialized."
        raise RuntimeError(msg)
    session = _session_factory()
    try:
        yield session
    finally:
        session.close()
