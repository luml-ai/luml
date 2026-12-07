from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.exc import IntegrityError

from luml.infra.agent_work import AgentWorkAccess
from luml.infra.exceptions import InsufficientPermissionsError, NotFoundError
from luml.models import (
    AgentOrm,
    AgentWorkOrm,
    OrbitMembersOrm,
    OrbitOrm,
    OrganizationMemberOrm,
    UserOrm,
)
from luml.repositories.base import RepositoryBase, is_foreign_key_violation
from luml.schemas.orbit import OrbitRole
from luml.schemas.organization import OrgRole
from luml.schemas.permissions import Action, Resource


class AgentWorkRepository(RepositoryBase):
    """Trusted packages open work and give its ID to the assigned agent."""

    async def open(
        self, *, agent_id: UUID, orbit_id: UUID, responsible_user_id: UUID
    ) -> UUID:
        work = AgentWorkOrm(
            agent_id=agent_id,
            orbit_id=orbit_id,
            responsible_user_id=responsible_user_id,
        )
        try:
            async with self._get_session() as session, session.begin():
                owner = (
                    await session.execute(
                        select(AgentOrm.level, AgentOrm.user_id).where(
                            AgentOrm.id == agent_id
                        )
                    )
                ).one_or_none()
                if (
                    owner is not None
                    and owner.level == "personal"
                    and owner.user_id != responsible_user_id
                ):
                    raise InsufficientPermissionsError(
                        "Work of a personal agent can only name its user "
                        "as the responsible person"
                    )
                session.add(work)
                await session.flush()
                return work.id
        except IntegrityError as error:
            if is_foreign_key_violation(error):
                raise NotFoundError(
                    "Orbit agent or responsible person not found"
                ) from error
            raise

    async def close(self, work_id: UUID) -> None:
        async with self._get_session() as session, session.begin():
            await session.execute(
                delete(AgentWorkOrm).where(AgentWorkOrm.id == work_id)
            )

    async def access(
        self,
        work_id: UUID,
        agent_id: UUID,
        orbit_id: UUID,
        *,
        key_hash: str | None = None,
    ) -> AgentWorkAccess:
        # The composite foreign key ties the lifetime of work to orbit membership.
        query = (
            select(
                AgentOrm.name,
                OrbitOrm.organization_id,
                UserOrm.id,
                OrbitMembersOrm.role,
                OrganizationMemberOrm.role,
            )
            .select_from(AgentWorkOrm)
            .join(AgentOrm, AgentOrm.id == AgentWorkOrm.agent_id)
            .join(OrbitOrm, OrbitOrm.id == AgentWorkOrm.orbit_id)
            .join(UserOrm, UserOrm.id == AgentWorkOrm.responsible_user_id)
            .join(
                OrbitMembersOrm,
                (OrbitMembersOrm.orbit_id == OrbitOrm.id)
                & (OrbitMembersOrm.user_id == UserOrm.id),
            )
            .join(
                OrganizationMemberOrm,
                (OrganizationMemberOrm.organization_id == OrbitOrm.organization_id)
                & (OrganizationMemberOrm.user_id == UserOrm.id),
            )
            .where(
                AgentWorkOrm.id == work_id,
                AgentOrm.id == agent_id,
                OrbitOrm.id == orbit_id,
                AgentOrm.organization_id == OrbitOrm.organization_id,
                AgentOrm.paired_at.is_not(None),
                AgentOrm.retired_at.is_(None),
                UserOrm.disabled.is_(False),
                or_(
                    AgentOrm.level != "personal",
                    AgentOrm.user_id == AgentWorkOrm.responsible_user_id,
                ),
            )
        )
        if key_hash is not None:
            query = query.where(AgentOrm.api_key_hash == key_hash)
        async with self._get_session() as session:
            row = (await session.execute(query)).one_or_none()
        if row is None:
            raise InsufficientPermissionsError()
        name, org_id, person_id, orbit_role, org_role = row
        return AgentWorkAccess(
            work_id,
            agent_id,
            name,
            orbit_id,
            org_id,
            person_id,
            OrbitRole(orbit_role),
            OrgRole(org_role),
        )

    async def credential_permitted(
        self,
        work_id: UUID,
        agent_id: UUID,
        orbit_id: UUID,
        resource: Resource,
        action: Action,
    ) -> bool:
        try:
            access = await self.access(work_id, agent_id, orbit_id)
        except InsufficientPermissionsError:
            return False
        return access.permits(resource, action)
