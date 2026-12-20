"""Alembic environment: one migration history for the whole database.
The app never calls create_all() or ALTER TABLE itself; every schema change is a file in versions/."""
from alembic import context
from sqlalchemy import text

from database import models  # noqa: F401  (importing registers every table on Base.metadata)
from database.base import Base
from database.session import engine

LOCK_ID = 727_001  # any fixed number; makes two servers starting together run migrations one after the other


def run_migrations_online() -> None:
    with engine.connect() as connection:
        is_postgresql = engine.dialect.name == "postgresql"
        if is_postgresql:
            connection.execute(text("SELECT pg_advisory_lock(:id)"), {"id": LOCK_ID})
            connection.commit()
        try:
            context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
            with context.begin_transaction():
                context.run_migrations()
        finally:
            if is_postgresql:
                connection.rollback()
                connection.execute(text("SELECT pg_advisory_unlock(:id)"), {"id": LOCK_ID})
                connection.commit()


if context.is_offline_mode():
    raise RuntimeError("Offline (--sql) mode is not supported; run migrations against a live database")
run_migrations_online()
