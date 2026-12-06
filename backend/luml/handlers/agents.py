import hmac
import secrets
from uuid import UUID

from luml.handlers.permissions import PermissionsHandler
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


class AgentHandler:
    _repository: AgentRepository = AgentRepository(engine)
    _permissions: PermissionsHandler = PermissionsHandler()

    async def authenticate(self, key: str) -> AuthAgent | None:
        key_hash = _key_hash(key)
        agent_id = await self._repository.active_id_for_key(key_hash)
        return AuthAgent(agent_id, key_hash) if agent_id is not None else None

    async def record_contact(
        self, agent: AuthAgent, declaration: AgentDeclaration | None = None
    ) -> Agent:
        return await self._repository.record_contact(agent.key_hash, declaration)

    async def list_agents(self, user_id: UUID, organization_id: UUID) -> list[Agent]:
        await self._permissions.check_permissions(
            organization_id, user_id, Resource.AGENT, Action.LIST
        )
        return await self._repository.list_agents(organization_id)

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
