from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Parent of every table class in models.py."""


def normalise_url(url: str) -> str:
    """Accept hosting-provider PostgreSQL URLs (postgres:// or postgresql://) and select the psycopg 3 driver."""
    for old in ("postgres://", "postgresql://"):
        if url.startswith(old):
            return "postgresql+psycopg://" + url[len(old):]
    return url
