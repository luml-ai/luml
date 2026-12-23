import hmac
import secrets
from uuid import UUID

from luml.handlers.permissions import PermissionsHandler
from luml.handlers.skills import SkillHandler
from luml.infra import agent_transports
from luml.infra.agent_gateway import pairing_fingerprint
from luml.infra.db import engine
from luml.infra.exceptions import InsufficientPermissionsError
from luml.models.auth import AuthAgent
from luml.repositories.agent_secrets import AgentSecretRepository
from luml.repositories.agent_work import AgentWorkRepository
from luml.repositories.agents import AgentRepository
from luml.repositories.skills import SkillScope
from luml.schemas.agent import (
    Agent,
    AgentCreateIn,
    AgentDeclaration,
    AgentPairingKey,
    AgentPermission,
    AgentSetup,
    AgentUpdateIn,
    AgentWorkToken,
    SetupSecret,
)
from luml.schemas.agent_access import AgentViewer
from luml.schemas.artifacts import ArtifactDeleteURL
from luml.schemas.permissions import Action, Resource
from luml.schemas.skills import SkillFileDeletion
from luml.settings import config


def _key_hash(key: str) -> str:
    return hmac.digest(config.AUTH_SECRET_KEY.encode(), key.encode(), "sha256").hex()


def _new_pairing_key() -> tuple[str, str]:
    key = f"pair_{secrets.token_urlsafe(32)}"
    return key, _key_hash(key)


WORK_TOKEN_PREFIX = "work_"


async def update_agent_presence(agents: list[Agent]) -> None:
    offline = [a for a in agents if a.status == "offline"]
    connected = await agent_transports.present(
        ((a.id, a.transport) for a in offline),
        pairings={a.id: a.gateway_pairing for a in offline},
    )
    for agent in agents:
        if agent.id in connected:
            agent.status = "online"


