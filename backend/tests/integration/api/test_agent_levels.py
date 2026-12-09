from dataclasses import dataclass
from uuid import UUID, uuid7

import pytest
from httpx2 import AsyncClient
from luml.infra.exceptions import InsufficientPermissionsError
from luml.models import AgentWorkOrm, OrganizationMemberOrm, OrganizationOrm
from luml.repositories.agent_work import AgentWorkRepository
from luml.repositories.base import RepositoryBase
from luml.repositories.orbits import OrbitRepository
from luml.repositories.users import UserRepository
from luml.schemas.orbit import OrbitCreateIn, OrbitMemberCreate, OrbitRole
from luml.schemas.organization import OrganizationMemberCreate, OrgRole
from luml.schemas.user import CreateUser, User
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.integration.api import test_agents
from tests.support.builders import create_sibling_organization
from tests.support.seeds import OrganizationFixtureData

app = test_agents.app
client = test_agents.client
payload = test_agents.payload
_headers = test_agents._headers

EVERYTHING = [
    "edit",
    "role",
    "memory",
    "own_skills",
    "own_secrets",
    "pair",
    "update_client",
    "orbits",
    "retire",
    "delete",
]
WITHOUT_ORBITS = [name for name in EVERYTHING if name != "orbits"]
WITHOUT_OWN = [name for name in EVERYTHING if name not in ("own_skills", "own_secrets")]


@dataclass
class Levels:
    agents: str
    orbits: str
    orbit_a: UUID
    orbit_b: UUID
    owner: User
    org_admin: User
    orbit_admin: User
    personal_user: User
    other_member: User
    agent_ids: dict[str, str]
    keys: dict[str, str]

    def profile(self, agent: str) -> str:
        return f"{self.agents}/{self.agent_ids[agent]}"


async def _user(
    data: OrganizationFixtureData, new_user: CreateUser, role: OrgRole
) -> User:
    users = UserRepository(data.engine)
    user = await users.create_user(
        new_user.model_copy(
            update={
                "email": f"{uuid7()}@example.com",
                "full_name": f"{role.value} {uuid7()}",
            }
        )
    )
    await users.create_organization_member(
        OrganizationMemberCreate(
            organization_id=data.organization.id, user_id=user.id, role=role
        )
    )
    return user


async def _orbit(data: OrganizationFixtureData, name: str) -> UUID:
    orbit = await OrbitRepository(data.engine).create_orbit(
        data.organization.id,
        OrbitCreateIn(name=name, bucket_secret_id=data.bucket_secret.id),
    )
    assert orbit is not None
    return orbit.id


async def _create(
    client: AsyncClient, levels_path: str, body: dict[str, str]
) -> tuple[str, str]:
    response = await client.post(levels_path, json=body)
    assert response.status_code == 201, response.text
    created = response.json()
    key = created["pairing_key"]
    paired = await client.post(
        "/agents/v1/pair",
        headers={"Authorization": f"Bearer {key}"},
        json=test_agents.MOCK_DECLARATION,
    )
    assert paired.status_code == 200
    return created["agent"]["id"], key


