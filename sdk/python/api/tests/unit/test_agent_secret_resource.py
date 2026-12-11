from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest

from luml_api.resources.agent_secrets import (
    AgentSecretResource,
    AsyncAgentSecretResource,
)

ORG = "0199c337-09f2-7af1-af5e-83fd7a5b51a0"
SECRETS = f"/v1/organizations/{ORG}/secrets"
SECRET_ID = "0199d200-0000-7000-8000-000000000001"
AGENT_ID = "0199d200-0000-7000-8000-000000000002"
GIVEN = f"/v1/organizations/{ORG}/agents/{AGENT_ID}/secrets"
OWN = f"/v1/organizations/{ORG}/agents/{AGENT_ID}/own-secrets"


def _secret(**overrides: Any) -> dict[str, Any]:  # noqa: ANN401
    record: dict[str, Any] = {
        "id": SECRET_ID,
        "name": "GITHUB_TOKEN",
        "tags": ["repo"],
        "agents": [
            {
                "agent_id": AGENT_ID,
                "name": "Orbie",
                "character": "orbie",
                "color": "blue",
                "retired": False,
                "created_at": "2026-12-01T00:00:00Z",
            }
        ],
        "created_at": "2026-12-01T00:00:00Z",
        "updated_at": "2026-12-02T00:00:00Z",
    }
    record.update(overrides)
    return record


def _own() -> dict[str, Any]:
    return {
        "id": SECRET_ID,
        "name": "WANDB_API_KEY",
        "tags": [],
        "created_by": "Priya Nair",
        "created_at": "2026-12-01T00:00:00Z",
        "updated_at": "2026-12-01T00:00:00Z",
    }


GIVEN_SECRET = {
    "secret_id": SECRET_ID,
    "name": "GITHUB_TOKEN",
    "created_at": "2026-12-01T00:00:00Z",
}


def test_get_by_id_and_by_name(mock_sync_client: Mock) -> None:
    resource = AgentSecretResource(mock_sync_client)
    mock_sync_client.get.return_value = _secret()
    by_id = resource.get(SECRET_ID)
    mock_sync_client.get.assert_called_with(f"{SECRETS}/{SECRET_ID}")

    mock_sync_client.get.return_value = [_secret(), _secret(id=AGENT_ID, name="X")]
    by_name = resource.get("GITHUB_TOKEN")
    mock_sync_client.get.assert_called_with(SECRETS)

    assert by_id is not None
    assert by_name is not None
    assert by_name.id == by_id.id == SECRET_ID
    assert by_id.agents[0].name == "Orbie"
    assert resource.get("MISSING") is None


def test_create_sends_the_value_and_the_agents(mock_sync_client: Mock) -> None:
    mock_sync_client.post.return_value = _secret()

    created = AgentSecretResource(mock_sync_client).create(
        "GITHUB_TOKEN", "ghp-value", agent_ids=[AGENT_ID]
    )

    mock_sync_client.post.assert_called_once_with(
        SECRETS,
        json={
            "name": "GITHUB_TOKEN",
            "value": "ghp-value",
            "tags": [],
            "agent_ids": [AGENT_ID],
        },
    )
    assert not hasattr(created, "value")


def test_update_sends_only_what_changes(mock_sync_client: Mock) -> None:
    mock_sync_client.patch.return_value = _secret()
    resource = AgentSecretResource(mock_sync_client)

    resource.update(SECRET_ID, value="ghp-new")
    mock_sync_client.patch.assert_called_with(
        f"{SECRETS}/{SECRET_ID}", json={"value": "ghp-new"}
    )
    resource.update(SECRET_ID, tags=[], agent_ids=[])
    mock_sync_client.patch.assert_called_with(
        f"{SECRETS}/{SECRET_ID}", json={"tags": [], "agent_ids": []}
    )


def test_give_take_and_list_an_agents_secrets(mock_sync_client: Mock) -> None:
    resource = AgentSecretResource(mock_sync_client)
    mock_sync_client.post.return_value = [GIVEN_SECRET]
    given = resource.give(AGENT_ID, [SECRET_ID])
    mock_sync_client.post.assert_called_once_with(
        GIVEN, json={"secret_ids": [SECRET_ID]}
    )
    assert [secret.name for secret in given] == ["GITHUB_TOKEN"]

    mock_sync_client.get.return_value = [GIVEN_SECRET]
    assert resource.list_given(AGENT_ID)[0].secret_id == SECRET_ID
    mock_sync_client.get.assert_called_with(GIVEN)

    resource.take(AGENT_ID, SECRET_ID)
    mock_sync_client.delete.assert_called_once_with(f"{GIVEN}/{SECRET_ID}")


def test_own_secrets(mock_sync_client: Mock) -> None:
    resource = AgentSecretResource(mock_sync_client)
    mock_sync_client.post.return_value = _own()
    created = resource.create_own(AGENT_ID, "WANDB_API_KEY", "key", tags=["ml"])
    mock_sync_client.post.assert_called_once_with(
        OWN, json={"name": "WANDB_API_KEY", "value": "key", "tags": ["ml"]}
    )
    assert created.created_by == "Priya Nair"

    mock_sync_client.patch.return_value = _own()
    resource.update_own(AGENT_ID, SECRET_ID, name="WANDB_KEY")
    mock_sync_client.patch.assert_called_once_with(
        f"{OWN}/{SECRET_ID}", json={"name": "WANDB_KEY"}
    )

    mock_sync_client.get.return_value = [_own()]
    assert [s.name for s in resource.list_own(AGENT_ID)] == ["WANDB_API_KEY"]
    resource.delete_own(AGENT_ID, SECRET_ID)
    mock_sync_client.delete.assert_called_once_with(f"{OWN}/{SECRET_ID}")


@pytest.mark.asyncio
async def test_async_resource_uses_the_same_routes(
    mock_async_client: AsyncMock,
) -> None:
    resource = AsyncAgentSecretResource(mock_async_client)
    mock_async_client.get.return_value = [_secret()]
    found = await resource.get("GITHUB_TOKEN")
    assert found is not None
    mock_async_client.get.assert_awaited_with(SECRETS)

    mock_async_client.patch.return_value = _secret()
    await resource.update(SECRET_ID, agent_ids=[AGENT_ID])
    mock_async_client.patch.assert_awaited_with(
        f"{SECRETS}/{SECRET_ID}", json={"agent_ids": [AGENT_ID]}
    )

    mock_async_client.post.return_value = [GIVEN_SECRET]
    await resource.give(AGENT_ID, [SECRET_ID])
    mock_async_client.post.assert_awaited_with(GIVEN, json={"secret_ids": [SECRET_ID]})
    await resource.take(AGENT_ID, SECRET_ID)
    await resource.delete_own(AGENT_ID, SECRET_ID)
    assert [c.args[0] for c in mock_async_client.delete.await_args_list] == [
        f"{GIVEN}/{SECRET_ID}",
        f"{OWN}/{SECRET_ID}",
    ]
