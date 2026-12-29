import builtins
from typing import TYPE_CHECKING, Any

from luml_api._types import (
    AgentSecret,
    GivenAgentSecret,
    OwnAgentSecret,
    is_uuid,
)
from luml_api._utils import find_by_value

if TYPE_CHECKING:
    from luml_api._client import AsyncLumlClient, LumlClient


def _changes(
    name: str | None,
    value: str | None,
    tags: builtins.list[str] | None,
    agent_ids: builtins.list[str] | None = None,
) -> dict[str, Any]:
    changes = {"name": name, "value": value, "tags": tags, "agent_ids": agent_ids}
    return {key: item for key, item in changes.items() if item is not None}


def _find(secrets: builtins.list[AgentSecret], value: str) -> AgentSecret | None:
    return find_by_value(secrets, value, lambda secret: secret.name == value)


class _Paths:
    def __init__(self, organization: str | None) -> None:
        self._base = f"/v1/organizations/{organization}"

    def secrets(self, *parts: str) -> str:
        return "/".join([f"{self._base}/secrets", *parts])

    def given(self, agent_id: str, *parts: str) -> str:
        return "/".join([f"{self._base}/agents/{agent_id}/secrets", *parts])

    def own(self, agent_id: str, *parts: str) -> str:
        return "/".join([f"{self._base}/agents/{agent_id}/own-secrets", *parts])


class AgentSecretResource:
    """Secrets for the agents of the configured organization.

    The organization's secrets are given to agents one by one; an agent's own
    secrets belong to that agent only. No method returns a value: a value can
    only be replaced. A name is a valid environment variable name.

    Only owners and admins of the organization manage its secrets and give
    them. Who may change an agent's own secrets follows the agent's level
    (`own_secrets` in the agent's permissions). An agent gets a secret only if
    it declared the `secrets` capability.
    """

    def __init__(self, client: "LumlClient") -> None:
        self._client = client

    @property
    def _paths(self) -> _Paths:
        return _Paths(self._client.organization)

    def list(self) -> builtins.list[AgentSecret]:
        """List the organization's secrets by name, with their agents."""
        return [
            AgentSecret.model_validate(secret)
            for secret in self._client.get(self._paths.secrets())
        ]

    def get(self, secret_value: str) -> AgentSecret | None:
        """Get an organization secret by ID or name."""
        if is_uuid(secret_value):
            return AgentSecret.model_validate(
                self._client.get(self._paths.secrets(secret_value))
            )
        return _find(self.list(), secret_value)

    def create(
        self,
        name: str,
        value: str,
        tags: builtins.list[str] | None = None,
        agent_ids: builtins.list[str] | None = None,
    ) -> AgentSecret:
        """
        Create an organization secret and give it to the listed agents.

        Raises:
            ConflictError: If the organization has a secret of that name, or a
                listed agent is retired or did not declare secrets.
        """
        return AgentSecret.model_validate(
            self._client.post(
                self._paths.secrets(),
                json={
                    "name": name,
                    "value": value,
                    "tags": tags or [],
                    "agent_ids": agent_ids or [],
                },
            )
        )

    def update(
        self,
        secret_id: str,
        *,
        name: str | None = None,
        value: str | None = None,
        tags: builtins.list[str] | None = None,
        agent_ids: builtins.list[str] | None = None,
    ) -> AgentSecret:
        """
        Change an organization secret; what is not passed stays.

        `value` replaces the value. `agent_ids` is the whole list of active
        agents that have the secret: an agent left out loses it. Retired agents
        keep it and are never listed.
        """
        return AgentSecret.model_validate(
            self._client.patch(
                self._paths.secrets(secret_id),
                json=_changes(name, value, tags, agent_ids),
            )
        )

    def delete(self, secret_id: str) -> None:
        """Delete an organization secret and take it from every agent."""
        return self._client.delete(self._paths.secrets(secret_id))

    def list_given(self, agent_id: str) -> builtins.list[GivenAgentSecret]:
        """List the organization's secrets an agent has."""
        return [
            GivenAgentSecret.model_validate(secret)
            for secret in self._client.get(self._paths.given(agent_id))
        ]

    def give(
        self, agent_id: str, secret_ids: builtins.list[str]
    ) -> builtins.list[GivenAgentSecret]:
        """
        Give organization secrets to an agent; returns all it has.

        An own secret of the same name yields: the agent gets the
        organization's.

        Raises:
            ConflictError: If the agent already has one of them, is retired or
                did not declare secrets.
        """
        return [
            GivenAgentSecret.model_validate(secret)
            for secret in self._client.post(
                self._paths.given(agent_id), json={"secret_ids": secret_ids}
            )
        ]

    def take(self, agent_id: str, secret_id: str) -> None:
        """Take an organization secret away from an agent, also a retired one."""
        return self._client.delete(self._paths.given(agent_id, secret_id))

    def list_own(self, agent_id: str) -> builtins.list[OwnAgentSecret]:
        """List an agent's own secrets by name, with who added them."""
        return [
            OwnAgentSecret.model_validate(secret)
            for secret in self._client.get(self._paths.own(agent_id))
        ]

    def create_own(
        self,
        agent_id: str,
        name: str,
        value: str,
        tags: builtins.list[str] | None = None,
    ) -> OwnAgentSecret:
        """
        Create an own secret of an agent.

        Raises:
            ConflictError: If the agent has a secret of that name, the
                organization gave it one, or it is retired or did not declare
                secrets.
        """
        return OwnAgentSecret.model_validate(
            self._client.post(
                self._paths.own(agent_id),
                json={"name": name, "value": value, "tags": tags or []},
            )
        )

    def update_own(
        self,
        agent_id: str,
        secret_id: str,
        *,
        name: str | None = None,
        value: str | None = None,
        tags: builtins.list[str] | None = None,
    ) -> OwnAgentSecret:
        """Change an agent's own secret; what is not passed stays."""
        return OwnAgentSecret.model_validate(
            self._client.patch(
                self._paths.own(agent_id, secret_id), json=_changes(name, value, tags)
            )
        )

    def delete_own(self, agent_id: str, secret_id: str) -> None:
        """Delete an agent's own secret, also of a retired agent."""
        return self._client.delete(self._paths.own(agent_id, secret_id))


