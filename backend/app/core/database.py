"""Database engine and session management.

The engine is created once at import time (it opens no connection until a
query runs). `get_db` is a FastAPI dependency that hands each request a
session and guarantees it is closed afterwards.
"""

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings

# pool_pre_ping tests a pooled connection before using it, so a dropped
# Postgres connection surfaces as a clean reconnect rather than an error.
engine = create_engine(settings.database_url, pool_pre_ping=True)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    """Shared declarative base — every ORM model inherits from this."""


def get_db() -> Generator[Session, None, None]:
    """Yield a request-scoped database session, closing it when done."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
