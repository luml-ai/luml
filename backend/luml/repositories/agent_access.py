from uuid import UUID

from fastapi import status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from luml.infra.agent_transports import PRISMA_CLIENT
from luml.infra.exceptions import ApplicationError, AuthError, NotFoundError
from luml.models import AgentOrm


def require_active(agent: AgentOrm) -> None:
    if agent.retired_at is not None or agent.paired_at is None:
        raise ApplicationError(
            "Only a paired, active agent can be changed", status.HTTP_409_CONFLICT
        )


def require_prisma_client(agent: AgentOrm) -> None:
    if agent.transport != PRISMA_CLIENT:
        raise ApplicationError(
            "The agent does not use the Prisma client", status.HTTP_403_FORBIDDEN
        )


async def lock_active_agents(
    session: AsyncSession, organization_id: UUID, agent_ids: set[UUID]
) -> list[AgentOrm]:
    agents = (
        await session.scalars(
            select(AgentOrm)
            .options(
                load_only(
                    AgentOrm.paired_at,
                    AgentOrm.retired_at,
                    AgentOrm.level,
                    AgentOrm.orbit_id,
                )
            )
            .where(
                AgentOrm.organization_id == organization_id, AgentOrm.id.in_(agent_ids)
            )
            .order_by(AgentOrm.id)
            .with_for_update()
        )
    ).all()
    if len(agents) != len(agent_ids):
        raise NotFoundError("Agent not found")
    for agent in agents:
        require_active(agent)
    return list(agents)


async def agent_for_key(
    session: AsyncSession, key_hash: str, *, pairing: bool = False, lock: bool = True
) -> AgentOrm:
    query = select(AgentOrm).where(
        AgentOrm.api_key_hash == key_hash, AgentOrm.retired_at.is_(None)
    )
    agent = await session.scalar(query.with_for_update() if lock else query)
    if agent is None:
        raise AuthError()
    if not pairing and agent.paired_at is None:
        raise ApplicationError("Pair the agent first", status.HTTP_409_CONFLICT)
    return agent


async def organization_agent(
    session: AsyncSession, organization_id: UUID, agent_id: UUID, *, lock: bool = False
) -> AgentOrm:
    query = select(AgentOrm).where(
        AgentOrm.organization_id == organization_id, AgentOrm.id == agent_id
    )
    agent = await session.scalar(query.with_for_update() if lock else query)
    if agent is None:
        raise NotFoundError("Agent not found")
    return agent
