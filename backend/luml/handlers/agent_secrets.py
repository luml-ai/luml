from uuid import UUID

from luml.handlers.permissions import PermissionsHandler, orbit_author_name
from luml.infra.db import engine
from luml.infra.exceptions import InsufficientPermissionsError
from luml.repositories.agent_secrets import AgentSecretRepository
from luml.repositories.agents import AgentRepository
from luml.repositories.users import UserRepository
from luml.schemas.agent_secrets import (
    AgentSecretsGiveIn,
    GivenSecret,
    OrganizationSecret,
    OrganizationSecretCreateIn,
    OrganizationSecretUpdateIn,
    OwnSecret,
    SecretCreateIn,
    SecretUpdateIn,
)
from luml.schemas.permissions import Action, Resource


class AgentSecretHandler:
    """No response here carries a value: a person can only replace it."""

    __repository = AgentSecretRepository(engine)
    __agents = AgentRepository(engine)
    __users = UserRepository(engine)
    __permissions = PermissionsHandler()

    async def _check(
        self, organization_id: UUID, user_id: UUID, action: Action
    ) -> None:
        await self.__permissions.check_permissions(
            organization_id, user_id, Resource.AGENT_SECRET, action
        )

    async def _authorize_agent(
        self, user_id: UUID, organization_id: UUID, agent_id: UUID, *, change: bool
    ) -> None:
        """Whoever manages the agent reads both blocks; the lower block is changed
        by those with `own_secrets`."""
        await self.__permissions.check_permissions(
            organization_id, user_id, Resource.AGENT, Action.READ
        )
        viewer = await self.__agents.viewer(organization_id, user_id)
        agent = await self.__agents.get_agent(organization_id, agent_id)
        allowed = (
            "own_secrets" in viewer.permissions(agent)
            if change
            else viewer.manages(agent)
        )
        if not allowed:
            raise InsufficientPermissionsError()

    async def list_organization_secrets(
        self, user_id: UUID, organization_id: UUID
    ) -> list[OrganizationSecret]:
        await self._check(organization_id, user_id, Action.LIST)
        return await self.__repository.list_organization_secrets(organization_id)

    async def get_organization_secret(
        self, user_id: UUID, organization_id: UUID, secret_id: UUID
    ) -> OrganizationSecret:
        await self._check(organization_id, user_id, Action.READ)
        return await self.__repository.get_organization_secret(
            organization_id, secret_id
        )

    async def create_organization_secret(
        self, user_id: UUID, organization_id: UUID, data: OrganizationSecretCreateIn
    ) -> OrganizationSecret:
        await self._check(organization_id, user_id, Action.CREATE)
        author = await orbit_author_name(user_id, self.__users)
        return await self.__repository.create_organization_secret(
            organization_id, data, author
        )

    async def update_organization_secret(
        self,
        user_id: UUID,
        organization_id: UUID,
        secret_id: UUID,
        data: OrganizationSecretUpdateIn,
    ) -> OrganizationSecret:
        await self._check(organization_id, user_id, Action.UPDATE)
        return await self.__repository.update_organization_secret(
            organization_id, secret_id, data
        )

    async def delete_organization_secret(
        self, user_id: UUID, organization_id: UUID, secret_id: UUID
    ) -> None:
        await self._check(organization_id, user_id, Action.DELETE)
        await self.__repository.delete_organization_secret(organization_id, secret_id)

    async def list_given(
        self, user_id: UUID, organization_id: UUID, agent_id: UUID
    ) -> list[GivenSecret]:
        await self._authorize_agent(user_id, organization_id, agent_id, change=False)
        return await self.__repository.list_given(agent_id)

    async def give(
        self,
        user_id: UUID,
        organization_id: UUID,
        agent_id: UUID,
        data: AgentSecretsGiveIn,
    ) -> list[GivenSecret]:
        await self._check(organization_id, user_id, Action.UPDATE)
        return await self.__repository.give(organization_id, agent_id, data.secret_ids)

    async def take(
        self, user_id: UUID, organization_id: UUID, agent_id: UUID, secret_id: UUID
    ) -> None:
        await self._check(organization_id, user_id, Action.UPDATE)
        await self.__repository.take(organization_id, agent_id, secret_id)

    async def list_own(
        self, user_id: UUID, organization_id: UUID, agent_id: UUID
    ) -> list[OwnSecret]:
        await self._authorize_agent(user_id, organization_id, agent_id, change=False)
        return await self.__repository.list_own(agent_id)

    async def create_own(
        self,
        user_id: UUID,
        organization_id: UUID,
        agent_id: UUID,
        data: SecretCreateIn,
    ) -> OwnSecret:
        await self._authorize_agent(user_id, organization_id, agent_id, change=True)
        author = await orbit_author_name(user_id, self.__users)
        return await self.__repository.create_own(
            organization_id, agent_id, data, author
        )

    async def update_own(
        self,
        user_id: UUID,
        organization_id: UUID,
        agent_id: UUID,
        secret_id: UUID,
        data: SecretUpdateIn,
    ) -> OwnSecret:
        await self._authorize_agent(user_id, organization_id, agent_id, change=True)
        return await self.__repository.update_own(
            organization_id, agent_id, secret_id, data
        )

    async def delete_own(
        self, user_id: UUID, organization_id: UUID, agent_id: UUID, secret_id: UUID
    ) -> None:
        await self._authorize_agent(user_id, organization_id, agent_id, change=True)
        await self.__repository.delete_own(organization_id, agent_id, secret_id)
