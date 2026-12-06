from uuid import UUID

from luml.repositories.limits import RegisteredLimit
from sqlalchemy.ext.asyncio import AsyncSession


async def reports_this_month(session: AsyncSession, organization_id: UUID) -> int:
    return 5


reports = RegisteredLimit("reports per month", 5, reports_this_month)