@pytest.fixture(autouse=True)
def every_repository_uses_the_test_database(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Orbit and member routes use module-level repositories on the global engine.
    monkeypatch.setattr(
        RepositoryBase, "_get_session", lambda self: AsyncSession(engine)
    )


@pytest.fixture
async def levels(
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    new_user: CreateUser,
    payload: dict[str, str],
) -> Levels:
    data = seeded_organization
    async with AsyncSession(data.engine) as session, session.begin():
        await session.execute(
            update(OrganizationOrm)
            .where(OrganizationOrm.id == data.organization.id)
            .values(registered_limit_overrides={"agents": 20})
        )
    org_admin = await _user(data, new_user, OrgRole.ADMIN)
    orbit_admin = await _user(data, new_user, OrgRole.MEMBER)
    personal_user = await _user(data, new_user, OrgRole.MEMBER)
    other_member = await _user(data, new_user, OrgRole.MEMBER)
    orbit_a = await _orbit(data, "Orbit A")
    orbit_b = await _orbit(data, "Orbit B")
    await OrbitRepository(data.engine).create_orbit_member(
        OrbitMemberCreate(
            user_id=orbit_admin.id, orbit_id=orbit_a, role=OrbitRole.ADMIN
        )
    )
    org = f"/v1/organizations/{data.organization.id}"
    agents = f"{org}/agents"
    owners = {
        "organization": {},
        "orbit": {"level": "orbit", "orbit_id": str(orbit_a)},
        "orbit_b": {"level": "orbit", "orbit_id": str(orbit_b)},
        "personal": {"level": "personal", "user_id": str(personal_user.id)},
    }
    agent_ids: dict[str, str] = {}
    keys: dict[str, str] = {}
    for name, owner in owners.items():
        agent_ids[name], keys[name] = await _create(
            client, agents, {**payload, "name": name, **owner}
        )
    return Levels(
        agents=agents,
        orbits=f"{org}/orbits",
        orbit_a=orbit_a,
        orbit_b=orbit_b,
        owner=data.user,
        org_admin=org_admin,
        orbit_admin=orbit_admin,
        personal_user=personal_user,
        other_member=other_member,
        agent_ids=agent_ids,
        keys=keys,
    )


async def test_create_validates_level_and_owner(
    client: AsyncClient,
    levels: Levels,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
    new_user: CreateUser,
) -> None:
    orbit_a = str(levels.orbit_a)
    user = str(levels.personal_user.id)
    for invalid in (
        {"level": "orbit"},
        {"level": "orbit", "user_id": user},
        {"level": "orbit", "orbit_id": orbit_a, "user_id": user},
        {"level": "personal"},
        {"level": "personal", "orbit_id": orbit_a},
        {"orbit_id": orbit_a},
        {"level": "organization", "user_id": user},
        {"level": "team"},
    ):
        response = await client.post(levels.agents, json={**payload, **invalid})
        assert response.status_code == 422, invalid

    sibling = await create_sibling_organization(
        seeded_organization.engine, seeded_organization.user.id
    )
    sibling_orbit = await OrbitRepository(seeded_organization.engine).create_orbit(
        sibling.id,
        OrbitCreateIn(
            name="Elsewhere", bucket_secret_id=seeded_organization.bucket_secret.id
        ),
    )
    assert sibling_orbit is not None
    outsider = await UserRepository(seeded_organization.engine).create_user(
        new_user.model_copy(update={"email": f"{uuid7()}@example.com"})
    )
    for missing in (
        {"level": "orbit", "orbit_id": str(sibling_orbit.id)},
        {"level": "orbit", "orbit_id": str(uuid7())},
        {"level": "personal", "user_id": str(outsider.id)},
    ):
        response = await client.post(levels.agents, json={**payload, **missing})
        assert response.status_code == 404, missing

    for member in (levels.orbit_admin, levels.personal_user):
        for body in (
            {"level": "orbit", "orbit_id": orbit_a},
            {"level": "personal", "user_id": str(member.id)},
        ):
            denied = await client.post(
                levels.agents, json={**payload, **body}, headers=_headers(member)
            )
            assert denied.status_code == 403

    listed = {
        agent["name"]: agent for agent in (await client.get(levels.agents)).json()
    }
    assert len(listed) == 4
    expected = {
        "organization": ("organization", None, None),
        "orbit": ("orbit", orbit_a, "Orbit A"),
        "orbit_b": ("orbit", str(levels.orbit_b), "Orbit B"),
        "personal": ("personal", user, levels.personal_user.full_name),
    }
    for name, (level, owner_id, owner_name) in expected.items():
        agent = listed[name]
        assert (agent["level"], agent["owner_id"], agent["owner_name"]) == (
            level,
            owner_id,
            owner_name,
        )
    orbits = await client.get(f"{levels.profile('orbit')}/orbits")
    assert [orbit["id"] for orbit in orbits.json()] == [orbit_a]
    detail = (await client.get(f"{levels.orbits}/{orbit_a}")).json()
    assert [agent["id"] for agent in detail["agents"]] == [levels.agent_ids["orbit"]]
    assert detail["agents"][0]["permissions"] == WITHOUT_ORBITS


async def test_orbit_level_agent_stays_in_its_own_orbit(
    client: AsyncClient, levels: Levels, payload: dict[str, str]
) -> None:
    orbit_agent = levels.agent_ids["orbit"]
    own = f"{levels.orbits}/{levels.orbit_a}/agents/{orbit_agent}"
    other = f"{levels.orbits}/{levels.orbit_b}/agents/{orbit_agent}"
    assert (await client.put(other)).status_code == 409
    assert (await client.delete(own)).status_code == 409
    assert (await client.put(own)).status_code == 204
    created = await client.post(
        levels.orbits,
        json={
            "name": "New orbit",
            "bucket_secret_id": payload["bucket_secret_id"],
            "agent_ids": [orbit_agent],
        },
    )
    assert created.status_code == 409
    orbits = (await client.get(f"{levels.profile('orbit')}/orbits")).json()
    assert [orbit["id"] for orbit in orbits] == [str(levels.orbit_a)]

    orbit_admin = _headers(levels.orbit_admin)
    assert (await client.delete(own, headers=orbit_admin)).status_code == 409

    for name in ("organization", "personal"):
        agent_id = levels.agent_ids[name]
        membership = f"{levels.orbits}/{levels.orbit_a}/agents/{agent_id}"
        assert (await client.put(membership, headers=orbit_admin)).status_code == 204
        assert (await client.delete(membership, headers=orbit_admin)).status_code == 204
        assert (await client.put(membership)).status_code == 204
        assert (await client.delete(membership)).status_code == 204


def _expected_permissions(actor: str, agent: str) -> list[str]:
    match actor, agent:
        case ("owner" | "org_admin", "organization"):
            return EVERYTHING
        case ("owner" | "org_admin", "personal"):
            return WITHOUT_OWN
        case ("owner" | "org_admin", _):
            return WITHOUT_ORBITS
        case ("orbit_admin", "orbit"):
            return ["role", "memory", "own_skills", "own_secrets", "pair"]
        case ("orbit_admin", "organization" | "personal"):
            return ["orbits"]
        case ("personal_user", "personal"):
            return WITHOUT_ORBITS
        case _:
            return []


ACTORS = ["owner", "org_admin", "orbit_admin", "personal_user", "other_member"]
AGENTS = ["organization", "orbit", "orbit_b", "personal"]


async def test_permissions_list_matches_who_may_do_what(
    client: AsyncClient, levels: Levels
) -> None:
    for actor in ACTORS:
        headers = _headers(getattr(levels, actor))
        listed = (await client.get(levels.agents, headers=headers)).json()
        by_name = {agent["name"]: agent for agent in listed}
        for agent in AGENTS:
            expected = _expected_permissions(actor, agent)
            assert by_name[agent]["permissions"] == expected, (actor, agent)
            profile = await client.get(levels.profile(agent), headers=headers)
            assert profile.json()["permissions"] == expected, (actor, agent)


def _requests(profile: str) -> dict[str, tuple[str, str, object]]:
    return {
        "edit": ("PATCH", profile, {"name": "Renamed"}),
        "role": ("PATCH", profile, {"role": "New role"}),
        "read role": ("GET", f"{profile}/role", None),
        "memory": ("GET", f"{profile}/memory", None),
        "set backup": ("PUT", f"{profile}/memory", {"schedule": "weekly"}),
        "retry backup": ("POST", f"{profile}/memory/backup", None),
        "restore": ("POST", f"{profile}/memory/{uuid7()}/restore", {}),
        "regenerate key": ("POST", f"{profile}/regenerate-key", None),
        "pair": ("POST", f"{profile}/re-pair", None),
        "update_client": ("POST", f"{profile}/update-client", {"version": "9"}),
        "retire": ("POST", f"{profile}/retire", None),
        "delete": ("DELETE", profile, None),
        "read orbits": ("GET", f"{profile}/orbits", None),
    }


PERMISSION_OF_REQUEST = {
    "edit": "edit",
    "role": "role",
    "read role": "role",
    "memory": "memory",
    "set backup": "memory",
    "retry backup": "memory",
    "restore": "memory",
    "regenerate key": "pair",
    "pair": "pair",
    "update_client": "update_client",
    "retire": "retire",
    "delete": "delete",
}


@pytest.mark.parametrize("actor", ["orbit_admin", "personal_user", "other_member"])
async def test_every_agent_endpoint_refuses_actions_outside_the_permissions(
    client: AsyncClient, levels: Levels, actor: str
) -> None:
    headers = _headers(getattr(levels, actor))
    for agent in AGENTS:
        granted = _expected_permissions(actor, agent)
        for name, (method, url, body) in _requests(levels.profile(agent)).items():
            permission = PERMISSION_OF_REQUEST.get(name)
            allowed = bool(granted) if permission is None else permission in granted
            response = await client.request(method, url, json=body, headers=headers)
            if allowed:
                assert response.status_code != 403, (actor, agent, name)
            else:
                assert response.status_code == 403, (actor, agent, name)


async def test_orbit_admin_manages_role_memory_and_pairing_of_their_orbit_agent(
    client: AsyncClient, levels: Levels
) -> None:
    headers = _headers(levels.orbit_admin)
    profile = levels.profile("orbit")
    changed = await client.patch(profile, json={"role": "Review"}, headers=headers)
    assert changed.status_code == 200
    assert changed.json()["permissions"] == [
        "role",
        "memory",
        "own_skills",
        "own_secrets",
        "pair",
    ]
    assert (await client.get(f"{profile}/role", headers=headers)).json() == "Review"
    memory = await client.put(
        f"{profile}/memory", json={"schedule": "weekly"}, headers=headers
    )
    assert memory.status_code == 204
    assert (await client.get(f"{profile}/memory", headers=headers)).status_code == 200
    orbits = await client.get(f"{profile}/orbits", headers=headers)
    assert [orbit["id"] for orbit in orbits.json()] == [str(levels.orbit_a)]

    for method, url, body in (
        ("PATCH", profile, {"name": "Renamed"}),
        ("PATCH", profile, {"color": "gold", "role": "Both"}),
        ("POST", f"{profile}/update-client", {"version": "9"}),
        ("POST", f"{profile}/retire", None),
        ("DELETE", profile, None),
    ):
        response = await client.request(method, url, json=body, headers=headers)
        assert response.status_code == 403

    re_paired = await client.post(f"{profile}/re-pair", headers=headers)
    assert re_paired.status_code == 200
    assert re_paired.json()["agent"]["status"] == "not_paired"
    old_key = {"Authorization": f"Bearer {levels.keys['orbit']}"}
    assert (await client.get("/agents/v1/setup", headers=old_key)).status_code == 401
    regenerated = await client.post(f"{profile}/regenerate-key", headers=headers)
    assert regenerated.status_code == 200

    for agent in ("organization", "orbit_b", "personal"):
        other = levels.profile(agent)
        for method, url, body in (
            ("PATCH", other, {"role": "Nope"}),
            ("POST", f"{other}/re-pair", None),
            ("PUT", f"{other}/memory", {"schedule": "daily"}),
        ):
            response = await client.request(method, url, json=body, headers=headers)
            assert response.status_code == 403


async def test_user_manages_their_personal_agent_and_its_work(
    client: AsyncClient,
    levels: Levels,
    seeded_organization: OrganizationFixtureData,
) -> None:
    data = seeded_organization
    headers = _headers(levels.personal_user)
    profile = levels.profile("personal")
    agent_id = UUID(levels.agent_ids["personal"])
    edited = await client.patch(
        profile, json={"name": "Mine", "role": "Help me"}, headers=headers
    )
    assert edited.status_code == 200
    assert edited.json()["name"] == "Mine"
    assert edited.json()["permissions"] == WITHOUT_ORBITS
    assert (await client.get(f"{profile}/role", headers=headers)).json() == "Help me"
    update_client = await client.post(
        f"{profile}/update-client", json={"version": "9"}, headers=headers
    )
    assert update_client.status_code == 409
    membership = f"{levels.orbits}/{levels.orbit_a}/agents/{agent_id}"
    assert (await client.put(membership, headers=headers)).status_code == 403
    assert (await client.put(membership)).status_code == 204
    orbits = await client.get(f"{profile}/orbits", headers=headers)
    assert [orbit["id"] for orbit in orbits.json()] == [str(levels.orbit_a)]
    assert (await client.delete(membership, headers=headers)).status_code == 403

    work = AgentWorkRepository(data.engine)
    with pytest.raises(InsufficientPermissionsError):
        await work.open(
            agent_id=agent_id,
            orbit_id=levels.orbit_a,
            responsible_user_id=levels.owner.id,
        )
    work_id = await work.open(
        agent_id=agent_id,
        orbit_id=levels.orbit_a,
        responsible_user_id=levels.personal_user.id,
    )
    await work.close(work_id)
    for user_id in (levels.owner.id, levels.personal_user.id):
        await OrbitRepository(data.engine).create_orbit_member(
            OrbitMemberCreate(
                user_id=user_id, orbit_id=levels.orbit_a, role=OrbitRole.MEMBER
            )
        )
    async with AsyncSession(data.engine) as session, session.begin():
        foreign = AgentWorkOrm(
            agent_id=agent_id,
            orbit_id=levels.orbit_a,
            responsible_user_id=levels.owner.id,
        )
        session.add(foreign)
        await session.flush()
        foreign_id = foreign.id
    with pytest.raises(InsufficientPermissionsError):
        await work.access(foreign_id, agent_id, levels.orbit_a)
    own_id = await work.open(
        agent_id=agent_id,
        orbit_id=levels.orbit_a,
        responsible_user_id=levels.personal_user.id,
    )
    assert (
        await work.access(own_id, agent_id, levels.orbit_a)
    ).responsible_user_id == (levels.personal_user.id)

    retired = await client.post(f"{profile}/retire", headers=headers)
    assert retired.status_code == 200
    assert retired.json()["status"] == "retired"
    assert retired.json()["level"] == "personal"
    deleted = await client.delete(profile, headers=headers)
    assert deleted.status_code == 204


async def test_agents_are_retired_when_their_owner_is_gone(
    client: AsyncClient,
    levels: Levels,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
) -> None:
    data = seeded_organization
    assert (await client.delete(f"{levels.orbits}/{levels.orbit_a}")).status_code == 204
    orbit_agent = (await client.get(levels.profile("orbit"))).json()
    assert (orbit_agent["status"], orbit_agent["level"]) == ("retired", "orbit")
    assert (orbit_agent["owner_id"], orbit_agent["owner_name"]) == (None, None)
    old_key = {"Authorization": f"Bearer {levels.keys['orbit']}"}
    assert (await client.get("/agents/v1/setup", headers=old_key)).status_code == 401
    orbit_b = (await client.get(levels.profile("orbit_b"))).json()
    assert orbit_b["status"] == "online"

    async with AsyncSession(data.engine) as session:
        member_id = await session.scalar(
            select(OrganizationMemberOrm.id).where(
                OrganizationMemberOrm.organization_id == data.organization.id,
                OrganizationMemberOrm.user_id == levels.personal_user.id,
            )
        )
    removed = await client.delete(
        f"/v1/organizations/{data.organization.id}/members/{member_id}"
    )
    assert removed.status_code == 204
    personal = (await client.get(levels.profile("personal"))).json()
    assert (personal["status"], personal["level"], personal["owner_id"]) == (
        "retired",
        "personal",
        None,
    )
    old_key = {"Authorization": f"Bearer {levels.keys['personal']}"}
    assert (await client.get("/agents/v1/setup", headers=old_key)).status_code == 401
    organization = (await client.get(levels.profile("organization"))).json()
    assert organization["status"] == "online"

    leaving_id, _ = await _create(
        client,
        levels.agents,
        {**payload, "level": "personal", "user_id": str(levels.other_member.id)},
    )
    leaving_headers = _headers(levels.other_member)
    left = await client.delete(
        f"/v1/organizations/{data.organization.id}/leave", headers=leaving_headers
    )
    assert left.status_code == 204
    assert (await client.get(f"{levels.agents}/{leaving_id}")).json()["status"] == (
        "retired"
    )

    deleted_id, _ = await _create(
        client,
        levels.agents,
        {**payload, "level": "personal", "user_id": str(levels.orbit_admin.id)},
    )
    await UserRepository(data.engine).delete_user(levels.orbit_admin.id)
    gone = (await client.get(f"{levels.agents}/{deleted_id}")).json()
    assert (gone["status"], gone["owner_id"]) == ("retired", None)
