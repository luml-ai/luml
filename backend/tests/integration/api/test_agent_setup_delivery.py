from typing import Any
from uuid import UUID

import pytest
from httpx2 import AsyncClient
from luml.models import AgentOrm, OrbitOrm
from luml.repositories.agent_work import AgentWorkRepository
from luml.repositories.orbits import OrbitRepository
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.api import test_organization_skills as org_skills
from tests.integration.api.test_agent_own_skills import _add_own, own
from tests.integration.api.test_agent_secrets import (
    SECRETS_CAPABILITIES,
    _create,
    _create_own,
    given,
    secrets,
)
from tests.integration.api.test_organization_skills import (
    Org,
    _add_skill,
    _add_version,
    _choose_bucket,
    _forget_messages,
    _notified,
    _stage_id,
    _versions,
    skill_artifact,
)

app = org_skills.app
client = org_skills.client
payload = org_skills.payload
org = org_skills.org
every_repository_uses_the_test_database = (
    org_skills.every_repository_uses_the_test_database
)


@pytest.fixture
async def setup_org(org: Org) -> Org:
    """Every agent but Plain declared skills and secrets; each download URL names
    the file it reads."""
    async with AsyncSession(org.engine) as session, session.begin():
        await session.execute(
            update(AgentOrm)
            .where(AgentOrm.name != "Plain")
            .values(capabilities=SECRETS_CAPABILITIES)
        )
    org.storage.get_download_url.side_effect = (
        lambda location: f"https://bucket/{location}"
    )
    return org


async def _setup(client: AsyncClient, org: Org, agent: str) -> dict[str, Any]:
    response = await client.get(
        "/agents/v1/setup", headers={"Authorization": f"Bearer {org.keys[agent]}"}
    )
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()


def _skills(setup: dict[str, Any]) -> list[tuple[str, int, str | None]]:
    return [(s["name"], s["version"], s["url"]) for s in setup["skills"]]


def _secrets(setup: dict[str, Any]) -> dict[str, str]:
    return {secret["name"]: secret["value"] for secret in setup["secrets"]}


def _url(version: dict[str, Any]) -> str:
    return f"https://bucket/{version['artifact']['bucket_location']}"


async def test_followers_get_the_moved_stage_and_pinned_agents_stay(
    client: AsyncClient, setup_org: Org
) -> None:
    org = setup_org
    await _choose_bucket(client, org)
    skill_id = (await _add_skill(client, org))["id"]
    for description in ("v2", "v3", "v4"):
        await _add_version(client, org, skill_id, description)
    versions = await _versions(client, org, skill_id)
    staging = await _stage_id(client, org, skill_id, "Staging")
    version_path = f"{org.skills}/{skill_id}/versions"
    await client.patch(
        f"{version_path}/{versions[3]['id']}", json={"stage_id": staging}
    )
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
    codie = await _setup(client, org, "Codie")
    assert _skills(codie) == [("feature-review", 3, _url(versions[3]))]
    [skill] = codie["skills"]
    assert (skill["skill_id"], skill["size"]) == (skill_id, 2048)

    await _forget_messages(org)
    await client.patch(
        f"{version_path}/{versions[4]['id']}", json={"stage_id": staging}
    )
    assert await _notified(org) == {"Codie"}
    assert _skills(await _setup(client, org, "Codie")) == [
        ("feature-review", 4, _url(versions[4]))
    ]
    assert _skills(await _setup(client, org, "Orbie")) == [
        ("feature-review", 3, _url(versions[3]))
    ]

    deleted = await client.delete(
        version_path, params={"version_ids": [versions[4]["id"]]}
    )
    assert deleted.status_code == 204
    assert _skills(await _setup(client, org, "Codie")) == [("feature-review", 4, None)]

    await _forget_messages(org)
    await client.patch(
        f"{version_path}/{versions[2]['id']}", json={"stage_id": staging}
    )
    assert await _notified(org) == {"Codie"}
    assert _skills(await _setup(client, org, "Codie")) == [
        ("feature-review", 2, _url(versions[2]))
    ]

    await _forget_messages(org)
    assert (await client.delete(f"{org.skills}/{skill_id}")).status_code == 204
    assert await _notified(org) == {"Codie", "Orbie"}
    assert (await _setup(client, org, "Codie"))["skills"] == []


async def test_own_skills_come_from_the_agents_bucket_once_uploaded(
    client: AsyncClient, setup_org: Org
) -> None:
    org = setup_org
    created = await client.post(own(org, "Orbie"), json=skill_artifact("churn-notes"))
    assert created.status_code == 201, created.text
    body = created.json()
    assert _skills(await _setup(client, org, "Orbie")) == [("churn-notes", 1, None)]

    await _forget_messages(org)
    uploaded = await client.patch(
        f"{own(org, 'Orbie')}/{body['skill']['id']}/versions/{body['version']['id']}",
        json={"status": "uploaded"},
    )
    assert uploaded.status_code == 200, uploaded.text
    assert await _notified(org) == {"Orbie"}
    assert _skills(await _setup(client, org, "Orbie")) == [
        ("churn-notes", 1, _url(body["version"]))
    ]
    assert (await _setup(client, org, "Codie"))["skills"] == []


