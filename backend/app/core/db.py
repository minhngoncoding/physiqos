"""Database connection: one engine for the whole app, configured from the environment."""

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase


class DbSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Default = the local docker compose database (dev-only credentials).
    database_url: str = "postgresql+psycopg://physiqos:physiqos@localhost:5433/physiqos"


class Base(DeclarativeBase):
    """Every table model inherits from this, so Alembic sees them all in Base.metadata."""


def get_engine():
    return create_engine(DbSettings().database_url)
