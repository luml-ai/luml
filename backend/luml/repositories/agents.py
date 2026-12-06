from datetime import UTC, datetime
from uuid import UUID

from fastapi import status
from sqlalchemy import select

from luml.infra.exceptions import (
    ApplicationError,
    AuthError,
    BucketSecretNotFoundError,
    NotFoundError,
)
from luml.models import AgentOrm, BucketSecretOrm
from luml.repositories.base import RepositoryBase
from luml.repositories.limits import reserve_registered_organization_slot
from luml.schemas.agent import Agent, AgentCreateIn, AgentDeclaration


class AgentRepository(RepositoryBase):
    async def list_agents(self, organization_id: UUID) -> list[Agent]:
        async with self._get_session() as session:
            agents = await session.scalars(
                select(AgentOrm)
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
            agent = await session.scalar(
                select(AgentOrm)
                .where(
                    AgentOrm.organization_id == organization_id, AgentOrm.id == agent_id
                )
                .with_for_update()
            )
            if agent is None:
                raise NotFoundError("Agent not found")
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

    async def record_contact(
        self, key_hash: str, declaration: AgentDeclaration | None
    ) -> Agent:
        async with self._get_session() as session, session.begin():
            agent = await session.scalar(
                select(AgentOrm)
                .where(AgentOrm.api_key_hash == key_hash, AgentOrm.retired_at.is_(None))
                .with_for_update()
            )
            if agent is None:
                raise AuthError()
            now = datetime.now(UTC)
            if declaration is not None:
                agent.paired_at = agent.paired_at or now
                agent.harness = declaration.harness
                agent.llm = declaration.llm
                agent.client_version = declaration.client_version
                agent.capabilities = declaration.capabilities
            elif agent.paired_at is None:
                raise ApplicationError("Pair before polling", status.HTTP_409_CONFLICT)
            agent.last_seen_at = now
            return Agent.model_validate(agent)