async def test_the_organizations_skill_wins_over_an_own_one_of_its_name(
    client: AsyncClient, setup_org: Org
) -> None:
    org = setup_org
    await _choose_bucket(client, org)
    own_skill = await _add_own(client, org, "Orbie", "feature-review")
    await _add_own(client, org, "Orbie", "churn-notes")
    skill_id = (await _add_skill(client, org))["id"]
    [organization_version] = (await _versions(client, org, skill_id)).values()

    gave = await client.post(
        org.agent_skills("Orbie"), json={"skills": [{"skill_id": skill_id}]}
    )
    assert gave.status_code == 200, gave.text
    setup = await _setup(client, org, "Orbie")
    assert _skills(setup) == [
        ("churn-notes", 1, _url(await _own_version(client, org, "churn-notes"))),
        ("feature-review", 1, _url(organization_version)),
    ]
    assert setup["skills"][1]["skill_id"] == skill_id
    assert own_skill["skill"]["id"] not in {s["skill_id"] for s in setup["skills"]}

    taken = await client.delete(f"{org.agent_skills('Orbie')}/{skill_id}")
    assert taken.status_code == 204
    setup = await _setup(client, org, "Orbie")
    assert [(s["name"], s["skill_id"]) for s in setup["skills"]] == [
        ("churn-notes", await _own_skill_id(client, org, "churn-notes")),
        ("feature-review", own_skill["skill"]["id"]),
    ]


async def _own_skill_id(client: AsyncClient, org: Org, name: str) -> str:
    listed = (await client.get(own(org, "Orbie"))).json()
    return next(skill["skill_id"] for skill in listed if skill["name"] == name)


async def _own_version(client: AsyncClient, org: Org, name: str) -> dict[str, Any]:
    skill_id = await _own_skill_id(client, org, name)
    [version] = (await client.get(f"{own(org, 'Orbie')}/{skill_id}/versions")).json()
    return version


async def test_secrets_reach_only_their_agent_and_the_organization_wins(
    client: AsyncClient, setup_org: Org
) -> None:
    org = setup_org
    await _create_own(client, org, "Orbie", "GITHUB_TOKEN")
    await _create_own(client, org, "Orbie", "WANDB_API_KEY")
    assert _secrets(await _setup(client, org, "Orbie")) == {
        "GITHUB_TOKEN": "Orbie-own-value",
        "WANDB_API_KEY": "Orbie-own-value",
    }

    organization = await _create(client, org, "GITHUB_TOKEN")
    await _create(client, org, "HF_TOKEN", agents=("Codie",), value="hf-value")
    gave = await client.post(
        given(org, "Orbie"), json={"secret_ids": [organization["id"]]}
    )
    assert gave.status_code == 200, gave.text
    assert _secrets(await _setup(client, org, "Orbie")) == {
        "GITHUB_TOKEN": "ghp-organization-value",
        "WANDB_API_KEY": "Orbie-own-value",
    }
    assert _secrets(await _setup(client, org, "Codie")) == {"HF_TOKEN": "hf-value"}

    await _forget_messages(org)
    replaced = await client.patch(
        f"{secrets(org)}/{organization['id']}", json={"value": "ghp-replaced"}
    )
    assert replaced.status_code == 200, replaced.text
    assert await _notified(org) == {"Orbie"}
    assert _secrets(await _setup(client, org, "Orbie"))["GITHUB_TOKEN"] == (
        "ghp-replaced"
    )


async def test_nothing_is_delivered_for_a_capability_no_longer_declared(
    client: AsyncClient, setup_org: Org
) -> None:
    org = setup_org
    await _add_own(client, org, "Orbie", "churn-notes")
    await _create_own(client, org, "Orbie", "GITHUB_TOKEN")
    headers = {"Authorization": f"Bearer {org.keys['Orbie']}"}
    for capabilities, skills, secret_names in (
        ({"skills": {"version": 1}}, ["churn-notes"], set()),
        ({"secrets": {"version": 1}}, [], {"GITHUB_TOKEN"}),
        ({}, [], set()),
        (SECRETS_CAPABILITIES, ["churn-notes"], {"GITHUB_TOKEN"}),
    ):
        paired = await client.post(
            "/agents/v1/pair",
            headers=headers,
            json={**org_skills.SKILLS_DECLARATION, "capabilities": capabilities},
        )
        assert paired.status_code == 200, paired.text
        setup = await _setup(client, org, "Orbie")
        assert [s["name"] for s in setup["skills"]] == skills
        assert set(_secrets(setup)) == secret_names


async def test_the_token_of_a_piece_of_work_gets_no_setup(
    client: AsyncClient, setup_org: Org
) -> None:
    org = setup_org
    await _create_own(client, org, "Satel", "GITHUB_TOKEN")
    async with AsyncSession(org.engine) as session:
        orbit_id = await session.scalar(
            select(OrbitOrm.id).where(OrbitOrm.organization_id == org.organization_id)
        )
    assert orbit_id is not None
    agent_id = UUID(org.agents["Satel"])
    await OrbitRepository(org.engine).set_agent_membership(
        org.organization_id, orbit_id, agent_id, assigned=True
    )
    work_id = await AgentWorkRepository(org.engine).open(
        agent_id=agent_id, orbit_id=orbit_id, responsible_user_id=org.owner.id
    )
    worker = {"Authorization": f"Bearer {org.keys['Satel']}"}
    token = await client.post(f"/agents/v1/work/{work_id}/token", headers=worker)
    assert token.status_code == 200, token.text

    refused = await client.get(
        "/agents/v1/setup",
        headers={"Authorization": f"Bearer {token.json()['token']}"},
    )
    assert refused.status_code == 403
    assert "Satel-own-value" not in refused.text
    assert _secrets(await _setup(client, org, "Satel")) == {
        "GITHUB_TOKEN": "Satel-own-value"
    }
