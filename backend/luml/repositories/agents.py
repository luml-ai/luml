from datetime import UTC, datetime
from uuid import UUID

from fastapi import status
from sqlalchemy import ColumnElement, delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from luml.infra import agent_transports
from luml.infra.agent_transports import AgentTarget
from luml.infra.exceptions import (
    ApplicationError,
    BucketSecretNotFoundError,
    NotFoundError,
    OrbitNotFoundError,
)
from luml.models import (
    AgentMessageOrm,
    AgentOrm,
    AgentWorkOrm,
    BucketSecretOrm,
    OrbitAgentOrm,
    OrbitMembersOrm,
    OrbitOrm,
    OrganizationMemberOrm,
)
from luml.repositories.agent_access import (
    agent_for_key,
    organization_agent,
    require_active,
    require_prisma_client,
)
from luml.repositories.agent_messages import (
    cancel_memory_operation,
    mark_agent_seen,
    stage_message,
)
from luml.repositories.base import RepositoryBase
from luml.repositories.limits import reserve_registered_organization_slot
from luml.repositories.skills import delete_own_skills
from luml.schemas.agent import (
    Agent,
    AgentCreateIn,
    AgentDeclaration,
    AgentSetup,
    AgentUpdateIn,
)
from luml.schemas.agent_access import AgentViewer
from luml.schemas.orbit import OrbitRole
from luml.schemas.organization import OrgRole
from luml.schemas.skills import SkillFileDeletion


async def _retire(session: AsyncSession, agent: AgentOrm) -> None:
    agent.backup_schedule = None
    agent.next_backup_at = None
    await cancel_memory_operation(session, agent)
    agent.memory_error = None
    agent.retired_at = datetime.now(UTC)
    agent.api_key_hash = None
    await session.execute(
        delete(OrbitAgentOrm).where(OrbitAgentOrm.agent_id == agent.id)
    )


async def retire_agents(
    session: AsyncSession, *conditions: ColumnElement[bool]
) -> list[AgentTarget]:
    """Retire the active agents that lost their owner, in the caller's transaction.

    The caller releases the returned agents from their transports after commit.
    """
    agents = (
        await session.scalars(
            select(AgentOrm)
            .where(AgentOrm.retired_at.is_(None), *conditions)
            .order_by(AgentOrm.id)
            .with_for_update()
        )
    ).all()
    for agent in agents:
        await _retire(session, agent)
    return [AgentTarget.of(agent) for agent in agents]


async def gateway_unreached_agents(
    session: AsyncSession, organization_id: UUID
) -> list[AgentTarget]:
    """Active agents of the organization that the gateway's organization-wide
    disconnect does not reach. Read them before deleting the organization."""
    agents = await session.scalars(
        select(AgentOrm).where(
            AgentOrm.organization_id == organization_id,
            AgentOrm.retired_at.is_(None),
            AgentOrm.transport != agent_transports.PRISMA_CLIENT,
        )
    )
    return [AgentTarget.of(agent) for agent in agents]


async def _lock_owner(
    session: AsyncSession, organization_id: UUID, data: AgentCreateIn
) -> None:
    if data.orbit_id is not None:
        orbit = await session.scalar(
            select(OrbitOrm.id)
            .where(
                OrbitOrm.id == data.orbit_id,
                OrbitOrm.organization_id == organization_id,
            )
            .with_for_update(key_share=True)
        )
        if orbit is None:
            raise OrbitNotFoundError()
    if data.user_id is not None:
        member = await session.scalar(
            select(OrganizationMemberOrm.id)
            .where(
                OrganizationMemberOrm.user_id == data.user_id,
                OrganizationMemberOrm.organization_id == organization_id,
            )
            .with_for_update(key_share=True)
        )
        if member is None:
            raise NotFoundError("The user is not a member of the organization")


