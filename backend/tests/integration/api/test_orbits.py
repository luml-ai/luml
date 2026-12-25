from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import UUID, uuid7

import pytest
from httpx2 import ASGITransport, AsyncClient
from luml.handlers.agents import AgentHandler
from luml.handlers.orbits import OrbitHandler
from luml.handlers.permissions import PermissionsHandler
from luml.infra.security import JWTAuthenticationBackend
from luml.models import AgentOrm, AuthUser, OrbitAgentOrm
from luml.repositories.agents import AgentRepository
from luml.repositories.bucket_secrets import BucketSecretRepository
from luml.repositories.orbits import OrbitRepository
from luml.repositories.users import UserRepository
from luml.schemas.orbit import OrbitMemberCreate, OrbitRole
from luml.schemas.organization import OrganizationMemberCreate, OrgRole
from luml.schemas.user import CreateUser, User
from luml.service import AppService
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.authentication import AuthCredentials

from tests.support.builders import create_sibling_orbit, create_sibling_organization
from tests.support.seeds import OrbitWithMembersFixtureData


@pytest.fixture
async def caller(
    request: pytest.FixtureRequest,
    seeded_orbit_with_members: OrbitWithMembersFixtureData,
    new_user: CreateUser,
) -> User:
    data = seeded_orbit_with_members
    role = getattr(request, "param", OrgRole.MEMBER)
    if role == OrgRole.OWNER:
        return data.user

    repository = UserRepository(data.engine)
    user = await repository.create_user(
        new_user.model_copy(update={"email": f"caller-{uuid7()}@example.com"})
    )
    await repository.create_organization_member(
        OrganizationMemberCreate(
            organization_id=data.organization.id, user_id=user.id, role=role
        )
    )
    return user


