"""Shared pytest fixtures for database, seeded data, and FastAPI test client."""

from datetime import date

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.models import Base
from app.database.seed import seed_database


@pytest.fixture()
def db_session_factory() -> sessionmaker[Session]:
    """Create an isolated in-memory SQLite database with schema and seeded data."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_sqlite_fk(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)

    with factory() as session:
        seed_database(session=session, reference_date=date(2026, 12, 3), seed=42, days=65)

    yield factory
    engine.dispose()
