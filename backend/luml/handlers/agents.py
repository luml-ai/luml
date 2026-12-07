import hmac
import secrets
from uuid import UUID

from luml.handlers.permissions import PermissionsHandler
from luml.infra.agent_gateway import (
    connected_agents,
    disconnect_agent,
    pairing_fingerprint,
)
from luml.infra.db import engine
from luml.models.auth import AuthAgent
from luml.repositories.agents import AgentRepository
from luml.schemas.agent import (
    Agent,
    AgentCreateIn,
    AgentDeclaration,
    AgentPairingKey,
    AgentSetup,
    AgentUpdateIn,
)
from luml.schemas.permissions import Action, Resource
from luml.settings import config


def _key_hash(key: str) -> str:
    return hmac.digest(config.AUTH_SECRET_KEY.encode(), key.encode(), "sha256").hex()


def _new_pairing_key() -> tuple[str, str]:
    key = f"pair_{secrets.token_urlsafe(32)}"
    return key, _key_hash(key)


async def update_agent_presence(agents: list[Agent]) -> None:
    connected = await connected_agents([a.id for a in agents if a.status == "offline"])
    for agent in agents:
        if agent.id in connected:
            agent.status = "online"


class AgentHandler:
    _repository: AgentRepository = AgentRepository(engine)
    _permissions: PermissionsHandler = PermissionsHandler()

    async def authenticate(self, key: str) -> AuthAgent | None:
        key_hash = _key_hash(key)
        agent_id = await self._repository.active_id_for_key(key_hash)
        return AuthAgent(agent_id, key_hash) if agent_id is not None else None

    async def pair(self, agent: AuthAgent, declaration: AgentDeclaration) -> Agent:
        return await self._repository.pair(agent.key_hash, declaration)

    async def matches_pairing(self, agent_id: UUID, pairing: str) -> bool:
        key_hash = await self._repository.paired_key_hash(agent_id)
        return key_hash is not None and hmac.compare_digest(
            pairing_fingerprint(key_hash).encode("ascii"), pairing.encode()
        )

    async def get_setup(self, agent: AuthAgent) -> AgentSetup:
        setup = await self._repository.get_setup(agent.key_hash)
        await update_agent_presence([setup])
        return setup

    async def list_agents(self, user_id: UUID, organization_id: UUID) -> list[Agent]:
        await self._permissions.check_permissions(
            organization_id, user_id, Resource.AGENT, Action.LIST
        )
        agents = await self._repository.list_agents(organization_id)
        await update_agent_presence(agents)
        return agents

    async def get_agent(
        self, user_id: UUID, organization_id: UUID, agent_id: UUID
    ) -> Agent:
        await self._permissions.check_permissions(
            organization_id, user_id, Resource.AGENT, Action.READ
        )
        agent = await self._repository.get_agent(organization_id, agent_id)
        await update_agent_presence([agent])
        return agent

    async def get_role(
        self, user_id: UUID, organization_id: UUID, agent_id: UUID
    ) -> str:
        await self._permissions.check_permissions(
            organization_id, user_id, Resource.AGENT, Action.UPDATE
        )
        return await self._repository.get_role(organization_id, agent_id)

    async def update_agent(
        self, user_id: UUID, organization_id: UUID, agent_id: UUID, data: AgentUpdateIn
    ) -> Agent:
        await self._permissions.check_permissions(
            organization_id, user_id, Resource.AGENT, Action.UPDATE
        )
        agent = await self._repository.update_agent(organization_id, agent_id, data)
        await update_agent_presence([agent])
        return agent

    async def retire(
        self, user_id: UUID, organization_id: UUID, agent_id: UUID
    ) -> Agent:
        await self._permissions.check_permissions(
            organization_id, user_id, Resource.AGENT, Action.UPDATE
        )
        agent = await self._repository.retire(organization_id, agent_id)
        await disconnect_agent(agent_id)
        return agent

    async def update_client(
        self, user_id: UUID, organization_id: UUID, agent_id: UUID, version: str
    ) -> Agent:
        await self._permissions.check_permissions(
            organization_id, user_id, Resource.AGENT, Action.UPDATE
        )
        return await self._repository.update_client(organization_id, agent_id, version)

    async def delete(
        self, user_id: UUID, organization_id: UUID, agent_id: UUID
    ) -> None:
        await self._permissions.check_permissions(
            organization_id, user_id, Resource.AGENT, Action.DELETE
        )
        await self._repository.delete(organization_id, agent_id)
        await disconnect_agent(agent_id)

    async def create_agent(
        self, user_id: UUID, organization_id: UUID, data: AgentCreateIn
    ) -> AgentPairingKey:
        await self._permissions.check_permissions(
            organization_id, user_id, Resource.AGENT, Action.CREATE
        )
        key, key_hash = _new_pairing_key()
        agent = await self._repository.create_agent(organization_id, data, key_hash)
        return AgentPairingKey(agent=agent, pairing_key=key)

    async def regenerate_key(
        self,
        user_id: UUID,
        organization_id: UUID,
        agent_id: UUID,
        *,
        re_pair: bool = False,
    ) -> AgentPairingKey:
        await self._permissions.check_permissions(
            organization_id, user_id, Resource.AGENT, Action.UPDATE
        )
        key, key_hash = _new_pairing_key()
        if re_pair:
            agent = await self._repository.re_pair(organization_id, agent_id, key_hash)
        else:
            agent = await self._repository.regenerate_key(
                organization_id, agent_id, key_hash
            )
        return AgentPairingKey(agent=agent, pairing_key=key)
