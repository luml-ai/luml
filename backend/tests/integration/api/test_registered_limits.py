import asyncio
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid7

import pytest
from httpx2 import ASGITransport, AsyncClient
from luml.handlers.auth import AuthHandler
from luml.handlers.organizations import OrganizationHandler
from luml.handlers.permissions import PermissionsHandler
from luml.handlers.platform_admin import PlatformAdminHandler
from luml.handlers.platform_admin_auth import (
    PlatformAdminAuthHandler,
    PlatformAdminConfig,
)
from luml.infra.exceptions import (
    ApplicationError,
    NotFoundError,
    OrganizationLimitReachedError,
)
from luml.models import AgentOrm, OrganizationOrm
from luml.repositories import limits
from luml.repositories.invites import InviteRepository
from luml.repositories.platform_admin import PlatformAdminRepository
from luml.repositories.token_blacklist import TokenBlackListRepository
from luml.repositories.users import UserRepository
from luml.service import AppService
from luml.settings import config
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import TEST_PASSWORD
from tests.support.seeds import OrganizationFixtureData


@pytest.fixture
def reports_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    metadata = tmp_path / "reports-1.0.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text("Name: reports\nVersion: 1.0\n")
    (metadata / "entry_points.txt").write_text(
        "[luml.organization_limits]\nreports = tests.support.report_limits:reports\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    limits.registered_limits.cache_clear()
    yield
    limits.registered_limits.cache_clear()


@pytest.fixture
async def client(
    seeded_organization: OrganizationFixtureData, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncClient]:
    data = seeded_organization
    users = UserRepository(data.engine)
    await users.update_user_by_id(data.user.id, {"email_verified": True})
    admin_config = PlatformAdminConfig.from_settings(
        config.model_copy(
            update={
                "PLATFORM_ADMIN_EMAIL": data.user.email,
                "PLATFORM_ADMIN_AUTH_METHODS": "EMAIL",
            }
        )
    )
    auth = AuthHandler(secret_key=config.AUTH_SECRET_KEY)
    monkeypatch.setattr("luml.service.platform_admin_config", admin_config)
    monkeypatch.setattr("luml.service.configure_platform_admin_logging", lambda: None)
    monkeypatch.setattr(
        "luml.api.platform_admin.platform_admin_auth_handler",
        PlatformAdminAuthHandler(admin_config, auth),
    )
    monkeypatch.setattr(AuthHandler, "_AuthHandler__user_repository", users)
    monkeypatch.setattr(
        AuthHandler, "_AuthHandler__invites_repository", InviteRepository(data.engine)
    )
    monkeypatch.setattr(
        AuthHandler,
        "_AuthHandler__token_black_list_repository",
        TokenBlackListRepository(data.engine),
    )
    monkeypatch.setattr(
        OrganizationHandler, "_OrganizationHandler__user_repository", users
    )
    monkeypatch.setattr(
        PermissionsHandler, "_PermissionsHandler__user_repository", users
    )
    monkeypatch.setattr(
        PlatformAdminHandler,
        "_PlatformAdminHandler__repository",
        PlatformAdminRepository(data.engine),
    )
    member_token = auth._create_tokens(data.user).access_token
    async with AsyncClient(
        transport=ASGITransport(app=AppService()),
        base_url="http://test",
        headers={"Authorization": f"Bearer {member_token}"},
    ) as client:
        yield client


async def test_package_limit_shares_usage_and_scopes_override_to_organization(
    seeded_organization: OrganizationFixtureData,
    reports_package: None,
    client: AsyncClient,
) -> None:
    data = seeded_organization
    org_id = data.organization.id
    async with AsyncSession(data.engine) as session:
        other_id = (
            await session.scalars(
                select(OrganizationOrm.id).where(OrganizationOrm.id != org_id)
            )
        ).one()

    org_url = f"/v1/organizations/{org_id}"
    admin_url = f"/v1/platform-admin/organizations/{org_id}/limits"
    row = {"name": "reports", "label": "reports per month", "used": 5, "limit": 5}
    details = await client.get(org_url)
    assert details.status_code == 200
    assert row in details.json()["usage_limits"]
    async with AsyncSession(data.engine) as session:
        with pytest.raises(OrganizationLimitReachedError):
            await limits.reserve_registered_organization_slot(
                session, org_id, "reports"
            )

    changes = {"registered_limits": {"reports": 10}}
    assert (await client.patch(admin_url, json=changes)).status_code == 401
    login = await client.post(
        "/v1/platform-admin/auth/token",
        json={
            "grant_type": "password",
            "email": data.user.email,
            "password": TEST_PASSWORD,
        },
    )
    assert login.status_code == 200
    admin_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    for invalid in ({"reports": -1}, {"reports": 10, "missing": 1}, {}):
        response = await client.patch(
            admin_url, json={"registered_limits": invalid}, headers=admin_headers
        )
        assert response.status_code == 422
    assert row in (await client.get(org_url)).json()["usage_limits"]

    updated = await client.patch(admin_url, json=changes, headers=admin_headers)
    assert updated.status_code == 200
    raised = {**row, "limit": 10}
    assert raised in updated.json()["registered_limits"]
    updated = await client.patch(
        admin_url,
        json={"orbits_limit": 8, "registered_limits": {"agents": 0}},
        headers=admin_headers,
    )
    assert updated.status_code == 200
    assert updated.json()["limits"]["orbits_limit"] == 8
    details = await client.get(org_url)
    assert raised in details.json()["usage_limits"]
    other = await client.get(f"/v1/organizations/{other_id}")
    assert row in other.json()["usage_limits"]

    async with AsyncSession(data.engine) as session:
        await limits.reserve_registered_organization_slot(session, org_id, "reports")
        with pytest.raises(OrganizationLimitReachedError):
            await limits.reserve_registered_organization_slot(session, org_id, "agents")
        with pytest.raises(OrganizationLimitReachedError):
            await limits.reserve_registered_organization_slot(
                session, other_id, "reports"
            )
        with pytest.raises(NotFoundError):
            await limits.reserve_registered_organization_slot(
                session, uuid7(), "reports"
            )


async def test_agents_use_a_slot_until_retired(
    seeded_organization: OrganizationFixtureData,
) -> None:
    data = seeded_organization
    org_id = data.organization.id

    async def add_agent() -> bool:
        try:
            async with AsyncSession(data.engine) as session, session.begin():
                await limits.reserve_registered_organization_slot(
                    session, org_id, "agents"
                )
                session.add(AgentOrm(organization_id=org_id))
        except OrganizationLimitReachedError:
            return False
        return True

    assert sorted(await asyncio.gather(add_agent(), add_agent())) == [False, True]
    async with AsyncSession(data.engine) as session, session.begin():
        agent = (
            await session.scalars(
                select(AgentOrm).where(AgentOrm.organization_id == org_id)
            )
        ).one()
        agent.retired_at = datetime.now(UTC)
    assert await add_agent()


@pytest.fixture
def broken_packages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    metadata = tmp_path / "broken-1.0.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text("Name: broken\nVersion: 1.0\n")
    (metadata / "entry_points.txt").write_text(
        "[luml.organization_limits]\n"
        "missing = tests.support.missing_limits:reports\n"
        "agents = tests.support.report_limits:reports\n"
        "failing = tests.support.report_limits:failing\n"
        "reports = tests.support.report_limits:reports\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    limits.registered_limits.cache_clear()
    yield
    limits.registered_limits.cache_clear()


async def test_broken_package_limits_do_not_break_pages_or_other_limits(
    seeded_organization: OrganizationFixtureData,
    broken_packages: None,
    client: AsyncClient,
) -> None:
    data = seeded_organization
    org_id = data.organization.id
    assert set(limits.registered_limits()) == {
        "agents",
        "belts",
        "failing",
        "reports",
    }
    assert limits.registered_limits()["agents"].label == "agents limit per organization"
    details = await client.get(f"/v1/organizations/{org_id}")
    assert details.status_code == 200
    rows = {row["name"]: row for row in details.json()["usage_limits"]}
    assert rows["failing"] == {
        "name": "failing",
        "label": "failing reports",
        "used": None,
        "limit": 5,
    }
    assert rows["reports"]["used"] == 5
    assert rows["agents"]["used"] == 0
    login = await client.post(
        "/v1/platform-admin/auth/token",
        json={
            "grant_type": "password",
            "email": data.user.email,
            "password": TEST_PASSWORD,
        },
    )
    admin = await client.get(
        f"/v1/platform-admin/organizations/{org_id}",
        headers={"Authorization": f"Bearer {login.json()['access_token']}"},
    )
    assert admin.status_code == 200
    assert {row["name"] for row in admin.json()["registered_limits"]} == {
        "agents",
        "belts",
        "failing",
        "reports",
    }
    async with AsyncSession(data.engine) as session, session.begin():
        with pytest.raises(ApplicationError, match="failing reports") as refused:
            await limits.reserve_registered_organization_slot(
                session, org_id, "failing"
            )
        assert refused.value.status_code == 503
        await limits.reserve_registered_organization_slot(session, org_id, "agents")