class AgentHandler:
    _repository: AgentRepository = AgentRepository(engine)
    _work: AgentWorkRepository = AgentWorkRepository(engine)
    _permissions: PermissionsHandler = PermissionsHandler()
    _secrets: AgentSecretRepository = AgentSecretRepository(engine)

    async def authenticate(self, key: str) -> AuthAgent | None:
        key_hash = _key_hash(key)
        agent_id = await self._repository.active_id_for_key(key_hash)
        return AuthAgent(agent_id, key_hash) if agent_id is not None else None

    async def authenticate_work_token(self, token: str) -> AuthAgent | None:
        holder = await self._work.token_holder(_key_hash(token))
        if holder is None:
            return None
        work_id, agent_id, key_hash = holder
        return AuthAgent(agent_id, key_hash, work_id)

    async def issue_work_token(self, agent: AuthAgent, work_id: UUID) -> AgentWorkToken:
        token = f"{WORK_TOKEN_PREFIX}{secrets.token_urlsafe(32)}"
        organization_id, orbit_id = await self._work.store_token(
            work_id, agent.id, agent.key_hash, _key_hash(token)
        )
        return AgentWorkToken(
            token=token, organization_id=organization_id, orbit_id=orbit_id
        )

    async def pair(self, agent: AuthAgent, declaration: AgentDeclaration) -> Agent:
        return await self._repository.pair(agent.key_hash, declaration)

    async def matches_pairing(self, agent_id: UUID, pairing: str) -> bool:
        key_hash = await self._repository.paired_key_hash(agent_id)
        return key_hash is not None and hmac.compare_digest(
            pairing_fingerprint(key_hash).encode("ascii"), pairing.encode()
        )

    async def paired_agent(self, agent: AuthAgent) -> Agent:
        return await self._repository.get_setup(agent.key_hash)

    async def get_setup(self, agent: AuthAgent) -> AgentSetup:
        setup = await self._repository.get_setup(agent.key_hash)
        setup.skills = await SkillHandler().deliveries(setup.id)
        setup.secrets = [
            SetupSecret(name=name, value=value)
            for name, value in (await self._secrets.deliveries(setup.id)).items()
        ]
        await update_agent_presence([setup])
        return setup

    async def _viewer(self, user_id: UUID, organization_id: UUID) -> AgentViewer:
        await self._permissions.check_permissions(
            organization_id, user_id, Resource.AGENT, Action.READ
        )
        return await self._repository.viewer(organization_id, user_id)

    async def add_permissions(
        self, user_id: UUID, organization_id: UUID, agents: list[Agent]
    ) -> None:
        viewer = await self._repository.viewer(organization_id, user_id)
        for agent in agents:
            agent.permissions = viewer.permissions(agent)

    async def require(
        self,
        user_id: UUID,
        organization_id: UUID,
        agent_id: UUID,
        *needed: AgentPermission,
    ) -> list[AgentPermission]:
        """Every action on one agent passes here; none needed means any one."""
        viewer = await self._viewer(user_id, organization_id)
        granted = viewer.permissions(
            await self._repository.get_agent(organization_id, agent_id)
        )
        if not granted or not set(needed) <= set(granted):
            raise InsufficientPermissionsError()
        return granted

    async def list_agents(self, user_id: UUID, organization_id: UUID) -> list[Agent]:
        await self._permissions.check_permissions(
            organization_id, user_id, Resource.AGENT, Action.LIST
        )
        agents = await self._repository.list_agents(organization_id)
        await self.add_permissions(user_id, organization_id, agents)
        await update_agent_presence(agents)
        return agents

    async def get_agent(
        self, user_id: UUID, organization_id: UUID, agent_id: UUID
    ) -> Agent:
        viewer = await self._viewer(user_id, organization_id)
        agent = await self._repository.get_agent(organization_id, agent_id)
        agent.permissions = viewer.permissions(agent)
        await update_agent_presence([agent])
        return agent

    async def get_role(
        self, user_id: UUID, organization_id: UUID, agent_id: UUID
    ) -> str:
        await self.require(user_id, organization_id, agent_id, "role")
        return await self._repository.get_role(organization_id, agent_id)

    async def update_agent(
        self, user_id: UUID, organization_id: UUID, agent_id: UUID, data: AgentUpdateIn
    ) -> Agent:
        needed: set[AgentPermission] = set()
        if data.model_fields_set & {"name", "character", "color"}:
            needed.add("edit")
        if "role" in data.model_fields_set:
            needed.add("role")
        granted = await self.require(
            user_id, organization_id, agent_id, *(needed or {"edit"})
        )
        agent = await self._repository.update_agent(organization_id, agent_id, data)
        agent.permissions = granted
        await update_agent_presence([agent])
        return agent

    async def retire(
        self, user_id: UUID, organization_id: UUID, agent_id: UUID
    ) -> Agent:
        granted = await self.require(user_id, organization_id, agent_id, "retire")
        agent = await self._repository.retire(organization_id, agent_id)
        agent.permissions = granted
        return agent

    async def update_client(
        self, user_id: UUID, organization_id: UUID, agent_id: UUID, version: str
    ) -> Agent:
        granted = await self.require(
            user_id, organization_id, agent_id, "update_client"
        )
        agent = await self._repository.update_client(organization_id, agent_id, version)
        agent.permissions = granted
        return agent

    async def delete_urls(
        self, user_id: UUID, organization_id: UUID, agent_id: UUID
    ) -> list[ArtifactDeleteURL]:
        granted = await self.require(user_id, organization_id, agent_id, "delete")
        if "own_skills" not in granted:
            await self._repository.retire(organization_id, agent_id, allow_retired=True)
        return await SkillHandler().file_delete_urls(
            SkillScope(organization_id, agent_id)
        )

    async def delete(
        self,
        user_id: UUID,
        organization_id: UUID,
        agent_id: UUID,
        deletion: SkillFileDeletion,
    ) -> None:
        await self.require(user_id, organization_id, agent_id, "delete")
        await self._repository.delete(organization_id, agent_id, deletion)

    async def create_agent(
        self, user_id: UUID, organization_id: UUID, data: AgentCreateIn
    ) -> AgentPairingKey:
        await self._permissions.check_permissions(
            organization_id, user_id, Resource.AGENT, Action.CREATE
        )
        key, key_hash = _new_pairing_key()
        agent = await self._repository.create_agent(organization_id, data, key_hash)
        await self.add_permissions(user_id, organization_id, [agent])
        return AgentPairingKey(agent=agent, pairing_key=key)

    async def regenerate_key(
        self,
        user_id: UUID,
        organization_id: UUID,
        agent_id: UUID,
        *,
        re_pair: bool = False,
    ) -> AgentPairingKey:
        granted = await self.require(user_id, organization_id, agent_id, "pair")
        key, key_hash = _new_pairing_key()
        if re_pair:
            agent = await self._repository.re_pair(organization_id, agent_id, key_hash)
        else:
            agent = await self._repository.regenerate_key(
                organization_id, agent_id, key_hash
            )
        agent.permissions = granted
        return AgentPairingKey(agent=agent, pairing_key=key)
