import hmac
import secrets
from uuid import UUID

from luml.handlers.permissions import PermissionsHandler
from luml.infra.agent_gateway import connected_agents
from luml.infra.db import engine
from luml.models.auth import AuthAgent
from luml.repositories.agents import AgentRepository
from luml.schemas.agent import Agent, AgentCreateIn, AgentDeclaration, AgentPairingKey
from luml.schemas.permissions import Action, Resource
from luml.settings import config


def _key_hash(key: str) -> str:
    return hmac.digest(config.AUTH_SECRET_KEY.encode(), key.encode(), "sha256").hex()


def _new_pairing_key() -> tuple[str, str]:
    key = f"pair_{secrets.token_urlsafe(32)}"
    return key, _key_hash(key)


async def _update_presence(agents: list[Agent]) -> None:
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

    async def is_paired(self, agent_id: UUID) -> bool:
        return await self._repository.is_paired(agent_id)

    async def get_setup(self, agent: AuthAgent) -> Agent:
        setup = await self._repository.get_setup(agent.key_hash)
        await _update_presence([setup])
        return setup

    async def list_agents(self, user_id: UUID, organization_id: UUID) -> list[Agent]:
        await self._permissions.check_permissions(
            organization_id, user_id, Resource.AGENT, Action.LIST
        )
        agents = await self._repository.list_agents(organization_id)
        await _update_presence(agents)
        return agents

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
        self, user_id: UUID, organization_id: UUID, agent_id: UUID
    ) -> AgentPairingKey:
        await self._permissions.check_permissions(
            organization_id, user_id, Resource.AGENT, Action.UPDATE
        )
        key, key_hash = _new_pairing_key()
        agent = await self._repository.regenerate_key(
            organization_id, agent_id, key_hash
        )
        return AgentPairingKey(agent=agent, pairing_key=key)
