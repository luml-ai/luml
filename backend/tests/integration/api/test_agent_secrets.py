from typing import Any

import pytest
from httpx2 import AsyncClient, Response
from luml.infra.encryption import decrypt
from luml.models import AgentOrm, AgentSecretGrantOrm, AgentSecretOrm
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.api import test_organization_skills as org_skills
from tests.integration.api.test_organization_skills import (
    Org,
    _forget_messages,
    _notified,
)

app = org_skills.app
client = org_skills.client
payload = org_skills.payload
org = org_skills.org
every_repository_uses_the_test_database = (
    org_skills.every_repository_uses_the_test_database
)
_headers = org_skills._headers

SECRETS_CAPABILITIES = {"skills": {"version": 1}, "secrets": {"version": 1}}


@pytest.fixture
async def secrets_org(org: Org) -> Org:
    """Every agent but Plain declared secrets."""
    async with AsyncSession(org.engine) as session, session.begin():
        await session.execute(
            update(AgentOrm)
            .where(AgentOrm.name != "Plain")
            .values(capabilities=SECRETS_CAPABILITIES)
        )
    return org


def secrets(org: Org) -> str:
    return f"{org.path}/secrets"


def given(org: Org, agent: str) -> str:
    return f"{org.path}/agents/{org.agents[agent]}/secrets"


def own(org: Org, agent: str) -> str:
    return f"{org.path}/agents/{org.agents[agent]}/own-secrets"


async def _create(
    client: AsyncClient,
    org: Org,
    name: str = "GITHUB_TOKEN",
    agents: tuple[str, ...] = (),
    value: str = "ghp-organization-value",
) -> dict[str, Any]:
    created = await client.post(
        secrets(org),
        json={
            "name": name,
            "value": value,
            "tags": ["repo"],
            "agent_ids": [org.agents[agent] for agent in agents],
        },
    )
    assert created.status_code == 201, created.text
    return created.json()


