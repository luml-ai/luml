from dataclasses import dataclass
from typing import Any
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid7

import pytest
from httpx2 import URL, AsyncClient
from luml.handlers.skills import SkillHandler
from luml.infra.exceptions import BucketConnectionError
from luml.models import AgentMessageOrm, AgentSkillOrm, OrganizationOrm
from luml.repositories.base import RepositoryBase
from luml.repositories.bucket_secrets import BucketSecretRepository
from luml.repositories.orbits import OrbitRepository
from luml.schemas.bucket_secrets import AzureBucketSecretCreate, S3BucketSecretCreate
from luml.schemas.orbit import OrbitMemberCreate, OrbitRole
from luml.schemas.organization import OrgRole
from luml.schemas.storage import S3UploadDetails
from luml.schemas.user import CreateUser, User
from pydantic import JsonValue
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.integration.api import test_agents
from tests.integration.api.test_agent_levels import _orbit, _user
from tests.support.bucket_secrets import CONNECTION_STRING
from tests.support.seeds import OrganizationFixtureData

app = test_agents.app
client = test_agents.client
payload = test_agents.payload
_headers = test_agents._headers

SKILLS_DECLARATION: dict[str, JsonValue] = {
    **test_agents.MOCK_DECLARATION,
    "capabilities": {"skills": {"version": 1}},
}


def skill_artifact(
    name: str = "feature-review", description: str = "Review a feature table"
) -> dict[str, Any]:
    return {
        "file_name": f"{name}.luml",
        "extra_values": {},
        "manifest": {
            "artifact_type": "skill",
            "variant": "agent_skills",
            "name": name,
            "description": description,
            "version": None,
            "producer_name": "luml.ai",
            "producer_version": "0.7.0",
            "producer_tags": ["luml.ai::skill:v1"],
            "payload": {},
        },
        "file_hash": "hash",
        "file_index": {"manifest.json": [0, 300], "skill/SKILL.md": [512, 120]},
        "size": 2048,
    }


@dataclass
class Org:
    engine: AsyncEngine
    organization_id: UUID
    path: str
    bucket_id: UUID
    storage: Mock
    owner: User
    member: User
    orbit_admin: User
    personal_user: User
    agents: dict[str, str]
    keys: dict[str, str]

    @property
    def skills(self) -> str:
        return f"{self.path}/skills"

    def agent_skills(self, agent: str) -> str:
        return f"{self.path}/agents/{self.agents[agent]}/skills"


@pytest.fixture(autouse=True)
def every_repository_uses_the_test_database(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        RepositoryBase, "_get_session", lambda self: AsyncSession(engine)
    )


