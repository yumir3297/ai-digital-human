from __future__ import annotations

from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractAsyncContextManager

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.db import session as db_session

SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]


def get_db_session_factory() -> SessionFactory:
    """Return the process session factory; override this dependency in tests."""
    return db_session.AsyncSessionLocal


async def get_db_session(
    session_factory: SessionFactory = Depends(get_db_session_factory),
) -> AsyncGenerator[AsyncSession, None]:
    async with session_factory() as session:
        yield session


def get_stream_db_session_factory(
    request: Request,
    session_factory: SessionFactory = Depends(get_db_session_factory),
) -> SessionFactory:
    """Return the SSE session factory only when dependency overrides agree.

    SSE streams obtain their owned session exclusively from
    ``get_db_session_factory``. Routes that override ``get_db_session``
    without also overriding ``get_db_session_factory`` would otherwise
    silently fall back to the global default database for long-lived streams.
    Reject that inconsistent configuration explicitly instead of connecting
    to a real database. If tests override both dependencies, they are
    responsible for routing both to the same isolated test factory; SSE only
    trusts ``get_db_session_factory`` and never introspects arbitrary
    override callables.
    """
    overrides = getattr(request.app, "dependency_overrides", {}) or {}
    if get_db_session in overrides and get_db_session_factory not in overrides:
        raise RuntimeError(
            "get_db_session override is not used by SSE streams; "
            "override get_db_session_factory consistently"
        )
    return session_factory


def get_app_settings() -> Settings:
    return get_settings()
