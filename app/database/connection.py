"""Database engine, session management, and read-only execution helpers."""

from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_engine: Engine | None = None
_SessionLocal: sessionmaker[Session] | None = None


def build_engine(database_url: str | None = None) -> Engine:
    """Create a SQLAlchemy engine for the configured database URL."""
    settings = get_settings()
    url = (database_url or settings.database_url).strip()
    if not url:
        raise RuntimeError(
            "DATABASE_URL is not configured. Set DATABASE_URL in .env to connect to PostgreSQL."
        )

    connect_args: dict[str, object] = {}
    if url.startswith("postgresql"):
        connect_args["connect_timeout"] = 5

    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
        connect_args=connect_args,
    )


def get_engine() -> Engine:
    """Return singleton SQLAlchemy engine."""
    global _engine
    if _engine is None:
        _engine = build_engine()
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return singleton sessionmaker."""
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(
            bind=get_engine(),
            autocommit=False,
            autoflush=False,
            expire_on_commit=False,
        )
    return _SessionLocal


def reset_engine() -> None:
    """Dispose and reset cached engine (useful in tests)."""
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionLocal = None


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency providing a database session."""
    factory = get_session_factory()
    db = factory()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def readonly_session(
    session_factory: sessionmaker[Session] | None = None,
    timeout_seconds: int = 10,
) -> Generator[Session, None, None]:
    """Context manager enforcing read-only transaction and statement timeout."""
    factory = session_factory or get_session_factory()
    session = factory()
    try:
        dialect = session.bind.dialect.name if session.bind else ""
        if dialect == "postgresql":
            session.execute(text("SET TRANSACTION READ ONLY"))
            session.execute(
                text("SET LOCAL statement_timeout = :timeout_ms"),
                {"timeout_ms": int(timeout_seconds * 1000)},
            )
        yield session
    finally:
        session.rollback()
        session.close()


def check_db_connection() -> tuple[bool, str]:
    """Verify database connectivity by executing SELECT 1."""
    settings = get_settings()
    if not settings.is_database_configured:
        return False, "DATABASE_URL is not configured"
    try:
        engine = get_engine()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, "connected"
    except Exception as exc:
        logger.warning("Database health check failed: %s", exc)
        return False, str(exc)