@pytest.fixture
async def client(
    caller: User,
    seeded_orbit_with_members: OrbitWithMembersFixtureData,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncGenerator[AsyncClient]:
    data = seeded_orbit_with_members
    user_repository = UserRepository(data.engine)
    orbit_repository = OrbitRepository(data.engine)
    monkeypatch.setattr(AgentHandler, "_repository", AgentRepository(data.engine))
    monkeypatch.setattr(OrbitHandler, "_OrbitHandler__user_repository", user_repository)
    monkeypatch.setattr(
        OrbitHandler, "_OrbitHandler__orbits_repository", orbit_repository
    )
    monkeypatch.setattr(
        OrbitHandler,
        "_OrbitHandler__secret_repository",
        BucketSecretRepository(data.engine),
    )
    monkeypatch.setattr(
        PermissionsHandler, "_PermissionsHandler__user_repository", user_repository
    )
    monkeypatch.setattr(
        PermissionsHandler, "_PermissionsHandler__orbits_repository", orbit_repository
    )
    monkeypatch.setattr(
        JWTAuthenticationBackend,
        "authenticate",
        AsyncMock(
            return_value=(
                AuthCredentials(["authenticated", "jwt"]),
                AuthUser(user_id=caller.id, email=caller.email),
            )
        ),
    )
    async with AsyncClient(
        transport=ASGITransport(app=AppService()),
        base_url="http://test",
        headers={"Origin": "http://test"},
    ) as test_client:
        yield test_client


class TestOrbitReadPermissions:
    @pytest.mark.parametrize(
        ("caller", "orbit_role", "expected_status"),
        [
            (OrgRole.MEMBER, None, 403),
            (OrgRole.MEMBER, OrbitRole.MEMBER, 200),
            (OrgRole.MEMBER, OrbitRole.ADMIN, 200),
            (OrgRole.ADMIN, None, 200),
            (OrgRole.OWNER, None, 200),
        ],
        indirect=["caller"],
    )
    async def test_list_and_detail_respect_orbit_access(
        self,
        client: AsyncClient,
        caller: User,
        seeded_orbit_with_members: OrbitWithMembersFixtureData,
        orbit_role: OrbitRole | None,
        expected_status: int,
    ) -> None:
        data = seeded_orbit_with_members
        if orbit_role:
            await OrbitRepository(data.engine).create_orbit_member(
                OrbitMemberCreate(
                    user_id=caller.id, orbit_id=data.orbit.id, role=orbit_role
                )
            )
        path = f"/v1/organizations/{data.organization.id}/orbits"

        listed = await client.get(path)
        detail = await client.get(f"{path}/{data.orbit.id}")

        assert listed.status_code == 200
        assert detail.status_code == expected_status
        if expected_status == 403:
            assert listed.json() == []
            assert detail.json() == {"detail": "Not enough rights"}
        else:
            assert [orbit["id"] for orbit in listed.json()] == [str(data.orbit.id)]
            body = detail.json()
            assert body["id"] == str(data.orbit.id)
            assert body["bucket_secret_id"] == str(data.bucket_secret.id)
            assert data.members[0].user.email in {
                member["user"]["email"] for member in body["members"]
            }

    async def test_removed_orbit_member_loses_list_and_detail_access(
        self,
        client: AsyncClient,
        caller: User,
        seeded_orbit_with_members: OrbitWithMembersFixtureData,
    ) -> None:
        data = seeded_orbit_with_members
        repository = OrbitRepository(data.engine)
        member = await repository.create_orbit_member(
            OrbitMemberCreate(
                user_id=caller.id, orbit_id=data.orbit.id, role=OrbitRole.MEMBER
            )
        )
        path = f"/v1/organizations/{data.organization.id}/orbits"
        assert (await client.get(f"{path}/{data.orbit.id}")).status_code == 200

        await repository.delete_orbit_member(member.id, data.orbit.id)

        listed = await client.get(path)
        detail = await client.get(f"{path}/{data.orbit.id}")
        assert listed.status_code == 200
        assert listed.json() == []
        assert detail.status_code == 403
        assert detail.json() == {"detail": "Not enough rights"}

    @pytest.mark.parametrize("missing_orbit", [False, True])
    async def test_foreign_or_missing_orbit_returns_not_found(
        self,
        client: AsyncClient,
        caller: User,
        seeded_orbit_with_members: OrbitWithMembersFixtureData,
        missing_orbit: bool,
    ) -> None:
        data = seeded_orbit_with_members
        organization = await create_sibling_organization(data.engine, caller.id)
        orbit_id = uuid7() if missing_orbit else data.orbit.id

        response = await client.get(
            f"/v1/organizations/{organization.id}/orbits/{orbit_id}"
        )

        assert response.status_code == 404
        assert response.json() == {"detail": "Orbit not found"}


class TestOrbitDeletePermissions:
    @pytest.mark.parametrize("caller", [OrgRole.ADMIN], indirect=True)
    @pytest.mark.parametrize("include_member", [None, False, True])
    async def test_non_owner_creator_can_delete_created_orbit(
        self,
        client: AsyncClient,
        caller: User,
        seeded_orbit_with_members: OrbitWithMembersFixtureData,
        include_member: bool | None,
    ) -> None:
        data = seeded_orbit_with_members
        path = f"/v1/organizations/{data.organization.id}/orbits"
        payload: dict[str, object] = {
            "name": "created by an organization admin",
            "bucket_secret_id": str(data.bucket_secret.id),
        }
        if include_member is not None:
            payload["members"] = (
                [{"user_id": str(data.user.id), "role": "member"}]
                if include_member
                else []
            )

        created = await client.post(path, json=payload)

        assert created.status_code == 200
        body = created.json()
        assert "delete" in body["permissions"]["orbit"]
        assert {member["user"]["id"]: member["role"] for member in body["members"]} == {
            str(caller.id): "admin",
            **({str(data.user.id): "member"} if include_member else {}),
        }
        repository = OrbitRepository(data.engine)
        orbit_id = UUID(body["id"])
        assert (
            await repository.get_orbit_member_role(orbit_id, caller.id)
            == OrbitRole.ADMIN
        )

        listed = await client.get(path)
        detail = await client.get(f"{path}/{orbit_id}")
        assert listed.status_code == 200
        listed_orbit = next(
            orbit for orbit in listed.json() if orbit["id"] == body["id"]
        )
        assert "delete" in listed_orbit["permissions"]["orbit"]
        assert detail.status_code == 200
        assert "delete" in detail.json()["permissions"]["orbit"]

        deleted = await client.delete(f"{path}/{orbit_id}")

        assert deleted.status_code == 204
        assert await repository.get_orbit(orbit_id, data.organization.id) is None
        assert await repository.get_orbit_members(orbit_id) == []
        assert (
            await repository.get_orbit(data.orbit.id, data.organization.id) is not None
        )

    @pytest.mark.parametrize(
        ("caller", "orbit_role", "expected_status"),
        [
            (OrgRole.OWNER, None, 204),
            (OrgRole.ADMIN, None, 403),
            (OrgRole.ADMIN, OrbitRole.MEMBER, 403),
            (OrgRole.ADMIN, OrbitRole.ADMIN, 204),
            (OrgRole.MEMBER, None, 403),
            (OrgRole.MEMBER, OrbitRole.MEMBER, 403),
            (OrgRole.MEMBER, OrbitRole.ADMIN, 204),
        ],
        indirect=["caller"],
    )
    async def test_delete_respects_organization_and_orbit_roles(
        self,
        client: AsyncClient,
        caller: User,
        seeded_orbit_with_members: OrbitWithMembersFixtureData,
        orbit_role: OrbitRole | None,
        expected_status: int,
    ) -> None:
        data = seeded_orbit_with_members
        repository = OrbitRepository(data.engine)
        if orbit_role:
            await repository.create_orbit_member(
                OrbitMemberCreate(
                    user_id=caller.id, orbit_id=data.orbit.id, role=orbit_role
                )
            )

        response = await client.delete(
            f"/v1/organizations/{data.organization.id}/orbits/{data.orbit.id}"
        )

        assert response.status_code == expected_status
        stored_orbit = await repository.get_orbit(data.orbit.id, data.organization.id)
        if expected_status == 403:
            assert response.json() == {"detail": "Not enough rights"}
            assert stored_orbit is not None
        else:
            assert stored_orbit is None

    @pytest.mark.parametrize("caller", [OrgRole.ADMIN], indirect=True)
    @pytest.mark.parametrize("missing_orbit", [False, True])
    async def test_foreign_or_missing_orbit_returns_not_found_without_deletion(
        self,
        client: AsyncClient,
        caller: User,
        seeded_orbit_with_members: OrbitWithMembersFixtureData,
        missing_orbit: bool,
    ) -> None:
        data = seeded_orbit_with_members
        organization = await create_sibling_organization(data.engine, caller.id)
        orbit_id = uuid7() if missing_orbit else data.orbit.id

        response = await client.delete(
            f"/v1/organizations/{organization.id}/orbits/{orbit_id}"
        )

        assert response.status_code == 404
        assert response.json() == {"detail": "Orbit not found"}
        assert (
            await OrbitRepository(data.engine).get_orbit(
                data.orbit.id, data.organization.id
            )
            is not None
        )


async def _seed_orbit_agent(
    data: OrbitWithMembersFixtureData,
    *,
    organization_id: UUID | None = None,
    paired: bool = True,
) -> UUID:
    async with AsyncSession(data.engine) as session, session.begin():
        agent = AgentOrm(
            organization_id=organization_id or data.organization.id,
            name="Orbit assistant",
            role="Private instructions",
            paired_at=datetime(2026, 1, 1, tzinfo=UTC) if paired else None,
            harness="mock" if paired else None,
        )
        session.add(agent)
        await session.flush()
        return agent.id


class TestOrbitAgents:
    async def test_orbit_member_reads_details_without_agent_roster(
        self,
        client: AsyncClient,
        caller: User,
        seeded_orbit_with_members: OrbitWithMembersFixtureData,
    ) -> None:
        data = seeded_orbit_with_members
        repo = OrbitRepository(data.engine)
        await repo.create_orbit_member(
            OrbitMemberCreate(
                user_id=caller.id, orbit_id=data.orbit.id, role=OrbitRole.MEMBER
            )
        )
        agent_id = await _seed_orbit_agent(data)
        await repo.set_agent_membership(
            data.organization.id, data.orbit.id, agent_id, assigned=True
        )

        response = await client.get(
            f"/v1/organizations/{data.organization.id}/orbits/{data.orbit.id}"
        )

        assert response.status_code == 200
        assert response.json()["id"] == str(data.orbit.id)
        assert response.json()["agents"] == []

    @pytest.mark.parametrize(
        ("caller", "orbit_role", "allowed"),
        [
            (OrgRole.OWNER, None, True),
            (OrgRole.ADMIN, None, True),
            (OrgRole.MEMBER, OrbitRole.ADMIN, True),
            (OrgRole.MEMBER, OrbitRole.MEMBER, False),
            (OrgRole.MEMBER, None, False),
        ],
        indirect=["caller"],
    )
    async def test_manage_membership(
        self,
        client: AsyncClient,
        caller: User,
        seeded_orbit_with_members: OrbitWithMembersFixtureData,
        orbit_role: OrbitRole | None,
        allowed: bool,
    ) -> None:
        data = seeded_orbit_with_members
        repo = OrbitRepository(data.engine)
        if orbit_role:
            await repo.create_orbit_member(
                OrbitMemberCreate(
                    user_id=caller.id, orbit_id=data.orbit.id, role=orbit_role
                )
            )
        agent_id = await _seed_orbit_agent(data)
        org = f"/v1/organizations/{data.organization.id}"
        detail = f"{org}/orbits/{data.orbit.id}"
        membership = f"{detail}/agents/{agent_id}"
        profile = f"{org}/agents/{agent_id}/orbits"
        if not allowed:
            assert (await client.get(profile)).status_code == 403
            assert (await client.put(membership)).status_code == 403
            assert (await client.delete(membership)).status_code == 403
            return

        assert (await client.get(profile)).json() == []
        assert (await client.put(membership)).status_code == 204
        memberships = (await client.get(profile)).json()
        assert len(memberships) == 1
        assert memberships[0] == {
            "id": str(data.orbit.id),
            "name": data.orbit.name,
            "added_at": memberships[0]["added_at"],
        }
        assert datetime.fromisoformat(memberships[0]["added_at"]).tzinfo
        assert (await client.put(membership)).status_code == 204
        assert (await client.get(profile)).json() == memberships

        roster = (await client.get(detail)).json()
        assert roster["total_members"] == len(roster["members"]) + 1
        assert [a["id"] for a in roster["agents"]] == [str(agent_id)]
        assert "role" not in roster["agents"][0]
        assert "api_key_hash" not in roster["agents"][0]
        assert (await client.delete(membership)).status_code == 204
        assert (await client.delete(membership)).status_code == 204
        assert (await client.get(profile)).json() == []
        assert (await client.get(detail)).json()["agents"] == []

    async def test_orbit_admin_only_manages_their_orbits(
        self,
        client: AsyncClient,
        caller: User,
        seeded_orbit_with_members: OrbitWithMembersFixtureData,
    ) -> None:
        data = seeded_orbit_with_members
        sibling = await create_sibling_orbit(
            data.engine, data.organization.id, data.bucket_secret.id
        )
        repo = OrbitRepository(data.engine)
        agent_id = await _seed_orbit_agent(data)
        await repo.create_orbit_member(
            OrbitMemberCreate(
                user_id=caller.id, orbit_id=data.orbit.id, role=OrbitRole.ADMIN
            )
        )
        await repo.set_agent_membership(
            data.organization.id, sibling.id, agent_id, assigned=True
        )
        org = f"/v1/organizations/{data.organization.id}"
        profile = f"{org}/agents/{agent_id}/orbits"
        assert (await client.get(profile)).json() == []
        assert (
            await client.put(f"{org}/orbits/{data.orbit.id}/agents/{agent_id}")
        ).status_code == 204
        assert [o["id"] for o in (await client.get(profile)).json()] == [
            str(data.orbit.id)
        ]
        sibling_membership = f"{org}/orbits/{sibling.id}/agents/{agent_id}"
        assert (await client.put(sibling_membership)).status_code == 403
        assert (await client.delete(sibling_membership)).status_code == 403
        assert (
            await client.post(
                f"{org}/orbits",
                json={
                    "name": "New",
                    "bucket_secret_id": str(data.bucket_secret.id),
                    "agent_ids": [str(agent_id)],
                },
            )
        ).status_code == 403

    @pytest.mark.parametrize("caller", [OrgRole.ADMIN], indirect=True)
    async def test_new_orbit_with_agents_is_atomic_and_organization_scoped(
        self,
        client: AsyncClient,
        caller: User,
        seeded_orbit_with_members: OrbitWithMembersFixtureData,
    ) -> None:
        data = seeded_orbit_with_members
        org = f"/v1/organizations/{data.organization.id}"
        sibling = await create_sibling_organization(data.engine, caller.id)
        active = await _seed_orbit_agent(data)
        other = await _seed_orbit_agent(data, organization_id=sibling.id)
        unpaired = await _seed_orbit_agent(data, paired=False)
        payload = {
            "name": "With an agent",
            "bucket_secret_id": str(data.bucket_secret.id),
            "members": [{"user_id": str(data.user.id), "role": "member"}],
        }

        for agent_id, status in ((other, 404), (unpaired, 409)):
            response = await client.post(
                f"{org}/orbits",
                json={**payload, "agent_ids": [str(active), str(agent_id)]},
            )
            assert response.status_code == status
            assert [o["id"] for o in (await client.get(f"{org}/orbits")).json()] == [
                str(data.orbit.id)
            ]
            membership = f"{org}/orbits/{data.orbit.id}/agents/{agent_id}"
            assert (await client.put(membership)).status_code == status
            assert (await client.delete(membership)).status_code == status

        assert (await client.get(f"{org}/agents/{other}/orbits")).status_code == 404
        other_org = f"/v1/organizations/{sibling.id}"
        foreign_orbit = f"{other_org}/orbits/{data.orbit.id}/agents/{other}"
        assert (await client.put(foreign_orbit)).status_code == 404
        response = await client.post(
            f"{org}/orbits", json={**payload, "agent_ids": [str(active), str(active)]}
        )
        assert response.status_code == 200
        body = response.json()
        assert {m["user"]["id"] for m in body["members"]} == {
            str(data.user.id),
            str(caller.id),
        }
        assert [a["id"] for a in body["agents"]] == [str(active)]
        assert body["total_members"] == 3
        profile = f"{org}/agents/{active}/orbits"
        assert [o["id"] for o in (await client.get(profile)).json()] == [body["id"]]
        assert (await client.delete(f"{org}/orbits/{body['id']}")).status_code == 204
        assert (await client.get(profile)).json() == []

    @pytest.mark.parametrize("caller", [OrgRole.OWNER], indirect=True)
    @pytest.mark.parametrize("retire", [True, False])
    async def test_agent_leaves_all_orbits_on_retirement_or_deletion(
        self,
        client: AsyncClient,
        seeded_orbit_with_members: OrbitWithMembersFixtureData,
        retire: bool,
    ) -> None:
        data = seeded_orbit_with_members
        sibling = await create_sibling_orbit(
            data.engine, data.organization.id, data.bucket_secret.id
        )
        org = f"/v1/organizations/{data.organization.id}"
        agent_id = await _seed_orbit_agent(data)
        agent = f"{org}/agents/{agent_id}"
        orbits = [f"{org}/orbits/{o.id}" for o in (data.orbit, sibling)]
        for orbit in orbits:
            assert (await client.put(f"{orbit}/agents/{agent_id}")).status_code == 204

        assert (await client.post(f"{agent}/re-pair")).status_code == 200
        assert len((await client.get(f"{agent}/orbits")).json()) == 2
        assert (
            await client.delete(f"{orbits[0]}/agents/{agent_id}")
        ).status_code == 409
        if retire:
            assert (await client.post(f"{agent}/retire")).status_code == 200
            assert (await client.get(f"{agent}/orbits")).json() == []
            assert (
                await client.put(f"{orbits[0]}/agents/{agent_id}")
            ).status_code == 409
        else:
            assert (await client.delete(agent)).status_code == 204
            assert (await client.get(f"{agent}/orbits")).status_code == 404
        for orbit in orbits:
            assert (await client.get(orbit)).json()["agents"] == []
        async with AsyncSession(data.engine) as session:
            assert (
                await session.scalar(
                    select(OrbitAgentOrm.agent_id).where(
                        OrbitAgentOrm.agent_id == agent_id
                    )
                )
                is None
            )
