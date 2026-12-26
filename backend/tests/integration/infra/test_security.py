import httpx2
import pytest
from luml.handlers.api_keys import APIKeyHandler
from luml.handlers.satellites import SatelliteHandler
from luml.repositories.base import RepositoryBase
from luml.repositories.satellites import SatelliteRepository
from luml.repositories.users import UserRepository
from luml.schemas.satellite import SatelliteCreate
from luml.schemas.user import UpdateUserAPIKey
from luml.service import AppService
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from tests.support.rate_limits import stored_keys
from tests.support.seeds import OrbitFixtureData


def bearer(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


class TestJWTAuthenticationBackend:
    async def test_unknown_keys_from_an_office_lock_out_no_one_on_its_network(
        self,
        seeded_orbit: OrbitFixtureData,
        redis_client: Redis,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        engine = seeded_orbit.engine
        monkeypatch.setattr(
            RepositoryBase, "_get_session", lambda self: AsyncSession(engine)
        )
        await UserRepository(engine).create_user_api_key(
            UpdateUserAPIKey(
                id=seeded_orbit.user.id,
                hashed_api_key=APIKeyHandler()._get_key_hash("dfs_colleague"),
            )
        )
        await SatelliteRepository(engine).create_satellite(
            SatelliteCreate(
                orbit_id=seeded_orbit.orbit.id,
                name="office",
                api_key_hash=SatelliteHandler()._get_key_hash("dfssat_office"),
            )
        )

        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(
                app=AppService(), client=("203.0.113.7", 1234)
            ),
            base_url="http://test",
        ) as office:
            unknown = [
                await office.get(
                    "/v1/auth/api-keys/validate", headers=bearer(f"dfs_unknown-{index}")
                )
                for index in range(1000)
            ]
            counted_for_unknown_keys = await stored_keys(redis_client)
            colleague = await office.get(
                "/v1/auth/api-keys/validate", headers=bearer("dfs_colleague")
            )
            satellite = await office.get(
                "/satellites/v1/tasks", headers=bearer("dfssat_office")
            )

        assert {response.status_code for response in unknown} == {401}
        assert counted_for_unknown_keys == []
        assert colleague.status_code == 204
        assert satellite.status_code == 200
