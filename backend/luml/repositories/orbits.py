from typing import Any
from uuid import UUID

from sqlalchemy import case, delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from luml.infra import agent_transports
from luml.infra.exceptions import (
    DatabaseConstraintError,
    InsufficientPermissionsError,
    NotFoundError,
    OrbitError,
    OrbitLevelAgentMembershipError,
    OrbitNotFoundError,
)
from luml.models import (
    AgentOrm,
    BeltOrm,
    CollectionOrm,
    OrbitAgentOrm,
    OrbitMembersOrm,
    OrbitOrm,
)
from luml.repositories.agent_access import lock_active_agents
from luml.repositories.agents import retire_agents
from luml.repositories.base import CrudMixin, RepositoryBase
from luml.repositories.limits import OrganizationResource, reserve_organization_slot
from luml.schemas.orbit import (
    AgentOrbit,
    Orbit,
    OrbitCreateIn,
    OrbitDetails,
    OrbitMember,
    OrbitMemberCreate,
    OrbitRole,
    OrbitUpdate,
    UpdateOrbitMember,
)
from luml.utils.organizations import convert_orbit_simple_members


class OrbitRepository(RepositoryBase, CrudMixin):
    async def get_organization_orbits(
        self, organization_id: UUID, user_id: UUID
    ) -> list[Orbit]:
        async with self._get_session() as session:
            result = await session.execute(
                select(OrbitOrm, OrbitMembersOrm.role)
                .outerjoin(
                    OrbitMembersOrm,
                    (OrbitMembersOrm.orbit_id == OrbitOrm.id)
                    & (OrbitMembersOrm.user_id == user_id),
                )
                .where(OrbitOrm.organization_id == organization_id)
            )
            return [
                orbit.to_orbit().model_copy(
                    update={"role": OrbitRole(role) if role else None}
                )
                for orbit, role in result.all()
            ]

    async def get_organization_orbits_for_user(
        self, organization_id: UUID, user_id: UUID
    ) -> list[Orbit]:
        async with self._get_session() as session:
            result = await session.execute(
                select(OrbitOrm, OrbitMembersOrm.role)
                .join(OrbitMembersOrm, OrbitMembersOrm.orbit_id == OrbitOrm.id)
                .where(
                    OrbitOrm.organization_id == organization_id,
                    OrbitMembersOrm.user_id == user_id,
                )
            )
            db_orbits = result.all()

            return [
                Orbit(
                    id=orbit.id,
                    name=orbit.name,
                    organization_id=orbit.organization_id,
                    bucket_secret_id=orbit.bucket_secret_id,
                    relay_id=orbit.relay_id,
                    total_members=orbit.total_members,
                    total_collections=orbit.total_collections,
                    role=role,
                    created_at=orbit.created_at,
                    updated_at=orbit.updated_at,
                )
                for orbit, role in db_orbits
            ]

    async def get_orbit(
        self, orbit_id: UUID, organization_id: UUID
    ) -> OrbitDetails | None:
        async with self._get_session() as session:
            db_orbit = await self.get_model_where(
                session,
                OrbitOrm,
                OrbitOrm.id == orbit_id,
                OrbitOrm.organization_id == organization_id,
                options=[
                    selectinload(OrbitOrm.members).selectinload(OrbitMembersOrm.user),
                    selectinload(OrbitOrm.agents)
                    .defer(AgentOrm.role)
                    .defer(AgentOrm.api_key_hash),
                ],
            )

            if not db_orbit:
                return None

            db_orbit.members.sort(
                key=lambda m: {OrbitRole.ADMIN: 1, OrbitRole.MEMBER: 2}.get(
                    OrbitRole(m.role), 3
                )
            )

            tags_query = select(CollectionOrm.tags).where(
                CollectionOrm.orbit_id == orbit_id,
                CollectionOrm.tags.is_not(None),
            )
            tags_query_result = await session.execute(tags_query)
            collections_tags = self.collect_unique_values_from_array_column(
                tags_query_result.all()
            )

            orbit_details = db_orbit.to_orbit_details()
            orbit_details.collections_tags = collections_tags

            return orbit_details

    async def get_orbit_simple(
        self, orbit_id: UUID, organization_id: UUID
    ) -> Orbit | None:
        async with self._get_session() as session:
            db_orbit = await self.get_model_where(
                session,
                OrbitOrm,
                OrbitOrm.id == orbit_id,
                OrbitOrm.organization_id == organization_id,
            )

            return db_orbit.to_orbit() if db_orbit else None

    async def get_orbit_by_id(self, orbit_id: UUID) -> Orbit | None:
        async with self._get_session() as session:
            db_orbit = await self.get_model(session, OrbitOrm, orbit_id)
            return db_orbit.to_orbit() if db_orbit else None

    async def create_orbit(
        self, organization_id: UUID, orbit: OrbitCreateIn
    ) -> OrbitDetails | None:
        async with self._get_session() as session, session.begin():
            await reserve_organization_slot(
                session, organization_id, OrganizationResource.ORBITS
            )
            db_orbit = OrbitOrm(
                name=orbit.name,
                bucket_secret_id=orbit.bucket_secret_id,
                relay_id=orbit.relay_id,
                organization_id=organization_id,
            )
            session.add(db_orbit)
            await session.flush()
            orbit_id = db_orbit.id
            if orbit.members:
                session.add_all(
                    OrbitMembersOrm(**member.model_dump())
                    for member in convert_orbit_simple_members(orbit_id, orbit.members)
                )
            if orbit.agent_ids:
                agents = await lock_active_agents(
                    session, organization_id, orbit.agent_ids
                )
                if any(agent.level == "orbit" for agent in agents):
                    raise OrbitLevelAgentMembershipError()
                session.add_all(
                    OrbitAgentOrm(orbit_id=orbit_id, agent_id=agent_id)
                    for agent_id in orbit.agent_ids
                )

        return await self.get_orbit(orbit_id, organization_id)

    async def set_agent_membership(
        self, organization_id: UUID, orbit_id: UUID, agent_id: UUID, *, assigned: bool
    ) -> None:
        async with self._get_session() as session, session.begin():
            orbit = await session.scalar(
                select(OrbitOrm.id)
                .where(
                    OrbitOrm.organization_id == organization_id, OrbitOrm.id == orbit_id
                )
                .with_for_update(read=True, key_share=True)
            )
            if orbit is None:
                raise OrbitNotFoundError()
            [agent] = await lock_active_agents(session, organization_id, {agent_id})
            if agent.level == "orbit":
                if assigned and agent.orbit_id == orbit_id:
                    return
                raise OrbitLevelAgentMembershipError()
            if assigned:
                await session.execute(
                    insert(OrbitAgentOrm)
                    .values(orbit_id=orbit_id, agent_id=agent_id)
                    .on_conflict_do_nothing()
                )
            else:
                await session.execute(
                    delete(OrbitAgentOrm).where(
                        OrbitAgentOrm.orbit_id == orbit_id,
                        OrbitAgentOrm.agent_id == agent_id,
                    )
                )

    async def get_agent_orbits(
        self, organization_id: UUID, agent_id: UUID, *, orbit_admin_id: UUID | None
    ) -> list[AgentOrbit]:
        async with self._get_session() as session:
            query = (
                select(OrbitOrm.id, OrbitOrm.name, OrbitAgentOrm.added_at)
                .join(OrbitAgentOrm, OrbitAgentOrm.orbit_id == OrbitOrm.id)
                .where(
                    OrbitOrm.organization_id == organization_id,
                    OrbitAgentOrm.agent_id == agent_id,
                )
                .order_by(OrbitAgentOrm.added_at, OrbitOrm.id)
            )
            if orbit_admin_id is not None:
                managed = (
                    select(OrbitMembersOrm.orbit_id)
                    .join(OrbitOrm, OrbitOrm.id == OrbitMembersOrm.orbit_id)
                    .where(
                        OrbitOrm.organization_id == organization_id,
                        OrbitMembersOrm.user_id == orbit_admin_id,
                        OrbitMembersOrm.role == OrbitRole.ADMIN,
                    )
                )
                if await session.scalar(managed.limit(1)) is None:
                    raise InsufficientPermissionsError()
                query = query.where(OrbitOrm.id.in_(managed))
            if (
                await session.scalar(
                    select(AgentOrm.id).where(
                        AgentOrm.organization_id == organization_id,
                        AgentOrm.id == agent_id,
                    )
                )
                is None
            ):
                raise NotFoundError("Agent not found")
            return [
                AgentOrbit(id=orbit_id, name=name, added_at=added_at)
                for orbit_id, name, added_at in await session.execute(query)
            ]

    async def update_orbit(
        self, orbit_id: UUID, organization_id: UUID, orbit: OrbitUpdate
    ) -> Orbit | None:
        async with self._get_session() as session:
            if orbit.bucket_secret_id is not None:
                current = await session.scalar(
                    select(OrbitOrm.bucket_secret_id)
                    .where(
                        OrbitOrm.id == orbit_id,
                        OrbitOrm.organization_id == organization_id,
                    )
                    .with_for_update()
                )
                if current is None:
                    return None
                if current != orbit.bucket_secret_id and await session.scalar(
                    select(BeltOrm.id).where(BeltOrm.orbit_id == orbit_id).limit(1)
                ):
                    raise OrbitError(
                        "Cannot change bucket secret while orbit contains belts"
                    )
            db_orbit = await self.update_model_where(
                session,
                OrbitOrm,
                orbit,
                OrbitOrm.id == orbit_id,
                OrbitOrm.organization_id == organization_id,
            )
            return db_orbit.to_orbit() if db_orbit else None

    async def delete_orbit(self, orbit_id: UUID, organization_id: UUID) -> bool:
        async with self._get_session() as session:
            # The lock waits for an orbit-level agent that is being created.
            db_orbit = await session.scalar(
                select(OrbitOrm)
                .where(
                    OrbitOrm.id == orbit_id, OrbitOrm.organization_id == organization_id
                )
                .with_for_update()
            )
            if not db_orbit:
                return False
            if await session.scalar(
                select(BeltOrm.id).where(BeltOrm.orbit_id == orbit_id).limit(1)
            ):
                raise OrbitError("Delete all belts before deleting the orbit")
            retired = await retire_agents(session, AgentOrm.orbit_id == orbit_id)
            await session.delete(db_orbit)
            await session.commit()
        for target in retired:
            await agent_transports.release(target)
        return True

    async def get_orbit_members(self, orbit_id: UUID) -> list[OrbitMember]:
        async with self._get_session() as session:
            db_members = await self.get_models_where(
                session,
                OrbitMembersOrm,
                OrbitMembersOrm.orbit_id == orbit_id,
                order_by=[
                    case(
                        (OrbitMembersOrm.role == OrbitRole.ADMIN, 1),
                        (OrbitMembersOrm.role == OrbitRole.MEMBER, 2),
                        else_=3,
                    ),
                ],
            )
            return OrbitMembersOrm.to_orbit_members_list(db_members)

    async def get_orbit_member(
        self, member_id: UUID, orbit_id: UUID
    ) -> OrbitMember | None:
        async with self._get_session() as session:
            db_member = await self.get_model_where(
                session,
                OrbitMembersOrm,
                OrbitMembersOrm.id == member_id,
                OrbitMembersOrm.orbit_id == orbit_id,
            )
            return db_member.to_orbit_member() if db_member else None

    async def get_orbit_member_where(
        self,
        *where_conditions: Any,  # noqa: ANN401
    ) -> OrbitMembersOrm | None:
        async with self._get_session() as session:
            return await self.get_model_where(
                session, OrbitMembersOrm, *where_conditions
            )

    async def create_orbit_member(self, member: OrbitMemberCreate) -> OrbitMember:
        async with self._get_session() as session:
            try:
                db_member = await self.create_model(session, OrbitMembersOrm, member)
            except IntegrityError as error:
                raise DatabaseConstraintError() from error
            return db_member.to_orbit_member()

    async def create_orbit_members(
        self, members: list[OrbitMemberCreate]
    ) -> list[OrbitMember]:
        async with self._get_session() as session:
            db_members = await self.create_models(session, OrbitMembersOrm, members)
            return [member.to_orbit_member() for member in db_members]

    async def update_orbit_member(
        self, member_id: UUID, orbit_id: UUID, member: UpdateOrbitMember
    ) -> OrbitMember | None:
        async with self._get_session() as session:
            db_member = await self.update_model_where(
                session,
                OrbitMembersOrm,
                member,
                OrbitMembersOrm.id == member_id,
                OrbitMembersOrm.orbit_id == orbit_id,
            )
            return db_member.to_orbit_member() if db_member else None

    async def delete_orbit_member(self, member_id: UUID, orbit_id: UUID) -> None:
        async with self._get_session() as session:
            return await self.delete_model_where(
                session,
                OrbitMembersOrm,
                OrbitMembersOrm.id == member_id,
                OrbitMembersOrm.orbit_id == orbit_id,
            )

    async def get_organization_orbits_count(self, organization_id: UUID) -> int:
        async with self._get_session() as session:
            return await self.get_model_count(
                session, OrbitOrm, OrbitOrm.organization_id == organization_id
            )

    async def get_orbit_members_count(self, orbit_id: UUID) -> int:
        async with self._get_session() as session:
            return (
                await session.scalar(
                    select(OrbitOrm.total_members).where(OrbitOrm.id == orbit_id)
                )
                or 0
            )

    async def get_orbit_member_role(self, orbit_id: UUID, user_id: UUID) -> str | None:
        member = await self.get_orbit_member_where(
            OrbitMembersOrm.orbit_id == orbit_id, OrbitMembersOrm.user_id == user_id
        )
        return str(member.role) if member else None