@pytest.fixture
async def org(
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    new_user: CreateUser,
    payload: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> Org:
    data = seeded_organization
    async with AsyncSession(data.engine) as session, session.begin():
        await session.execute(
            update(OrganizationOrm)
            .where(OrganizationOrm.id == data.organization.id)
            .values(registered_limit_overrides={"agents": 20})
        )
    skills_bucket = await BucketSecretRepository(data.engine).create_bucket_secret(
        S3BucketSecretCreate(
            organization_id=data.organization.id,
            endpoint="s3",
            bucket_name="skills-bucket",
            region="us-east-1",
        )
    )
    storage = Mock()
    storage.create_upload = AsyncMock(
        side_effect=lambda location, size: S3UploadDetails(
            url=f"https://bucket/{location}",
            bucket_location=location,
            bucket_secret_id=skills_bucket.id,
        )
    )
    storage.get_download_url = AsyncMock(return_value="https://bucket/download")
    storage.get_delete_url = AsyncMock(
        side_effect=lambda location: f"https://bucket/{location}?delete"
    )
    monkeypatch.setattr(SkillHandler, "_storage", AsyncMock(return_value=storage))

    member = await _user(data, new_user, OrgRole.MEMBER)
    orbit_admin = await _user(data, new_user, OrgRole.MEMBER)
    personal_user = await _user(data, new_user, OrgRole.MEMBER)
    orbit = await _orbit(data, "Churn")
    await OrbitRepository(data.engine).create_orbit_member(
        OrbitMemberCreate(user_id=orbit_admin.id, orbit_id=orbit, role=OrbitRole.ADMIN)
    )
    path = f"/v1/organizations/{data.organization.id}"
    agents: dict[str, str] = {}
    keys: dict[str, str] = {}
    for name, owner, declaration in (
        ("Orbie", {}, SKILLS_DECLARATION),
        ("Codie", {}, SKILLS_DECLARATION),
        ("Lumen", {}, SKILLS_DECLARATION),
        ("Plain", {}, test_agents.MOCK_DECLARATION),
        ("Satel", {"level": "orbit", "orbit_id": str(orbit)}, SKILLS_DECLARATION),
        (
            "Pixel",
            {"level": "personal", "user_id": str(personal_user.id)},
            SKILLS_DECLARATION,
        ),
    ):
        created = await client.post(
            f"{path}/agents", json={**payload, "name": name, **owner}
        )
        assert created.status_code == 201, created.text
        agents[name] = created.json()["agent"]["id"]
        keys[name] = created.json()["pairing_key"]
        paired = await client.post(
            "/agents/v1/pair",
            headers={"Authorization": f"Bearer {keys[name]}"},
            json=declaration,
        )
        assert paired.status_code == 200, paired.text
    return Org(
        engine=data.engine,
        organization_id=data.organization.id,
        path=path,
        bucket_id=skills_bucket.id,
        storage=storage,
        owner=data.user,
        member=member,
        orbit_admin=orbit_admin,
        personal_user=personal_user,
        agents=agents,
        keys=keys,
    )


async def _choose_bucket(client: AsyncClient, org: Org) -> None:
    chosen = await client.put(
        f"{org.skills}/bucket", json={"bucket_secret_id": str(org.bucket_id)}
    )
    assert chosen.status_code == 200, chosen.text


async def _add_skill(
    client: AsyncClient, org: Org, name: str = "feature-review"
) -> dict[str, Any]:
    created = await client.post(org.skills, json=skill_artifact(name))
    assert created.status_code == 201, created.text
    body = created.json()
    await _uploaded(client, org, body["skill"]["id"], body["version"]["id"])
    return body["skill"]


async def _add_version(
    client: AsyncClient, org: Org, skill_id: str, description: str = "next"
) -> dict[str, Any]:
    artifact = {**skill_artifact(), "description": description}
    created = await client.post(f"{org.skills}/{skill_id}/versions", json=artifact)
    assert created.status_code == 201, created.text
    return await _uploaded(client, org, skill_id, created.json()["version"]["id"])


async def _uploaded(
    client: AsyncClient, org: Org, skill_id: str, version_id: str
) -> dict[str, Any]:
    done = await client.patch(
        f"{org.skills}/{skill_id}/versions/{version_id}", json={"status": "uploaded"}
    )
    assert done.status_code == 200, done.text
    return done.json()


async def _versions(
    client: AsyncClient, org: Org, skill_id: str
) -> dict[int, dict[str, Any]]:
    listed = await client.get(f"{org.skills}/{skill_id}/versions")
    assert listed.status_code == 200, listed.text
    return {version["version"]: version for version in listed.json()}


async def _delete_files(
    client: AsyncClient,
    path: str,
    *,
    version_ids: list[str] | None = None,
    headers: dict[str, str] | None = None,
) -> list[dict[str, str]]:
    params = {"version_ids": version_ids} if version_ids else None
    requested = await client.post(f"{path}/delete-urls", params=params, headers=headers)
    assert requested.status_code == 200, requested.text
    urls = requested.json()
    confirmed = await client.request(
        "DELETE",
        path,
        params=params,
        headers=headers,
        json={"deleted": [entry["artifact_id"] for entry in urls]},
    )
    assert confirmed.status_code == 204, confirmed.text
    return urls


async def _stage_id(client: AsyncClient, org: Org, skill_id: str, name: str) -> str:
    skill = (await client.get(f"{org.skills}/{skill_id}")).json()
    return next(stage["id"] for stage in skill["stages"] if stage["name"] == name)


async def _forget_messages(org: Org) -> None:
    async with AsyncSession(org.engine) as session, session.begin():
        await session.execute(delete(AgentMessageOrm))


async def _notified(org: Org) -> set[str]:
    async with AsyncSession(org.engine) as session:
        agent_ids = await session.scalars(
            select(AgentMessageOrm.agent_id).where(
                AgentMessageOrm.type == "setup changed"
            )
        )
        names = {agent_id: name for name, agent_id in org.agents.items()}
        return {names[str(agent_id)] for agent_id in agent_ids}


async def test_skills_wait_for_the_bucket_which_is_chosen_once(
    client: AsyncClient, org: Org
) -> None:
    assert (await client.get(org.skills)).json() == []
    refused = await client.post(org.skills, json=skill_artifact())
    assert refused.status_code == 409
    assert refused.json()["detail"] == "Choose a bucket for skills first"

    unknown = await client.put(
        f"{org.skills}/bucket", json={"bucket_secret_id": str(uuid7())}
    )
    assert unknown.status_code == 404
    await _choose_bucket(client, org)
    again = await client.put(
        f"{org.skills}/bucket", json={"bucket_secret_id": str(org.bucket_id)}
    )
    assert again.status_code == 409

    details = (await client.get(org.path)).json()
    assert details["skills_bucket_secret_id"] == str(org.bucket_id)
    assert set(details["permissions"]["skill"]) == {
        "list",
        "read",
        "create",
        "update",
        "delete",
    }
    in_use = await client.delete(f"{org.path}/bucket-secrets/{org.bucket_id}")
    assert in_use.status_code == 409


async def test_add_skill_checks_the_artifact_and_the_name(
    client: AsyncClient, org: Org
) -> None:
    await _choose_bucket(client, org)
    invalid = await client.post(org.skills, json=skill_artifact("Feature_Review"))
    assert invalid.status_code == 400
    assert "a-z 0-9 -" in invalid.json()["detail"]

    created = await client.post(org.skills, json=skill_artifact())
    assert created.status_code == 201
    body = created.json()
    skill = body["skill"]
    assert skill["name"] == "feature-review"
    assert [stage["name"] for stage in skill["stages"]] == ["Production", "Staging"]
    assert skill["total_versions"] == 1
    assert skill["latest_version"] is None
    assert body["version"]["version"] == 1
    assert body["version"]["artifact"]["status"] == "pending_upload"
    assert body["version"]["artifact"]["collection_id"] is None
    location = body["upload_details"]["bucket_location"]
    assert body["version"]["artifact"]["bucket_location"] == location
    org.storage.create_upload.assert_awaited_with(location, 2048)

    uploaded = await _uploaded(client, org, skill["id"], body["version"]["id"])
    assert uploaded["artifact"]["status"] == "uploaded"
    twice = await client.patch(
        f"{org.skills}/{skill['id']}/versions/{body['version']['id']}",
        json={"status": "uploaded"},
    )
    assert twice.status_code == 400

    duplicate = await client.post(org.skills, json=skill_artifact())
    assert duplicate.status_code == 409
    other_name = await client.post(
        f"{org.skills}/{skill['id']}/versions", json=skill_artifact("sql-style")
    )
    assert other_name.status_code == 422
    assert (
        other_name.json()["detail"]
        == "The artifact is named sql-style, not feature-review"
    )
    assert (await _versions(client, org, skill["id"])).keys() == {1}

    url = await client.get(
        f"{org.skills}/{skill['id']}/versions/{body['version']['id']}/download-url"
    )
    assert url.json() == {"url": "https://bucket/download"}
    org.storage.get_download_url.assert_awaited_with(location)

    listed = (await client.get(org.skills)).json()
    assert [(s["name"], s["latest_version"]) for s in listed] == [("feature-review", 1)]


async def test_followers_move_with_their_stage_and_pinned_versions_block_deletion(
    client: AsyncClient, org: Org
) -> None:
    await _choose_bucket(client, org)
    skill = await _add_skill(client, org)
    skill_id = skill["id"]
    for description in ("v2", "v3", "v4"):
        await _add_version(client, org, skill_id, description)
    versions = await _versions(client, org, skill_id)
    staging = await _stage_id(client, org, skill_id, "Staging")
    version_path = f"{org.skills}/{skill_id}/versions"
    moved = await client.patch(
        f"{version_path}/{versions[3]['id']}", json={"stage_id": staging}
    )
    assert moved.status_code == 200

    settings = await client.patch(
        f"{org.skills}/{skill_id}",
        json={
            "agents": [
                {"agent_id": org.agents["Codie"], "stage_id": staging},
                {"agent_id": org.agents["Orbie"], "version_id": versions[3]["id"]},
            ]
        },
    )
    assert settings.status_code == 200, settings.text
    agents = {a["name"]: a for a in settings.json()["agents"]}
    assert (agents["Codie"]["stage_name"], agents["Codie"]["version"]) == (
        "Staging",
        3,
    )
    assert (agents["Orbie"]["stage_id"], agents["Orbie"]["version"]) == (None, 3)

    await _forget_messages(org)
    moved = await client.patch(
        f"{version_path}/{versions[4]['id']}", json={"stage_id": staging}
    )
    assert moved.status_code == 200
    assert [a["name"] for a in moved.json()["used_by"]] == ["Codie"]
    assert await _notified(org) == {"Codie"}
    versions = await _versions(client, org, skill_id)
    assert versions[3]["stage_id"] is None
    assert [(a["name"], a["stage_name"]) for a in versions[3]["used_by"]] == [
        ("Orbie", None)
    ]
    codie = (await client.get(org.agent_skills("Codie"))).json()
    assert [(s["name"], s["stage_name"], s["version"]) for s in codie] == [
        ("feature-review", "Staging", 4)
    ]

    in_use = await client.post(
        f"{version_path}/delete-urls", params={"version_ids": [versions[3]["id"]]}
    )
    assert in_use.status_code == 409
    assert "v3 is used by Orbie" in in_use.json()["detail"]

    await _forget_messages(org)
    org.storage.get_delete_url.assert_not_called()
    await _delete_files(client, version_path, version_ids=[versions[4]["id"]])
    assert await _notified(org) == set()
    org.storage.get_delete_url.assert_awaited_once_with(
        versions[4]["artifact"]["bucket_location"]
    )
    codie = (await client.get(org.agent_skills("Codie"))).json()
    assert [(s["stage_name"], s["version_id"], s["version"]) for s in codie] == [
        ("Staging", None, 4)
    ]

    await client.patch(
        f"{version_path}/{versions[2]['id']}", json={"stage_id": staging}
    )
    codie = (await client.get(org.agent_skills("Codie"))).json()
    assert [(s["version_id"], s["version"]) for s in codie] == [(versions[2]["id"], 2)]


async def test_default_choice_follows_production_or_pins_the_latest_version(
    client: AsyncClient, org: Org
) -> None:
    await _choose_bucket(client, org)
    created = await client.post(org.skills, json=skill_artifact("sql-style"))
    pending = created.json()["skill"]["id"]
    no_version = await client.post(
        org.agent_skills("Orbie"), json={"skills": [{"skill_id": pending}]}
    )
    assert no_version.status_code == 409
    assert no_version.json()["detail"] == "sql-style has no version yet"

    skill_id = (await _add_skill(client, org))["id"]
    await _add_version(client, org, skill_id)
    given = await client.post(
        org.agent_skills("Orbie"), json={"skills": [{"skill_id": skill_id}]}
    )
    assert given.status_code == 200, given.text
    assert [(s["stage_id"], s["version"]) for s in given.json()] == [(None, 2)]

    versions = await _versions(client, org, skill_id)
    production = await _stage_id(client, org, skill_id, "Production")
    staging = await _stage_id(client, org, skill_id, "Staging")
    await client.patch(
        f"{org.skills}/{skill_id}/versions/{versions[1]['id']}",
        json={"stage_id": production},
    )
    given = await client.post(
        org.agent_skills("Codie"), json={"skills": [{"skill_id": skill_id}]}
    )
    assert [(s["stage_name"], s["version"]) for s in given.json()] == [
        ("Production", 1)
    ]
    empty_stage = await client.post(
        org.agent_skills("Lumen"),
        json={"skills": [{"skill_id": skill_id, "stage_id": staging}]},
    )
    assert empty_stage.status_code == 409
    again = await client.post(
        org.agent_skills("Codie"), json={"skills": [{"skill_id": skill_id}]}
    )
    assert again.status_code == 409

    changed = await client.patch(
        f"{org.agent_skills('Codie')}/{skill_id}", json={"stage_id": staging}
    )
    assert (changed.json()["stage_name"], changed.json()["version"]) == ("Staging", 1)
    pinned = await client.patch(
        f"{org.agent_skills('Codie')}/{skill_id}",
        json={"version_id": versions[2]["id"]},
    )
    assert (pinned.json()["stage_id"], pinned.json()["version"]) == (None, 2)
    both = await client.patch(
        f"{org.agent_skills('Codie')}/{skill_id}",
        json={"version_id": versions[2]["id"], "stage_id": staging},
    )
    assert both.status_code == 422

    await _forget_messages(org)
    taken = await client.delete(f"{org.agent_skills('Codie')}/{skill_id}")
    assert taken.status_code == 204
    assert await _notified(org) == {"Codie"}
    assert (await client.get(org.agent_skills("Codie"))).json() == []


async def test_only_agents_that_declared_skills_can_be_given_one(
    client: AsyncClient, org: Org
) -> None:
    await _choose_bucket(client, org)
    skill_id = (await _add_skill(client, org))["id"]
    refused = await client.post(
        org.agent_skills("Plain"), json={"skills": [{"skill_id": skill_id}]}
    )
    assert refused.status_code == 409
    assert refused.json()["detail"] == "Plain did not declare skills"
    settings = await client.patch(
        f"{org.skills}/{skill_id}", json={"agents": [{"agent_id": org.agents["Plain"]}]}
    )
    assert settings.status_code == 409
    assert (await client.get(f"{org.skills}/{skill_id}")).json()["agents"] == []


async def test_rights_follow_the_role_and_the_agent_level(
    client: AsyncClient, org: Org
) -> None:
    await _choose_bucket(client, org)
    skill_id = (await _add_skill(client, org))["id"]
    for name in ("Satel", "Pixel", "Orbie"):
        given = await client.post(
            org.agent_skills(name), json={"skills": [{"skill_id": skill_id}]}
        )
        assert given.status_code == 200, given.text

    member = _headers(org.member)
    assert (await client.get(org.skills, headers=member)).status_code == 403
    assert (
        await client.post(org.skills, json=skill_artifact("x"), headers=member)
    ).status_code == 403
    assert (
        await client.get(org.agent_skills("Orbie"), headers=member)
    ).status_code == 403

    orbit_admin = _headers(org.orbit_admin)
    readable = await client.get(org.agent_skills("Satel"), headers=orbit_admin)
    assert [s["name"] for s in readable.json()] == ["feature-review"]
    assert (
        await client.get(org.agent_skills("Orbie"), headers=orbit_admin)
    ).status_code == 403
    assert (
        await client.delete(
            f"{org.agent_skills('Satel')}/{skill_id}", headers=orbit_admin
        )
    ).status_code == 403
    assert (
        await client.get(f"{org.skills}/{skill_id}", headers=orbit_admin)
    ).status_code == 403

    user = _headers(org.personal_user)
    assert (
        await client.get(org.agent_skills("Pixel"), headers=user)
    ).status_code == 200
    production = await _stage_id(client, org, skill_id, "Production")
    assert (
        await client.patch(
            f"{org.agent_skills('Pixel')}/{skill_id}",
            json={"stage_id": production},
            headers=user,
        )
    ).status_code == 403
    assert (
        await client.delete(f"{org.agent_skills('Pixel')}/{skill_id}", headers=user)
    ).status_code == 403


async def test_retired_agents_keep_skills_read_only_and_never_block(
    client: AsyncClient, org: Org
) -> None:
    await _choose_bucket(client, org)
    skill_id = (await _add_skill(client, org))["id"]
    await _add_version(client, org, skill_id)
    versions = await _versions(client, org, skill_id)
    pinned = await client.patch(
        f"{org.skills}/{skill_id}",
        json={
            "agents": [
                {"agent_id": org.agents["Lumen"], "version_id": versions[1]["id"]},
                {"agent_id": org.agents["Orbie"], "version_id": versions[2]["id"]},
            ]
        },
    )
    assert pinned.status_code == 200
    retired = await client.post(f"{org.path}/agents/{org.agents['Lumen']}/retire")
    assert retired.status_code == 200

    skill = (await client.get(f"{org.skills}/{skill_id}")).json()
    assert [a["name"] for a in skill["agents"]] == ["Orbie"]
    assert (await _versions(client, org, skill_id))[1]["used_by"] == []
    lumen = (await client.get(org.agent_skills("Lumen"))).json()
    assert [s["version"] for s in lumen] == [1]
    for change in (
        client.patch(
            f"{org.agent_skills('Lumen')}/{skill_id}",
            json={"version_id": versions[2]["id"]},
        ),
        client.delete(f"{org.agent_skills('Lumen')}/{skill_id}"),
    ):
        assert (await change).status_code == 409
    listed_retired = await client.patch(
        f"{org.skills}/{skill_id}", json={"agents": [{"agent_id": org.agents["Lumen"]}]}
    )
    assert listed_retired.status_code == 409

    kept = await client.patch(f"{org.skills}/{skill_id}", json={"agents": []})
    assert kept.json()["agents"] == []
    async with AsyncSession(org.engine) as session:
        holders = set(
            await session.scalars(
                select(AgentSkillOrm.agent_id).where(
                    AgentSkillOrm.track_id == UUID(skill_id)
                )
            )
        )
    assert holders == {UUID(org.agents["Lumen"])}

    await _delete_files(
        client,
        f"{org.skills}/{skill_id}/versions",
        version_ids=[versions[1]["id"]],
    )
    lumen = (await client.get(org.agent_skills("Lumen"))).json()
    assert [(s["version_id"], s["version"]) for s in lumen] == [(None, 1)]


async def test_removing_a_followed_stage_pins_its_followers(
    client: AsyncClient, org: Org
) -> None:
    await _choose_bucket(client, org)
    skill_id = (await _add_skill(client, org))["id"]
    versions = await _versions(client, org, skill_id)
    skill = (await client.get(f"{org.skills}/{skill_id}")).json()
    stages = {stage["name"]: stage["id"] for stage in skill["stages"]}
    await client.patch(
        f"{org.skills}/{skill_id}/versions/{versions[1]['id']}",
        json={"stage_id": stages["Production"]},
    )
    await client.post(
        org.agent_skills("Orbie"), json={"skills": [{"skill_id": skill_id}]}
    )
    renamed = await client.patch(
        f"{org.skills}/{skill_id}",
        json={
            "stages": [{"id": stages["Production"], "name": "Live"}],
            "expected_stage_ids": list(stages.values()),
        },
    )
    assert renamed.status_code == 200, renamed.text
    assert [s["name"] for s in renamed.json()["stages"]] == ["Live"]
    orbie = (await client.get(org.agent_skills("Orbie"))).json()
    assert [(s["stage_name"], s["version"]) for s in orbie] == [("Live", 1)]

    await client.patch(
        f"{org.skills}/{skill_id}/versions/{versions[1]['id']}",
        json={"stage_id": None},
    )
    removed = await client.patch(f"{org.skills}/{skill_id}", json={"stages": []})
    assert removed.status_code == 200, removed.text
    orbie = (await client.get(org.agent_skills("Orbie"))).json()
    assert [(s["stage_id"], s["version_id"]) for s in orbie] == [
        (None, versions[1]["id"])
    ]


async def test_deleting_a_skill_takes_it_from_agents_and_removes_its_files(
    client: AsyncClient, org: Org
) -> None:
    await _choose_bucket(client, org)
    skill_id = (await _add_skill(client, org))["id"]
    await _add_version(client, org, skill_id)
    versions = await _versions(client, org, skill_id)
    await client.post(
        org.agent_skills("Orbie"), json={"skills": [{"skill_id": skill_id}]}
    )
    await _forget_messages(org)

    path = f"{org.skills}/{skill_id}"
    assert (await client.delete(path)).status_code == 409
    requested = await client.post(f"{path}/delete-urls")
    assert requested.status_code == 200
    assert {row["artifact_id"]: row["url"] for row in requested.json()} == {
        v["artifact"]["id"]: f"https://bucket/{v['artifact']['bucket_location']}?delete"
        for v in versions.values()
    }
    assert await _notified(org) == set()
    assert len((await client.get(org.agent_skills("Orbie"))).json()) == 1
    assert {
        v["artifact"]["status"]
        for v in (await _versions(client, org, skill_id)).values()
    } == {"pending_deletion"}
    first, second = [v["artifact"]["id"] for v in versions.values()]
    failed = await client.request(
        "DELETE", path, json={"deleted": [first], "failed": [second]}
    )
    assert failed.status_code == 204
    assert await _notified(org) == set()
    assert len((await client.get(org.agent_skills("Orbie"))).json()) == 1
    remaining = await _versions(client, org, skill_id)
    assert {
        v["artifact"]["id"]: v["artifact"]["status"] for v in remaining.values()
    } == {
        first: "pending_deletion",
        second: "deletion_failed",
    }
    premature = await client.request("DELETE", path, json={"deleted": [first, second]})
    assert premature.status_code == 409
    await _delete_files(client, path)
    assert await _notified(org) == {"Orbie"}
    assert (await client.get(org.agent_skills("Orbie"))).json() == []
    assert (await client.get(f"{org.skills}/{skill_id}")).status_code == 404


async def test_delete_urls_use_the_bucket_of_the_skill_owner(
    client: AsyncClient,
    seeded_organization: OrganizationFixtureData,
    payload: dict[str, str],
) -> None:
    data = seeded_organization
    org_id = data.organization.id
    path = f"/v1/organizations/{org_id}"
    buckets = BucketSecretRepository(data.engine)
    shared = await buckets.create_bucket_secret(
        S3BucketSecretCreate(
            organization_id=org_id,
            endpoint="s3.invalid",
            region="us-east-1",
            bucket_name="shared",
            access_key="test-access",
            secret_key="test-secret",
        )
    )
    own = await buckets.create_bucket_secret(
        AzureBucketSecretCreate(
            organization_id=org_id, endpoint=CONNECTION_STRING, bucket_name="own"
        )
    )
    assert (
        await client.put(
            f"{path}/skills/bucket", json={"bucket_secret_id": str(shared.id)}
        )
    ).is_success
    agent = (
        await client.post(
            f"{path}/agents", json={**payload, "bucket_secret_id": str(own.id)}
        )
    ).json()
    assert (
        await client.post(
            "/agents/v1/pair",
            headers={"Authorization": f"Bearer {agent['pairing_key']}"},
            json=SKILLS_DECLARATION,
        )
    ).is_success
    profile = f"{path}/agents/{agent['agent']['id']}"
    skill = (await client.post(f"{path}/skills", json=skill_artifact())).json()
    personal = (
        await client.post(f"{profile}/own-skills", json=skill_artifact())
    ).json()
    [shared_file] = await _delete_files(client, f"{path}/skills/{skill['skill']['id']}")
    [own_file] = await _delete_files(client, profile)
    s3 = URL(shared_file["url"])
    azure = URL(own_file["url"])
    assert s3.path == f"/shared/{skill['version']['artifact']['bucket_location']}"
    assert s3.params["X-Amz-Signature"]
    assert azure.path == f"/own/{personal['version']['artifact']['bucket_location']}"
    assert azure.params["sp"] == "d"
    assert azure.params["sig"]


async def test_version_deletion_only_confirms_the_requested_successes(
    client: AsyncClient, org: Org
) -> None:
    await _choose_bucket(client, org)
    skill_id = (await _add_skill(client, org))["id"]
    await _add_version(client, org, skill_id)
    await _add_version(client, org, skill_id)
    versions = await _versions(client, org, skill_id)
    path = f"{org.skills}/{skill_id}/versions"
    params = {"version_ids": [versions[1]["id"], versions[2]["id"], versions[2]["id"]]}
    first = versions[1]["artifact"]["id"]
    second = versions[2]["artifact"]["id"]
    stage_id = await _stage_id(client, org, skill_id, "Staging")
    staged = await client.patch(
        f"{path}/{versions[2]['id']}", json={"stage_id": stage_id}
    )
    assert staged.status_code == 200
    request = await client.post(f"{path}/delete-urls", params=params)
    assert request.status_code == 200
    follow = await client.post(
        org.agent_skills("Orbie"),
        json={"skills": [{"skill_id": skill_id, "stage_id": stage_id}]},
    )
    assert follow.status_code == 409
    assert sorted(row["artifact_id"] for row in request.json()) == sorted(
        [first, second]
    )
    for outcome in (
        {"deleted": [first]},
        {"deleted": [first, second], "failed": [second]},
        {"deleted": [first, versions[3]["artifact"]["id"]]},
    ):
        refused = await client.request("DELETE", path, params=params, json=outcome)
        assert refused.status_code == 409
    confirmed = await client.request(
        "DELETE", path, params=params, json={"deleted": [first], "failed": [second]}
    )
    assert confirmed.status_code == 204
    remaining = await _versions(client, org, skill_id)
    assert {
        number: item["artifact"]["status"] for number, item in remaining.items()
    } == {
        2: "deletion_failed",
        3: "uploaded",
    }
    await _delete_files(client, path, version_ids=[versions[2]["id"]])
    assert set(await _versions(client, org, skill_id)) == {3}


async def test_signing_requires_delete_access_and_rolls_back_on_error(
    client: AsyncClient, org: Org
) -> None:
    await _choose_bucket(client, org)
    skill_id = (await _add_skill(client, org))["id"]
    await _add_version(client, org, skill_id)
    path = f"{org.skills}/{skill_id}"
    denied = await client.post(f"{path}/delete-urls", headers=_headers(org.member))
    assert denied.status_code == 403
    unknown = await client.post(
        f"{path}/versions/delete-urls", params={"version_ids": [str(uuid7())]}
    )
    assert unknown.status_code == 404
    org.storage.get_delete_url.assert_not_called()
    org.storage.get_delete_url.side_effect = [
        "https://bucket/delete",
        BucketConnectionError(),
    ]
    failed = await client.post(f"{path}/delete-urls")
    assert failed.status_code == 400
    versions = await _versions(client, org, skill_id)
    assert [v["artifact"]["status"] for v in versions.values()] == ["uploaded"] * 2


async def test_skill_artifacts_count_in_the_artifacts_limit(
    client: AsyncClient, org: Org
) -> None:
    await _choose_bucket(client, org)
    skill_id = (await _add_skill(client, org))["id"]
    details = (await client.get(org.path)).json()
    assert details["total_artifacts"] == 1
    usage = {u["name"]: u["used"] for u in details["usage_limits"]}
    assert usage["artifacts"] == 1

    async with AsyncSession(org.engine) as session, session.begin():
        await session.execute(
            update(OrganizationOrm)
            .where(OrganizationOrm.id == org.organization_id)
            .values(artifacts_limit=1)
        )
    refused = await client.post(
        f"{org.skills}/{skill_id}/versions", json=skill_artifact()
    )
    assert refused.status_code == 409
    refused = await client.post(org.skills, json=skill_artifact("sql-style"))
    assert refused.status_code == 409
