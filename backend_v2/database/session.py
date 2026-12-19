"""The one database engine and session factories for the whole backend (admin and user_app share them)."""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from share.config import get_settings

from .base import normalise_url

_s = get_settings()
_url = normalise_url(_s.database_url.strip())
if not _url.startswith("postgresql"):
    raise RuntimeError("Set DATABASE_URL to a PostgreSQL connection URL (see backend/.env.example)")

# pool_pre_ping is off on purpose: it costs one extra round trip on every request. Connections are recycled
# every 30 minutes instead, and a dead one is replaced by the pool after the first failed use.
engine = create_engine(
    _url, pool_size=_s.db_pool_size, max_overflow=_s.db_max_overflow, pool_pre_ping=False, pool_recycle=1800,
    pool_use_lifo=True,
    connect_args={"options": f"-c statement_timeout={_s.db_statement_timeout_ms}", "connect_timeout": 10},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

# Read-only requests do not need BEGIN / ROLLBACK: AUTOCOMMIT removes two round trips per request.
read_engine = engine.execution_options(isolation_level="AUTOCOMMIT")
ReadSession = sessionmaker(bind=read_engine, autoflush=False, expire_on_commit=False)


def get_db():
    """FastAPI dependency for endpoints that write: one session (one transaction) per request, always closed."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_read_db():
    """FastAPI dependency for read-only endpoints (no transaction overhead). Never write through this session."""
    db = ReadSession()
    try:
        yield db
    finally:
        db.close()