class AsyncAgentSecretResource:
    """Async variant of `AgentSecretResource`."""

    def __init__(self, client: "AsyncLumlClient") -> None:
        self._client = client

    @property
    def _paths(self) -> _Paths:
        return _Paths(self._client.organization)

    async def list(self) -> builtins.list[AgentSecret]:
        return [
            AgentSecret.model_validate(secret)
            for secret in await self._client.get(self._paths.secrets())
        ]

    async def get(self, secret_value: str) -> AgentSecret | None:
        if is_uuid(secret_value):
            return AgentSecret.model_validate(
                await self._client.get(self._paths.secrets(secret_value))
            )
        return _find(await self.list(), secret_value)

    async def create(
        self,
        name: str,
        value: str,
        tags: builtins.list[str] | None = None,
        agent_ids: builtins.list[str] | None = None,
    ) -> AgentSecret:
        return AgentSecret.model_validate(
            await self._client.post(
                self._paths.secrets(),
                json={
                    "name": name,
                    "value": value,
                    "tags": tags or [],
                    "agent_ids": agent_ids or [],
                },
            )
        )

    async def update(
        self,
        secret_id: str,
        *,
        name: str | None = None,
        value: str | None = None,
        tags: builtins.list[str] | None = None,
        agent_ids: builtins.list[str] | None = None,
    ) -> AgentSecret:
        return AgentSecret.model_validate(
            await self._client.patch(
                self._paths.secrets(secret_id),
                json=_changes(name, value, tags, agent_ids),
            )
        )

    async def delete(self, secret_id: str) -> None:
        return await self._client.delete(self._paths.secrets(secret_id))

    async def list_given(self, agent_id: str) -> builtins.list[GivenAgentSecret]:
        return [
            GivenAgentSecret.model_validate(secret)
            for secret in await self._client.get(self._paths.given(agent_id))
        ]

    async def give(
        self, agent_id: str, secret_ids: builtins.list[str]
    ) -> builtins.list[GivenAgentSecret]:
        return [
            GivenAgentSecret.model_validate(secret)
            for secret in await self._client.post(
                self._paths.given(agent_id), json={"secret_ids": secret_ids}
            )
        ]

    async def take(self, agent_id: str, secret_id: str) -> None:
        return await self._client.delete(self._paths.given(agent_id, secret_id))

    async def list_own(self, agent_id: str) -> builtins.list[OwnAgentSecret]:
        return [
            OwnAgentSecret.model_validate(secret)
            for secret in await self._client.get(self._paths.own(agent_id))
        ]

    async def create_own(
        self,
        agent_id: str,
        name: str,
        value: str,
        tags: builtins.list[str] | None = None,
    ) -> OwnAgentSecret:
        return OwnAgentSecret.model_validate(
            await self._client.post(
                self._paths.own(agent_id),
                json={"name": name, "value": value, "tags": tags or []},
            )
        )

    async def update_own(
        self,
        agent_id: str,
        secret_id: str,
        *,
        name: str | None = None,
        value: str | None = None,
        tags: builtins.list[str] | None = None,
    ) -> OwnAgentSecret:
        return OwnAgentSecret.model_validate(
            await self._client.patch(
                self._paths.own(agent_id, secret_id), json=_changes(name, value, tags)
            )
        )

    async def delete_own(self, agent_id: str, secret_id: str) -> None:
        return await self._client.delete(self._paths.own(agent_id, secret_id))
