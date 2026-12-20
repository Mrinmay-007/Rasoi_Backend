from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Parent of every table class in models.py."""


def normalise_url(url: str) -> str:
    """Normalise PostgreSQL hosting URLs and leave SQLite URLs unchanged."""
    for old in ("postgres://", "postgresql://"):
        if url.startswith(old):
            return "postgresql+psycopg://" + url[len(old):]
    return url