class AgentRepository(RepositoryBase):
    async def viewer(self, organization_id: UUID, user_id: UUID) -> AgentViewer:
        async with self._get_session() as session:
            role = await session.scalar(
                select(OrganizationMemberOrm.role).where(
                    OrganizationMemberOrm.organization_id == organization_id,
                    OrganizationMemberOrm.user_id == user_id,
                )
            )
            admin_orbits = await session.scalars(
                select(OrbitMembersOrm.orbit_id)
                .join(OrbitOrm, OrbitOrm.id == OrbitMembersOrm.orbit_id)
                .where(
                    OrbitOrm.organization_id == organization_id,
                    OrbitMembersOrm.user_id == user_id,
                    OrbitMembersOrm.role == OrbitRole.ADMIN,
                )
            )
            return AgentViewer(
                user_id=user_id,
                org_role=OrgRole(role) if role else None,
                admin_orbit_ids=frozenset(admin_orbits),
            )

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
            target = AgentTarget.of(agent)
            if changed:
                await stage_message(session, agent.id, "setup changed", {})
            result = Agent.model_validate(agent)
        if changed:
            await agent_transports.wake(target)
        return result

    async def get_role(self, organization_id: UUID, agent_id: UUID) -> str:
        async with self._get_session() as session:
            return (await organization_agent(session, organization_id, agent_id)).role

    async def update_client(
        self, organization_id: UUID, agent_id: UUID, version: str
    ) -> Agent:
        async with self._get_session() as session, session.begin():
            agent = await organization_agent(
                session, organization_id, agent_id, lock=True
            )
            require_active(agent)
            if not agent.supports_client_update:
                raise ApplicationError(
                    "Agent does not support updates", status.HTTP_409_CONFLICT
                )
            if not await agent_transports.reachable(agent):
                raise ApplicationError("Agent is offline", status.HTTP_409_CONFLICT)
            requested = agent.client_update
            if requested is None or requested.version != version:
                raise ApplicationError(
                    "The requested client update is unavailable",
                    status.HTTP_409_CONFLICT,
                )
            if requested.status != "updating":
                message, _ = await stage_message(
                    session,
                    agent.id,
                    "update",
                    {"target": "client", "version": requested.version},
                    key="client",
                )
                agent.update_message_id = message.id
                agent.update_version = requested.version
                agent.update_failure = None
            target = AgentTarget.of(agent)
            result = Agent.model_validate(agent)
            result.status = "online"
        if requested.status != "updating":
            await agent_transports.wake(target)
        return result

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
            await cancel_memory_operation(session, agent)
            agent.next_backup_at = None
            agent.memory_error = None
            previous = AgentTarget.of(agent)
            await session.execute(
                delete(AgentMessageOrm).where(
                    AgentMessageOrm.agent_id == agent_id,
                    AgentMessageOrm.type == "update",
                    AgentMessageOrm.key == "client",
                )
            )
            agent.clear_client_update()
            agent.api_key_hash = key_hash
            agent.paired_at = None
            result = Agent.model_validate(agent)
        if previous.key_hash is not None:
            await agent_transports.release(previous)
        return result

    async def retire(
        self, organization_id: UUID, agent_id: UUID, *, allow_retired: bool = False
    ) -> Agent:
        async with self._get_session() as session, session.begin():
            agent = await organization_agent(
                session, organization_id, agent_id, lock=True
            )
            if agent.retired_at is not None:
                if allow_retired:
                    return Agent.model_validate(agent)
                raise ApplicationError(
                    "Agent is already retired", status.HTTP_409_CONFLICT
                )
            await _retire(session, agent)
            result = Agent.model_validate(agent)
        await agent_transports.release(AgentTarget(agent_id, result.transport))
        return result

    async def delete(
        self, organization_id: UUID, agent_id: UUID, deletion: SkillFileDeletion
    ) -> None:
        async with self._get_session() as session, session.begin():
            agent = await organization_agent(
                session, organization_id, agent_id, lock=True
            )
            await delete_own_skills(session, agent, deletion)
            if deletion.failed:
                return
            await cancel_memory_operation(session, agent)
            target = AgentTarget(agent_id, agent.transport)
            await session.delete(agent)
        await agent_transports.release(target)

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
            await _lock_owner(session, organization_id, data)
            agent = AgentOrm(
                organization_id=organization_id,
                api_key_hash=key_hash,
                **data.model_dump(),
            )
            session.add(agent)
            await session.flush()
            if data.orbit_id is not None:
                session.add(OrbitAgentOrm(orbit_id=data.orbit_id, agent_id=agent.id))
                await session.flush()
            await session.refresh(agent)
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
                    AgentOrm.transport == agent_transports.PRISMA_CLIENT,
                )
            )

    async def get_setup(self, key_hash: str) -> AgentSetup:
        async with self._get_session() as session:
            agent = await agent_for_key(session, key_hash)
            require_prisma_client(agent)
            return AgentSetup.model_validate(agent)

    async def pair(self, key_hash: str, declaration: AgentDeclaration) -> Agent:
        async with self._get_session() as session, session.begin():
            agent = await agent_for_key(session, key_hash, pairing=True)
            require_prisma_client(agent)
            now = datetime.now(UTC)
            if agent.harness != declaration.harness or agent.capabilities.get(
                "memory"
            ) != declaration.capabilities.get("memory"):
                await cancel_memory_operation(session, agent)
                agent.next_backup_at = None
                agent.memory_error = None
            agent.paired_at = agent.paired_at or now
            agent.harness = declaration.harness
            agent.llm = declaration.llm
            agent.client_version = declaration.client_version
            agent.capabilities = declaration.capabilities
            await mark_agent_seen(session, agent, now)
            # A fresh client process declares itself even within the online window.
            agent.declared_at = now
            if agent.update_failure and agent.installed_update:
                agent.clear_client_update()
            return Agent.model_validate(agent)