async def _create_own(
    client: AsyncClient,
    org: Org,
    agent: str,
    name: str = "WANDB_API_KEY",
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    created = await client.post(
        own(org, agent),
        json={"name": name, "value": f"{agent}-own-value"},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    return created.json()


async def _stored_value(org: Org, secret_id: str) -> str:
    async with AsyncSession(org.engine) as session:
        stored = await session.scalar(
            select(AgentSecretOrm.value).where(AgentSecretOrm.id == secret_id)
        )
    assert stored is not None
    return stored


def _names(response: Response) -> list[str]:
    assert response.status_code == 200, response.text
    return [secret["name"] for secret in response.json()]


async def test_organization_secrets_never_show_a_value(
    client: AsyncClient, secrets_org: Org
) -> None:
    org = secrets_org
    created = await _create(client, org, agents=("Orbie", "Codie"))
    assert "value" not in created
    assert created["tags"] == ["repo"]
    assert [a["name"] for a in created["agents"]] == ["Codie", "Orbie"]
    stored = await _stored_value(org, created["id"])
    assert stored != "ghp-organization-value"
    assert decrypt(stored) == "ghp-organization-value"

    path = f"{secrets(org)}/{created['id']}"
    responses = [
        await client.get(secrets(org)),
        await client.get(path),
        await client.patch(path, json={"tags": ["repo", "ci"]}),
        await client.get(given(org, "Orbie")),
    ]
    for response in responses:
        assert response.status_code == 200, response.text
        assert "ghp-organization-value" not in response.text
        assert '"value"' not in response.text
    assert _names(responses[3]) == ["GITHUB_TOKEN"]


async def test_changes_tell_the_agents_that_get_them(
    client: AsyncClient, secrets_org: Org
) -> None:
    org = secrets_org
    await _forget_messages(org)
    created = await _create(client, org, agents=("Orbie", "Codie"))
    assert await _notified(org) == {"Orbie", "Codie"}
    path = f"{secrets(org)}/{created['id']}"

    await _forget_messages(org)
    assert (await client.patch(path, json={"tags": ["ci"]})).status_code == 200
    assert await _notified(org) == set()

    replaced = await client.patch(path, json={"value": "ghp-new"})
    assert replaced.status_code == 200
    assert decrypt(await _stored_value(org, created["id"])) == "ghp-new"
    assert await _notified(org) == {"Orbie", "Codie"}

    await _forget_messages(org)
    moved = await client.patch(
        path, json={"agent_ids": [org.agents["Codie"], org.agents["Satel"]]}
    )
    assert moved.status_code == 200, moved.text
    assert [a["name"] for a in moved.json()["agents"]] == ["Codie", "Satel"]
    assert await _notified(org) == {"Orbie", "Satel"}
    assert _names(await client.get(given(org, "Orbie"))) == []

    await _forget_messages(org)
    deleted = await client.delete(path)
    assert deleted.status_code == 204
    assert await _notified(org) == {"Codie", "Satel"}
    assert (await client.get(path)).status_code == 404
    assert _names(await client.get(given(org, "Codie"))) == []


async def test_names_suit_an_environment_variable_and_are_unique(
    client: AsyncClient, secrets_org: Org
) -> None:
    org = secrets_org
    for bad in ("1TOKEN", "GITHUB-TOKEN", "TOKEN VALUE", ""):
        refused = await client.post(secrets(org), json={"name": bad, "value": "v"})
        assert refused.status_code == 422, bad
    empty = await client.post(secrets(org), json={"name": "EMPTY", "value": ""})
    assert empty.status_code == 422

    first = await _create(client, org, "_TOKEN_2")
    twice = await client.post(secrets(org), json={"name": "_TOKEN_2", "value": "v"})
    assert twice.status_code == 409
    assert (
        twice.json()["detail"] == "The organization already has a secret named _TOKEN_2"
    )
    other = await _create(client, org, "OTHER")
    renamed = await client.patch(
        f"{secrets(org)}/{other['id']}", json={"name": "_TOKEN_2"}
    )
    assert renamed.status_code == 409
    assert (
        await client.patch(f"{secrets(org)}/{first['id']}", json={"value": None})
    ).status_code == 422

    await _create_own(client, org, "Orbie", "_TOKEN_2")
    await _create_own(client, org, "Codie", "_TOKEN_2")
    own_twice = await client.post(
        own(org, "Orbie"), json={"name": "_TOKEN_2", "value": "v"}
    )
    assert own_twice.status_code == 409
    assert own_twice.json()["detail"] == "Orbie already has a secret named _TOKEN_2"


async def test_the_organizations_secret_wins_over_an_own_one_of_its_name(
    client: AsyncClient, secrets_org: Org
) -> None:
    org = secrets_org
    await _create_own(client, org, "Orbie", "GITHUB_TOKEN")
    other_own = await _create_own(client, org, "Orbie", "WANDB_API_KEY")
    organization = await _create(client, org, "GITHUB_TOKEN")

    await _forget_messages(org)
    gave = await client.post(
        given(org, "Orbie"), json={"secret_ids": [organization["id"]]}
    )
    assert gave.status_code == 200, gave.text
    assert _names(gave) == ["GITHUB_TOKEN"]
    assert await _notified(org) == {"Orbie"}
    again = await client.post(
        given(org, "Orbie"), json={"secret_ids": [organization["id"]]}
    )
    assert again.status_code == 409
    assert again.json()["detail"] == "Orbie already has GITHUB_TOKEN"

    refused = await client.post(
        own(org, "Orbie"), json={"name": "GITHUB_TOKEN", "value": "v"}
    )
    assert refused.status_code == 409
    assert refused.json()["detail"] == (
        "The organization gave Orbie a secret named GITHUB_TOKEN"
    )
    renamed = await client.patch(
        f"{own(org, 'Orbie')}/{other_own['id']}", json={"name": "GITHUB_TOKEN"}
    )
    assert renamed.status_code == 409
    assert _names(await client.get(own(org, "Orbie"))) == [
        "GITHUB_TOKEN",
        "WANDB_API_KEY",
    ]
    await _create_own(client, org, "Codie", "GITHUB_TOKEN")


async def test_own_secrets_belong_to_one_agent(
    client: AsyncClient, secrets_org: Org
) -> None:
    org = secrets_org
    await _forget_messages(org)
    created = await _create_own(client, org, "Orbie")
    assert await _notified(org) == {"Orbie"}
    assert "value" not in created
    assert created["created_by"]
    assert _names(await client.get(secrets(org))) == []
    assert _names(await client.get(own(org, "Codie"))) == []
    path = f"{own(org, 'Orbie')}/{created['id']}"
    assert (
        await client.patch(f"{own(org, 'Codie')}/{created['id']}", json={"tags": []})
    ).status_code == 404

    await _forget_messages(org)
    changed = await client.patch(path, json={"value": "replaced", "tags": ["ml"]})
    assert changed.status_code == 200, changed.text
    assert changed.json()["tags"] == ["ml"]
    assert "replaced" not in changed.text
    assert decrypt(await _stored_value(org, created["id"])) == "replaced"
    assert await _notified(org) == {"Orbie"}

    await _forget_messages(org)
    assert (await client.delete(path)).status_code == 204
    assert await _notified(org) == {"Orbie"}
    assert _names(await client.get(own(org, "Orbie"))) == []


async def test_rights_follow_the_role_and_the_agent_level(
    client: AsyncClient, secrets_org: Org
) -> None:
    org = secrets_org
    organization = await _create(client, org)
    user = _headers(org.personal_user)
    pixel_own = await _create_own(client, org, "Pixel", headers=user)
    assert pixel_own["created_by"] == (
        org.personal_user.full_name or org.personal_user.email
    )

    # An organization admin reads the names of a personal agent's own secrets.
    assert _names(await client.get(own(org, "Pixel"))) == ["WANDB_API_KEY"]
    pixel_path = f"{own(org, 'Pixel')}/{pixel_own['id']}"
    for change in (
        client.post(own(org, "Pixel"), json={"name": "ADMIN", "value": "v"}),
        client.patch(pixel_path, json={"value": "v"}),
        client.delete(pixel_path),
    ):
        assert (await change).status_code == 403
    assert (
        await client.post(
            given(org, "Pixel"), json={"secret_ids": [organization["id"]]}
        )
    ).status_code == 200

    assert _names(await client.get(given(org, "Pixel"), headers=user)) == [
        "GITHUB_TOKEN"
    ]
    assert (
        await client.patch(pixel_path, json={"tags": ["mine"]}, headers=user)
    ).status_code == 200
    for refused in (
        client.delete(f"{given(org, 'Pixel')}/{organization['id']}", headers=user),
        client.post(
            given(org, "Pixel"),
            json={"secret_ids": [organization["id"]]},
            headers=user,
        ),
        client.get(secrets(org), headers=user),
    ):
        assert (await refused).status_code == 403

    orbit_admin = _headers(org.orbit_admin)
    await _create_own(client, org, "Satel", headers=orbit_admin)
    await _create_own(client, org, "Satel", "ORG_ADMIN_KEY")
    assert _names(await client.get(own(org, "Satel"), headers=orbit_admin)) == [
        "ORG_ADMIN_KEY",
        "WANDB_API_KEY",
    ]
    for refused in (
        client.get(own(org, "Orbie"), headers=orbit_admin),
        client.get(given(org, "Orbie"), headers=orbit_admin),
        client.post(
            given(org, "Satel"),
            json={"secret_ids": [organization["id"]]},
            headers=orbit_admin,
        ),
        client.post(
            secrets(org), json={"name": "X", "value": "v"}, headers=orbit_admin
        ),
    ):
        assert (await refused).status_code == 403

    member = _headers(org.member)
    for refused in (
        client.get(secrets(org), headers=member),
        client.get(own(org, "Satel"), headers=member),
        client.get(given(org, "Pixel"), headers=member),
        client.post(
            own(org, "Orbie"), json={"name": "X", "value": "v"}, headers=member
        ),
    ):
        assert (await refused).status_code == 403

    permissions = {
        agent["name"]: agent["permissions"]
        for agent in (await client.get(f"{org.path}/agents")).json()
    }
    assert "own_secrets" not in permissions["Pixel"]
    assert "own_secrets" in permissions["Satel"]
    assert "own_secrets" in permissions["Orbie"]
    details = (await client.get(org.path)).json()
    assert set(details["permissions"]["agent_secret"]) == {
        "list",
        "read",
        "create",
        "update",
        "delete",
    }


async def test_only_agents_that_declared_secrets_can_get_one(
    client: AsyncClient, secrets_org: Org
) -> None:
    org = secrets_org
    refused = await client.post(
        secrets(org),
        json={"name": "TOKEN", "value": "v", "agent_ids": [org.agents["Plain"]]},
    )
    assert refused.status_code == 409
    assert refused.json()["detail"] == "Plain did not declare secrets"
    assert _names(await client.get(secrets(org))) == []

    organization = await _create(client, org)
    for request in (
        client.post(given(org, "Plain"), json={"secret_ids": [organization["id"]]}),
        client.patch(
            f"{secrets(org)}/{organization['id']}",
            json={"agent_ids": [org.agents["Plain"]]},
        ),
        client.post(own(org, "Plain"), json={"name": "TOKEN", "value": "v"}),
    ):
        response = await request
        assert response.status_code == 409
        assert response.json()["detail"] == "Plain did not declare secrets"

    # What an agent already has stays when a later pairing drops the capability.
    await client.post(given(org, "Orbie"), json={"secret_ids": [organization["id"]]})
    await _create_own(client, org, "Orbie")
    async with AsyncSession(org.engine) as session, session.begin():
        await session.execute(
            update(AgentOrm)
            .where(AgentOrm.name == "Orbie")
            .values(capabilities={"skills": {"version": 1}})
        )
    assert _names(await client.get(given(org, "Orbie"))) == ["GITHUB_TOKEN"]
    assert _names(await client.get(own(org, "Orbie"))) == ["WANDB_API_KEY"]


async def test_retired_agents_keep_secrets_that_can_only_be_taken(
    client: AsyncClient, secrets_org: Org
) -> None:
    org = secrets_org
    organization = await _create(client, org, agents=("Lumen", "Orbie"))
    taken = await _create(client, org, "TAKEN", agents=("Lumen",))
    other = await _create(client, org, "OTHER")
    own_secret = await _create_own(client, org, "Lumen")
    retired = await client.post(f"{org.path}/agents/{org.agents['Lumen']}/retire")
    assert retired.status_code == 200

    assert _names(await client.get(given(org, "Lumen"))) == ["GITHUB_TOKEN", "TAKEN"]
    assert _names(await client.get(own(org, "Lumen"))) == ["WANDB_API_KEY"]
    for request in (
        client.post(given(org, "Lumen"), json={"secret_ids": [other["id"]]}),
        client.post(own(org, "Lumen"), json={"name": "MORE", "value": "v"}),
        client.patch(f"{own(org, 'Lumen')}/{own_secret['id']}", json={"value": "v"}),
        client.patch(
            f"{secrets(org)}/{other['id']}", json={"agent_ids": [org.agents["Lumen"]]}
        ),
    ):
        response = await request
        assert response.status_code == 409
        assert response.json()["detail"] == (
            "Lumen is retired; its secrets are read only"
        )

    # Saving the agents without Lumen leaves a retired holder as it is.
    path = f"{secrets(org)}/{organization['id']}"
    kept = await client.patch(path, json={"agent_ids": [org.agents["Orbie"]]})
    assert kept.status_code == 200, kept.text
    assert [(a["name"], a["retired"]) for a in kept.json()["agents"]] == [
        ("Lumen", True),
        ("Orbie", False),
    ]

    assert (
        await client.delete(f"{given(org, 'Lumen')}/{taken['id']}")
    ).status_code == 204
    assert (
        await client.delete(f"{own(org, 'Lumen')}/{own_secret['id']}")
    ).status_code == 204
    assert (await client.delete(path)).status_code == 204
    assert _names(await client.get(given(org, "Lumen"))) == []
    assert _names(await client.get(own(org, "Lumen"))) == []


async def test_deleting_an_agent_deletes_its_own_secrets(
    client: AsyncClient, secrets_org: Org
) -> None:
    org = secrets_org
    organization = await _create(client, org, agents=("Orbie", "Codie"))
    await _create_own(client, org, "Orbie")
    await _create_own(client, org, "Codie")

    deleted = await client.delete(f"{org.path}/agents/{org.agents['Orbie']}")
    assert deleted.status_code == 204
    async with AsyncSession(org.engine) as session:
        own_secrets = await session.scalar(
            select(func.count(AgentSecretOrm.id)).where(
                AgentSecretOrm.agent_id.is_not(None)
            )
        )
        grants = await session.scalar(select(func.count(AgentSecretGrantOrm.id)))
    assert (own_secrets, grants) == (1, 1)
    remaining = (await client.get(f"{secrets(org)}/{organization['id']}")).json()
    assert [a["name"] for a in remaining["agents"]] == ["Codie"]
