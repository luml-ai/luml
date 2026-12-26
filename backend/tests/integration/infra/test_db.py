import asyncio
import time
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

import httpx2
import pytest
from luml.handlers.api_keys import APIKeyHandler
from luml.infra.db import create_database_engine
from luml.repositories.base import RepositoryBase
from luml.repositories.users import UserRepository
from luml.schemas.user import CreateUser, UpdateUserAPIKey
from luml.service import AppService
from luml.settings import config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

API_KEY = "dfs_valid-key"


@pytest.fixture
async def api_key(engine: AsyncEngine, new_user: CreateUser) -> None:
    users = UserRepository(engine)
    user = await users.create_user(new_user)
    await users.create_user_api_key(
        UpdateUserAPIKey(
            id=user.id, hashed_api_key=APIKeyHandler()._get_key_hash(API_KEY)
        )
    )


@asynccontextmanager
async def backend(
    monkeypatch: pytest.MonkeyPatch, **settings: float
) -> AsyncGenerator[tuple[AsyncEngine, httpx2.AsyncClient]]:
    engine = create_database_engine(config.model_copy(update=settings))
    monkeypatch.setattr(
        RepositoryBase, "_get_session", lambda self: AsyncSession(engine)
    )
    try:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=AppService()), base_url="http://test"
        ) as client:
            yield engine, client
    finally:
        await engine.dispose()


class TestDatabaseEngine:
    validate = "/v1/auth/api-keys/validate"
    authorization = {"Authorization": f"Bearer {API_KEY}"}

    @pytest.mark.usefixtures("api_key")
    async def test_a_get_with_a_valid_api_key_gets_503_while_every_connection_is_busy(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        async with backend(
            monkeypatch,
            POSTGRESQL_POOL_SIZE=1,
            POSTGRESQL_MAX_OVERFLOW=0,
            POSTGRESQL_POOL_TIMEOUT_SECONDS=0.2,
        ) as (engine, client):
            async with engine.connect():
                started = time.monotonic()
                refused = await client.get(self.validate, headers=self.authorization)
                waited = time.monotonic() - started
            retried = await client.get(self.validate, headers=self.authorization)

        assert refused.status_code == 503
        assert refused.json() == {"detail": "The server is busy"}
        assert 0.2 <= waited < 2
        assert retried.status_code == 204

    @pytest.mark.usefixtures("api_key")
    @pytest.mark.parametrize(
        ("method", "path", "request_args"),
        [
            pytest.param(
                "GET", validate, {"headers": authorization}, id="authentication"
            ),
            pytest.param(
                "POST",
                "/v1/auth/signin",
                {"json": {"email": "ann@example.com", "password": "password"}},
                id="route",
            ),
        ],
    )
    async def test_a_query_longer_than_the_statement_timeout_gets_504(
        self,
        engine: AsyncEngine,
        monkeypatch: pytest.MonkeyPatch,
        method: str,
        path: str,
        request_args: dict[str, Any],
    ) -> None:
        serving = backend(monkeypatch, POSTGRESQL_STATEMENT_TIMEOUT_SECONDS=0.2)
        async with serving as (_, client), engine.begin() as locking:
            await locking.execute(text("LOCK TABLE users IN ACCESS EXCLUSIVE MODE"))
            async with asyncio.timeout(5):
                response = await client.request(method, path, **request_args)

        assert response.status_code == 504
        assert response.json() == {"detail": "The request took too long"}

    async def test_backend_queries_are_cancelled_after_30_seconds_by_default(
        self, database_dsn: str
    ) -> None:
        engine = create_database_engine(config)
        try:
            async with engine.connect() as connection:
                timeout = await connection.scalar(text("SHOW statement_timeout"))
        finally:
            await engine.dispose()

        assert timeout == "30s"

    async def test_the_longest_accepted_statement_timeout_is_accepted_by_postgres(
        self, database_dsn: str
    ) -> None:
        engine = create_database_engine(
            config.model_copy(
                update={"POSTGRESQL_STATEMENT_TIMEOUT_SECONDS": 2147483.0}
            )
        )
        try:
            async with engine.connect() as connection:
                timeout = await connection.scalar(text("SHOW statement_timeout"))
        finally:
            await engine.dispose()

        assert timeout == "2147483s"
