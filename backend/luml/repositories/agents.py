from datetime import UTC, datetime
from uuid import UUID

from fastapi import status
from sqlalchemy import delete, select
from sqlalchemy.orm import defer

from luml.infra import agent_gateway
from luml.infra.exceptions import (
    ApplicationError,
    BucketSecretNotFoundError,
)
from luml.models import AgentOrm, AgentWorkOrm, BucketSecretOrm, OrbitAgentOrm
from luml.repositories.agent_access import (
    agent_for_key,
    organization_agent,
    require_active,
)
from luml.repositories.agent_messages import stage_message
from luml.repositories.base import RepositoryBase
from luml.repositories.limits import reserve_registered_organization_slot
from luml.schemas.agent import (
    Agent,
    AgentCreateIn,
    AgentDeclaration,
    AgentSetup,
    AgentUpdateIn,
)


class AgentRepository(RepositoryBase):
    async def get_agent(self, organization_id: UUID, agent_id: UUID) -> Agent:
        async with self._get_session() as session:
            return Agent.model_validate(
                await organization_agent(session, organization_id, agent_id)
            )

    async def update_agent(
        self, organization_id: UUID, agent_id: UUID, data: AgentUpdateIn
    ) -> Agent:
        async with self._get_session() as session, session.begin():
            agent = await organization_agent(
                session, organization_id, agent_id, lock=True
            )
            require_active(agent)
            for name, value in data.model_dump(exclude_unset=True).items():
                setattr(agent, name, value)
            changed = session.is_modified(agent)
            key_hash = agent.api_key_hash
            if changed:
                await stage_message(session, agent.id, "setup changed", {})
            result = Agent.model_validate(agent)
        if changed and key_hash is not None:
            await agent_gateway.wake_agent(agent_id, key_hash)
        return result

    async def get_role(self, organization_id: UUID, agent_id: UUID) -> str:
        async with self._get_session() as session:
            return (await organization_agent(session, organization_id, agent_id)).role

    async def re_pair(
        self, organization_id: UUID, agent_id: UUID, key_hash: str
    ) -> Agent:
        async with self._get_session() as session, session.begin():
            agent = await organization_agent(
                session, organization_id, agent_id, lock=True
            )
            require_active(agent)
            await session.execute(
                delete(AgentWorkOrm).where(AgentWorkOrm.agent_id == agent_id)
            )
            previous_key_hash = agent.api_key_hash
            agent.api_key_hash = key_hash
            agent.paired_at = None
            result = Agent.model_validate(agent)
        if previous_key_hash is not None:
            await agent_gateway.disconnect_agent(agent_id, previous_key_hash)
        return result

    async def retire(self, organization_id: UUID, agent_id: UUID) -> Agent:
        async with self._get_session() as session, session.begin():
            agent = await organization_agent(
                session, organization_id, agent_id, lock=True
            )
            if agent.retired_at is not None:
                raise ApplicationError(
                    "Agent is already retired", status.HTTP_409_CONFLICT
                )
            agent.retired_at = datetime.now(UTC)
            agent.api_key_hash = None
            await session.execute(
                delete(OrbitAgentOrm).where(OrbitAgentOrm.agent_id == agent_id)
            )
            return Agent.model_validate(agent)

    async def delete(self, organization_id: UUID, agent_id: UUID) -> None:
        async with self._get_session() as session, session.begin():
            agent = await organization_agent(
                session, organization_id, agent_id, lock=True
            )
            await session.delete(agent)

    async def list_agents(self, organization_id: UUID) -> list[Agent]:
        async with self._get_session() as session:
            agents = await session.scalars(
                select(AgentOrm)
                .options(defer(AgentOrm.role))
                .where(AgentOrm.organization_id == organization_id)
                .order_by(AgentOrm.created_at, AgentOrm.id)
            )
            return [Agent.model_validate(agent) for agent in agents]

    async def create_agent(
        self, organization_id: UUID, data: AgentCreateIn, key_hash: str
    ) -> Agent:
        async with self._get_session() as session, session.begin():
            await reserve_registered_organization_slot(
                session, organization_id, "agents"
            )
            bucket_id = await session.scalar(
                select(BucketSecretOrm.id)
                .where(
                    BucketSecretOrm.id == data.bucket_secret_id,
                    BucketSecretOrm.organization_id == organization_id,
                )
                .with_for_update(read=True, key_share=True)
            )
            if bucket_id is None:
                raise BucketSecretNotFoundError()
            agent = AgentOrm(
                organization_id=organization_id,
                api_key_hash=key_hash,
                **data.model_dump(),
            )
            session.add(agent)
            await session.flush()
            return Agent.model_validate(agent)

    async def regenerate_key(
        self, organization_id: UUID, agent_id: UUID, key_hash: str
    ) -> Agent:
        async with self._get_session() as session, session.begin():
            agent = await organization_agent(
                session, organization_id, agent_id, lock=True
            )
            if agent.status != "not_paired":
                raise ApplicationError(
                    "Only an unpaired agent can regenerate its pairing key",
                    status.HTTP_409_CONFLICT,
                )
            agent.api_key_hash = key_hash
            return Agent.model_validate(agent)

    async def active_id_for_key(self, key_hash: str) -> UUID | None:
        async with self._get_session() as session:
            return await session.scalar(
                select(AgentOrm.id).where(
                    AgentOrm.api_key_hash == key_hash, AgentOrm.retired_at.is_(None)
                )
            )

    async def paired_key_hash(self, agent_id: UUID) -> str | None:
        async with self._get_session() as session:
            return await session.scalar(
                select(AgentOrm.api_key_hash).where(
                    AgentOrm.id == agent_id,
                    AgentOrm.paired_at.is_not(None),
                    AgentOrm.retired_at.is_(None),
                )
            )

    async def get_setup(self, key_hash: str) -> AgentSetup:
        async with self._get_session() as session:
            return AgentSetup.model_validate(await agent_for_key(session, key_hash))

    async def pair(self, key_hash: str, declaration: AgentDeclaration) -> Agent:
        async with self._get_session() as session, session.begin():
            agent = await agent_for_key(session, key_hash, pairing=True)
            now = datetime.now(UTC)
            agent.paired_at = agent.paired_at or now
            agent.harness = declaration.harness
            agent.llm = declaration.llm
            agent.client_version = declaration.client_version
            agent.capabilities = declaration.capabilities
            agent.last_seen_at = now
            return Agent.model_validate(agent)
