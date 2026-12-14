from collections.abc import AsyncIterator
from unittest.mock import MagicMock, AsyncMock

import pytest
from pytest import MonkeyPatch
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from src.database.session import get_db
from src.main import app


@pytest.fixture
def db_unavailable(client: AsyncClient, monkeypatch: MonkeyPatch) -> None:
    mock_db = MagicMock(spec=AsyncSession)
    mock_db.execute = AsyncMock(side_effect=OSError())

    async def override_get_db() -> AsyncIterator[MagicMock]:
        yield mock_db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_get_db)


async def test_get_health(client: AsyncClient):
    response = await client.get("/health")

    assert response.status_code == 200
    data = response.json()
    assert data == {"status": "ok", "database": "ok"}


async def test_head_health(client: AsyncClient):
    response = await client.head("/health")

    assert response.status_code == 200


async def test_get_health_returns_503_when_db_unavailable(
    client: AsyncClient, db_unavailable: None
):
    response = await client.get("/health")

    assert response.status_code == 503
    data = response.json()
    assert data == {"detail": "Database unavailable"}


async def test_head_health_returns_503_when_db_unavailable(
    client: AsyncClient, db_unavailable: None
):
    response = await client.head("/health")

    assert response.status_code == 503
