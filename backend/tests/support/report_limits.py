from uuid import UUID

from luml.repositories.limits import RegisteredLimit
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def reports_this_month(session: AsyncSession, organization_id: UUID) -> int:
    return 5


reports = RegisteredLimit("reports per month", 5, reports_this_month)


async def failing_usage(session: AsyncSession, organization_id: UUID) -> int:
    await session.execute(text("SELECT missing_column FROM organizations"))
    return 0


failing = RegisteredLimit("failing reports", 5, failing_usage)
