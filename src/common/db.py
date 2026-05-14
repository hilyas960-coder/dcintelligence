"""Database engine and session management.

SQLAlchemy 2.0 patterns: typed Session, context-managed transactions,
explicit connection lifecycle.
"""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.config import settings

# Engine is a process-level singleton. Pool defaults are fine for local dev;
# we'll tune pool_size + max_overflow when we deploy.
engine: Engine = create_engine(
    str(settings.database_url),
    echo=False,           # set True to log every SQL statement (noisy but useful)
    pool_pre_ping=True,   # detect stale connections before use
    pool_recycle=3600,    # recycle connections hourly
    future=True,          # SQLAlchemy 2.0 style
)

SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
)


@contextmanager
def get_session() -> Iterator[Session]:
    """Yield a session that commits on success and rolls back on error.

    Usage:
        with get_session() as session:
            session.add(some_obj)
            # auto-commits on exit if no exception
    """
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
