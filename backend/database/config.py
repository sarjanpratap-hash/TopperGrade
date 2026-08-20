"""
backend/database/config.py
SQLite + Async SQLAlchemy configuration for local development.
"""

import logging
from typing import Annotated, AsyncGenerator

import sqlalchemy as sa
from fastapi import Depends
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.ext.asyncio import (
    AsyncAttrs,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

logger = logging.getLogger("toppergrade.database")


class _DBSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    database_url: str = Field(
        default="sqlite+aiosqlite:///./toppergrade.db",
        alias="DATABASE_URL",
    )

    db_echo: bool = Field(
        default=False,
        alias="DB_ECHO",
    )


_db_settings = _DBSettings()


class Base(AsyncAttrs, DeclarativeBase):
    pass


# SQLite async engine
AsyncEngine = create_async_engine(
    _db_settings.database_url,
    echo=_db_settings.db_echo,
)


AsyncSessionLocal = async_sessionmaker(
    bind=AsyncEngine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


# SQLite doesn't need sync engine for now
SyncEngine = None


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


DBSession = Annotated[AsyncSession, Depends(get_db)]


async def connect_db() -> None:
    async with AsyncEngine.connect() as conn:
        await conn.execute(sa.text("SELECT 1"))

    logger.info("Database connected successfully.")


async def disconnect_db() -> None:
    await AsyncEngine.dispose()

    logger.info("Database disconnected.")