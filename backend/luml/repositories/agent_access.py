from uuid import UUID

from fastapi import status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from luml.infra.exceptions import ApplicationError, AuthError, NotFoundError
from luml.models import AgentOrm


async def agent_for_key(
    session: AsyncSession, key_hash: str, *, pairing: bool = False
) -> AgentOrm:
    agent = await session.scalar(
        select(AgentOrm)
        .where(AgentOrm.api_key_hash == key_hash, AgentOrm.retired_at.is_(None))
        .with_for_update()
    )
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
