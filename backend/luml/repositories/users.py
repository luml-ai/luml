from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from pydantic import EmailStr
from sqlalchemy import case, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from luml.infra import agent_transports
from luml.infra.agent_gateway import disconnect_organization
from luml.infra.agent_transports import AgentTarget
from luml.infra.exceptions import (
    AccountDeleteError,
    AuthError,
    DatabaseConstraintError,
    InsufficientPermissionsError,
    NotFoundError,
    OrganizationDeleteError,
)
from luml.models import (
    AgentOrm,
    ArtifactOrm,
    BeltOrm,
    OrbitMembersOrm,
    OrbitOrm,
    OrganizationInviteOrm,
    OrganizationMemberOrm,
    OrganizationOrm,
    TermsAcceptanceOrm,
    TokenBlackListOrm,
    TrackArtifactOrm,
    TrackOrm,
    UserOrm,
)
from luml.repositories.agents import gateway_unreached_agents, retire_agents
from luml.repositories.base import (
    CrudMixin,
    RepositoryBase,
    violates,
)
from luml.repositories.limits import (
    OrganizationResource,
    organization_usage_query,
    registered_limit_usage,
    reserve_organization_slot,
    reserve_user_membership_slot,
)
from luml.schemas.organization import (
    Organization,
    OrganizationCreate,
    OrganizationCreateIn,
    OrganizationDetails,
    OrganizationLimitUsage,
    OrganizationMember,
    OrganizationMemberCreate,
    OrganizationOwnerCreate,
    OrganizationSwitcher,
    OrganizationUpdate,
    OrgRole,
    UpdateOrganizationMember,
)
from luml.schemas.terms import TermsAcceptanceMethod
from luml.schemas.user import (
    AuthProvider,
    CreateUser,
    CurrentUserOut,
    UpdateUser,
    UpdateUserAPIKey,
    User,
    UserOut,
)
from luml.utils.organizations import (
    generate_organization_name,
    get_members_roles_count,
)


async def _delete_organization_with_skills(
    session: AsyncSession, organization: OrganizationOrm
) -> None:
    agents = select(AgentOrm.id).where(AgentOrm.organization_id == organization.id)
    artifact_ids = (
        await session.scalars(
            select(TrackArtifactOrm.artifact_id)
            .join(TrackOrm, TrackOrm.id == TrackArtifactOrm.track_id)
            .where(
                or_(
                    TrackOrm.organization_id == organization.id,
                    TrackOrm.agent_id.in_(agents),
                )
            )
        )
    ).all()
    await session.delete(organization)
    await session.flush()
    if artifact_ids:
        await session.execute(
            delete(ArtifactOrm).where(
                ArtifactOrm.id.in_(artifact_ids),
                ArtifactOrm.collection_id.is_(None),
                ~select(TrackArtifactOrm.id)
                .where(TrackArtifactOrm.artifact_id == ArtifactOrm.id)
                .exists(),
                ~ArtifactOrm.deployments.any(),
            )
        )


async def _organization_has_belts(session: AsyncSession, organization_id: UUID) -> bool:
    belts = (
        select(BeltOrm.id)
        .join(OrbitOrm, OrbitOrm.id == BeltOrm.orbit_id)
        .where(OrbitOrm.organization_id == organization_id)
    )
    return bool(await session.scalar(select(belts.exists())))


class UserRepository(RepositoryBase, CrudMixin):
    terms_acceptance_retention = timedelta(days=90)

    async def _purge_terms_acceptances(self, session: AsyncSession) -> None:
        await session.execute(
            delete(TermsAcceptanceOrm).where(
                TermsAcceptanceOrm.account_deleted_at
                < datetime.now(UTC) - self.terms_acceptance_retention
            )
        )

    async def create_user(
        self,
        create_user: CreateUser,
        accepted_terms_version: str | None = None,
    ) -> User:
        async with self._get_session() as session:
            db_user = UserOrm.from_user(create_user)
            session.add(db_user)

            await session.flush()
            await session.refresh(db_user)
            user_response = db_user.to_user()

            if accepted_terms_version is not None:
                await self._purge_terms_acceptances(session)
                session.add(
                    TermsAcceptanceOrm(
                        user_id=db_user.id,
                        version=accepted_terms_version,
                        method=TermsAcceptanceMethod.SIGNUP,
                    )
                )

            db_organization = OrganizationOrm(
                name=generate_organization_name(
                    create_user.email, create_user.full_name
                )
            )
            session.add(db_organization)
            await session.flush()

            db_organization_member = OrganizationMemberOrm(
                user_id=db_user.id,
                organization_id=db_organization.id,
                role=OrgRole.OWNER,
            )
            session.add(db_organization_member)

            await session.commit()
        return user_response

    async def get_user(self, email: EmailStr) -> User | None:
        async with self._get_session() as session:
            db_user = await self.get_model_where(
                session, UserOrm, UserOrm.email == email
            )
            return db_user.to_user() if db_user else None

    async def email_exists(self, email: EmailStr) -> bool:
        async with self._get_session() as session:
            return (
                await session.scalar(
                    select(UserOrm.id).where(func.lower(UserOrm.email) == email.lower())
                )
                is not None
            )

    async def get_user_by_id(self, user_id: UUID) -> User | None:
        async with self._get_session() as session:
            db_user = await self.get_model(session, UserOrm, user_id)
            return db_user.to_user() if db_user else None

    async def get_current_user_by_id(self, user_id: UUID) -> CurrentUserOut | None:
        async with self._get_session() as session:
            db_user = await self.get_model(session, UserOrm, user_id)
            return db_user.to_current_user() if db_user else None

    async def accept_terms(
        self, user_id: UUID, version: str, method: TermsAcceptanceMethod
    ) -> None:
        async with self._get_session() as session, session.begin():
            account = select(UserOrm.id).where(UserOrm.id == user_id)
            if method == TermsAcceptanceMethod.SIGNUP:
                account = account.where(
                    UserOrm.auth_method == AuthProvider.EMAIL,
                    UserOrm.email_verified.is_(False),
                )
            if await session.scalar(account.with_for_update(key_share=True)) is None:
                return
            await self._purge_terms_acceptances(session)
            await session.execute(
                insert(TermsAcceptanceOrm)
                .values(user_id=user_id, version=version, method=method)
                .on_conflict_do_nothing(constraint="uq_terms_acceptances_user_version")
            )

    async def has_accepted_terms(self, user_id: UUID, version: str) -> bool:
        async with self._get_session() as session:
            return (
                await session.scalar(
                    select(TermsAcceptanceOrm.id).where(
                        TermsAcceptanceOrm.user_id == user_id,
                        TermsAcceptanceOrm.version == version,
                    )
                )
                is not None
            )

    async def get_user_created_before(
        self, email: EmailStr, moment: datetime
    ) -> User | None:
        async with self._get_session() as session:
            db_user = await self.get_model_where(
                session,
                UserOrm,
                UserOrm.email == email,
                UserOrm.created_at <= moment,
            )
            return db_user.to_user() if db_user else None

    async def get_public_user_by_id(self, user_id: UUID) -> UserOut | None:
        async with self._get_session() as session:
            db_user = await self.get_model(session, UserOrm, user_id)
            return db_user.to_public_user() if db_user else None

    async def delete_user(self, user_id: UUID) -> None:
        deleted_organizations: list[UUID] = []
        retired: list[AgentTarget] = []
        released: list[AgentTarget] = []
        async with self._get_session() as session, session.begin():
            if (
                await session.scalar(select(UserOrm.id).where(UserOrm.id == user_id))
                is None
            ):
                return

            organization_ids = select(OrganizationMemberOrm.organization_id).where(
                OrganizationMemberOrm.user_id == user_id
            )
            organizations = list(
                await session.scalars(
                    select(OrganizationOrm)
                    .where(OrganizationOrm.id.in_(organization_ids))
                    .order_by(OrganizationOrm.id)
                    .with_for_update()
                )
            )
            await session.scalar(
                select(UserOrm.id).where(UserOrm.id == user_id).with_for_update()
            )
            current_ids = set(await session.scalars(organization_ids))
            if not current_ids.issubset({org.id for org in organizations}):
                raise AccountDeleteError(
                    "Organization membership changed. "
                    "Please retry deleting your account."
                )

            for organization in organizations:
                members = (
                    await session.execute(
                        select(
                            OrganizationMemberOrm.user_id,
                            OrganizationMemberOrm.role,
                        )
                        .where(OrganizationMemberOrm.organization_id == organization.id)
                        .order_by(OrganizationMemberOrm.id)
                        .with_for_update()
                    )
                ).all()
                remaining = [member for member in members if member.user_id != user_id]
                is_owner = any(
                    member.user_id == user_id and member.role == OrgRole.OWNER
                    for member in members
                )
                if (members and not remaining) or (
                    is_owner
                    and not any(member.role == OrgRole.OWNER for member in remaining)
                ):
                    if await _organization_has_belts(session, organization.id):
                        raise AccountDeleteError(
                            f"Delete all belts in {organization.name} "
                            "before deleting your account"
                        )
                    deleted_organizations.append(organization.id)
                    released += await gateway_unreached_agents(session, organization.id)
                    await _delete_organization_with_skills(session, organization)

            retired = await retire_agents(session, AgentOrm.user_id == user_id)
            await self._purge_terms_acceptances(session)
            await session.execute(
                update(TermsAcceptanceOrm)
                .where(TermsAcceptanceOrm.user_id == user_id)
                .values(account_deleted_at=datetime.now(UTC))
            )
            await session.execute(delete(UserOrm).where(UserOrm.id == user_id))
        for organization_id in deleted_organizations:
            await disconnect_organization(organization_id)
        for target in [*released, *retired]:
            await agent_transports.release(target)

    async def delete_signup(self, user_id: UUID) -> None:
        async with self._get_session() as session, session.begin():
            if (
                await session.scalar(
                    select(UserOrm.id)
                    .where(UserOrm.id == user_id, UserOrm.email_verified.is_(False))
                    .with_for_update()
                )
                is None
            ):
                return
            owned_organizations = select(OrganizationMemberOrm.organization_id).where(
                OrganizationMemberOrm.user_id == user_id,
                OrganizationMemberOrm.role == OrgRole.OWNER,
            )
            await session.execute(
                delete(OrganizationOrm).where(
                    OrganizationOrm.id.in_(owned_organizations)
                )
            )
            await session.execute(
                delete(TermsAcceptanceOrm).where(TermsAcceptanceOrm.user_id == user_id)
            )
            await session.execute(delete(UserOrm).where(UserOrm.id == user_id))

    async def update_user(
        self,
        update_user: UpdateUser,
        *,
        discard_terms_acceptances: bool = False,
    ) -> bool:
        async with self._get_session() as session:
            changed = False
            query = select(UserOrm).filter(UserOrm.email == update_user.email)
            if discard_terms_acceptances:
                query = query.with_for_update()
            result = await session.execute(query)

            if not (db_user := result.scalars().first()):
                return False

            if (
                discard_terms_acceptances
                and db_user.auth_method == AuthProvider.EMAIL
                and not db_user.email_verified
            ):
                await session.execute(
                    delete(TermsAcceptanceOrm).where(
                        TermsAcceptanceOrm.user_id == db_user.id
                    )
                )

            fields_to_update = update_user.model_dump(exclude_unset=True)

            for field, value in fields_to_update.items():
                setattr(db_user, field, value)
                changed = True

            if changed:
                await session.commit()
        return changed

    async def update_user_by_id(self, user_id: UUID, fields: dict[str, Any]) -> bool:
        if not fields:
            return False
        async with self._get_session() as session, session.begin():
            updated = await session.scalar(
                update(UserOrm)
                .where(UserOrm.id == user_id)
                .values(**fields)
                .returning(UserOrm.id)
            )
            return updated is not None

    async def update_password(
        self,
        user_id: UUID,
        hashed_password: str,
        *,
        reset_token: tuple[str, int] | None = None,
    ) -> bool:
        async with self._get_session() as session, session.begin():
            if reset_token is not None:
                token, expire_at = reset_token
                consumed = await session.scalar(
                    insert(TokenBlackListOrm)
                    .values(token=token, expire_at=expire_at)
                    .on_conflict_do_nothing(constraint="uq_token_black_list_token")
                    .returning(TokenBlackListOrm.id)
                )
                if consumed is None:
                    return False
            updated = await session.scalar(
                update(UserOrm)
                .where(UserOrm.id == user_id)
                .values(hashed_password=hashed_password)
                .returning(UserOrm.id)
            )
            return updated is not None

    async def change_email(
        self,
        user_id: UUID,
        old_email: EmailStr,
        new_email: EmailStr,
        hashed_password: str,
        token: str,
        expire_at: int,
    ) -> bool:
        try:
            async with self._get_session() as session, session.begin():
                user = await session.scalar(
                    select(UserOrm).where(UserOrm.id == user_id).with_for_update()
                )
                if (
                    user is None
                    or user.email != old_email
                    or user.hashed_password != hashed_password
                    or user.auth_method != AuthProvider.EMAIL
                    or user.disabled
                ):
                    return False
                if await session.scalar(
                    select(UserOrm.id).where(
                        func.lower(UserOrm.email) == new_email.lower()
                    )
                ):
                    raise AuthError("Address already in use", 409)
                consumed = await session.scalar(
                    insert(TokenBlackListOrm)
                    .values(token=token, expire_at=expire_at)
                    .on_conflict_do_nothing(constraint="uq_token_black_list_token")
                    .returning(TokenBlackListOrm.id)
                )
                if consumed is None:
                    return False
                user.email = new_email
                user.email_verified = True
                await session.flush()
                return True
        except IntegrityError as error:
            if not violates(error, "users_email_key"):
                raise
            raise AuthError("Address already in use", 409) from error

    async def create_organization(
        self,
        user_id: UUID,
        organization: OrganizationCreateIn,
        *,
        membership_limit: int | None = None,
    ) -> OrganizationOrm:
        async with self._get_session() as session:
            await reserve_user_membership_slot(session, user_id, membership_limit)
            org_logo = str(organization.logo) if organization.logo else None
            db_organization = OrganizationOrm(
                **OrganizationCreate(name=organization.name, logo=org_logo).model_dump()
            )
            session.add(db_organization)
            await session.flush()
            session.add(
                OrganizationMemberOrm(
                    **OrganizationOwnerCreate(
                        user_id=user_id,
                        organization_id=db_organization.id,
                        role=OrgRole.OWNER,
                    ).model_dump()
                )
            )
            await session.commit()
            await session.refresh(db_organization)
            return db_organization

    async def update_organization(
        self,
        organization_id: UUID,
        organization: OrganizationUpdate,
    ) -> Organization | None:
        organization.id = organization_id
        organization.logo = str(organization.logo) if organization.logo else None

        async with self._get_session() as session:
            db_organization = await self.update_model(
                session=session, orm_class=OrganizationOrm, data=organization
            )
            return db_organization.to_organization() if db_organization else None

    async def delete_organization(self, organization_id: UUID) -> bool:
        async with self._get_session() as session:
            result = await session.execute(
                select(OrganizationOrm)
                .where(OrganizationOrm.id == organization_id)
                .with_for_update()
            )
            organization = result.scalar_one_or_none()
            if organization is None:
                return False

            members = await session.scalar(
                select(func.count())
                .select_from(OrganizationMemberOrm)
                .where(OrganizationMemberOrm.organization_id == organization_id)
            )
            if members is not None and members > 1:
                raise OrganizationDeleteError(
                    "Organization has members and cant be deleted"
                )
            if await _organization_has_belts(session, organization_id):
                raise OrganizationDeleteError(
                    "Delete all belts before deleting the organization"
                )

            released = await gateway_unreached_agents(session, organization_id)
            await _delete_organization_with_skills(session, organization)
            await session.commit()
        await disconnect_organization(organization_id)
        for target in released:
            await agent_transports.release(target)
        return True

    async def get_organization_members_count(self, organization_id: UUID) -> int:
        async with self._get_session() as session:
            result = await session.execute(
                select(func.count())
                .select_from(OrganizationMemberOrm)
                .where(OrganizationMemberOrm.organization_id == organization_id)
            )
        return result.scalar() or 0

    @staticmethod
    async def _add_organization_member(
        session: AsyncSession,
        member: OrganizationMemberCreate,
        membership_limit: int | None,
    ) -> OrganizationMemberOrm:
        await reserve_organization_slot(
            session, member.organization_id, OrganizationResource.MEMBERS
        )
        await reserve_user_membership_slot(session, member.user_id, membership_limit)
        db_member = OrganizationMemberOrm(**member.model_dump())
        session.add(db_member)
        try:
            await session.flush()
        except IntegrityError as error:
            if violates(error, "organization_members_organization_id_fkey"):
                raise NotFoundError("Organization not found") from error
            if violates(error, "organization_members_user_id_fkey"):
                raise NotFoundError("User not found") from error
            raise DatabaseConstraintError() from error
        return db_member

    async def create_organization_member(
        self,
        member: OrganizationMemberCreate,
        *,
        membership_limit: int | None = None,
    ) -> OrganizationMember:
        async with self._get_session() as session:
            db_member = await self._add_organization_member(
                session, member, membership_limit
            )
            await session.commit()
            await session.refresh(db_member)
            return db_member.to_organization_member()

    async def accept_organization_invite(
        self, member: OrganizationMemberCreate, invite_email: str
    ) -> OrganizationMember:
        async with self._get_session() as session:
            db_member = await self._add_organization_member(session, member, None)
            await session.execute(
                delete(OrganizationInviteOrm).where(
                    OrganizationInviteOrm.organization_id == member.organization_id,
                    func.lower(OrganizationInviteOrm.email) == invite_email.lower(),
                )
            )
            await session.commit()
            await session.refresh(db_member)
            return db_member.to_organization_member()

    async def create_owner(
        self, user_id: UUID, organization_id: UUID
    ) -> OrganizationMember:
        async with self._get_session() as session:
            db_member = await self.create_model(
                session,
                OrganizationMemberOrm,
                OrganizationOwnerCreate(
                    user_id=user_id, organization_id=organization_id, role=OrgRole.OWNER
                ),
            )
            return db_member.to_organization_member()

    async def get_user_organizations(self, user_id: UUID) -> list[OrganizationSwitcher]:
        async with self._get_session() as session:
            db_organizations = await self.get_models_where(
                session,
                OrganizationOrm,
                OrganizationMemberOrm.user_id == user_id,
                order_by=[OrganizationOrm.name],
                join_condition=(
                    OrganizationMemberOrm,
                    OrganizationMemberOrm.organization_id == OrganizationOrm.id,
                ),
                select_fields=[OrganizationOrm, OrganizationMemberOrm.role],
                use_unique=True,
            )

            return [
                OrganizationSwitcher(
                    id=org.id,
                    name=org.name,
                    logo=org.logo,
                    role=member_role,
                    created_at=org.created_at,
                    updated_at=org.updated_at,
                )
                for org, member_role in db_organizations
            ]

    async def get_organization_details(
        self, organization_id: UUID, *, include_usage_limits: bool = False
    ) -> OrganizationDetails | None:
        async with self._get_session() as session:
            result = await session.execute(
                select(OrganizationOrm)
                .options(
                    joinedload(OrganizationOrm.members).joinedload(
                        OrganizationMemberOrm.user
                    ),
                    joinedload(OrganizationOrm.invites).joinedload(
                        OrganizationInviteOrm.organization
                    ),
                    joinedload(OrganizationOrm.invites).joinedload(
                        OrganizationInviteOrm.invited_by_user
                    ),
                    joinedload(OrganizationOrm.orbits),
                )
                .where(OrganizationOrm.id == organization_id)
            )
            db_organization = result.unique().scalar_one_or_none()

            if not db_organization:
                return None

            details = OrganizationDetails.model_validate(db_organization)
            details.total_orbits = len(db_organization.orbits)
            details.total_members = len(db_organization.members)
            details.total_satellites = sum(
                orbit.total_satellites for orbit in db_organization.orbits
            )
            details.total_artifacts = (
                await session.scalar(
                    organization_usage_query(
                        OrganizationResource.ARTIFACTS, organization_id
                    )
                )
                or 0
            )
            details.members_by_role = get_members_roles_count(db_organization.members)

            if not include_usage_limits:
                return details

            details.usage_limits = [
                OrganizationLimitUsage(
                    name=name,
                    label=f"{label} limit per organization",
                    used=used,
                    limit=limit,
                )
                for name, label, used, limit in (
                    (
                        "members",
                        "users",
                        details.total_members + len(details.invites),
                        details.members_limit,
                    ),
                    ("orbits", "orbits", details.total_orbits, details.orbits_limit),
                    (
                        "satellites",
                        "satellites",
                        details.total_satellites,
                        details.satellites_limit,
                    ),
                    (
                        "artifacts",
                        "artifacts",
                        details.total_artifacts,
                        details.artifacts_limit,
                    ),
                )
            ]
            details.usage_limits.extend(
                await registered_limit_usage(session, db_organization)
            )
            return details

    async def get_organization_users(
        self, organization_id: UUID
    ) -> list[OrganizationMember]:
        async with self._get_session() as session:
            db_members = await self.get_models_where(
                session,
                OrganizationMemberOrm,
                OrganizationMemberOrm.organization_id == organization_id,
            )
            return OrganizationMemberOrm.to_organization_members(db_members)

    async def update_organization_member(
        self, organization_id: UUID, member_id: UUID, member: UpdateOrganizationMember
    ) -> OrganizationMember | None:
        async with self._get_session() as session:
            await session.scalar(
                select(OrganizationOrm.id)
                .where(OrganizationOrm.id == organization_id)
                .with_for_update()
            )
            current = await session.scalar(
                select(OrganizationMemberOrm).where(
                    OrganizationMemberOrm.id == member_id,
                    OrganizationMemberOrm.organization_id == organization_id,
                )
            )
            if current is not None and current.role == OrgRole.OWNER:
                raise InsufficientPermissionsError(
                    "Organization Owner role can not be changed."
                )
            db_member = await self.update_model_where(
                session,
                OrganizationMemberOrm,
                member,
                OrganizationMemberOrm.organization_id == organization_id,
                OrganizationMemberOrm.id == member_id,
            )
            return db_member.to_organization_member() if db_member else None

    async def delete_organization_member(
        self, organization_id: UUID, member_id: UUID
    ) -> None:
        return await self.delete_organization_member_where(
            OrganizationMemberOrm.organization_id == organization_id,
            OrganizationMemberOrm.id == member_id,
        )

    async def delete_organization_member_where(self, *where_conditions: Any) -> None:  # noqa: ANN401
        retired: list[AgentTarget] = []
        async with self._get_session() as session:
            result = await session.execute(
                select(OrganizationMemberOrm).where(*where_conditions)
            )
            member = result.scalar_one_or_none()

            if member:
                await session.scalar(
                    select(OrganizationOrm.id)
                    .where(OrganizationOrm.id == member.organization_id)
                    .with_for_update()
                )
                await session.refresh(member)
                if member.role == OrgRole.OWNER:
                    raise InsufficientPermissionsError(
                        "Organization Owner can not be removed."
                    )
                await session.execute(
                    delete(OrbitMembersOrm).where(
                        OrbitMembersOrm.user_id == member.user_id,
                        OrbitMembersOrm.orbit_id.in_(
                            select(OrbitOrm.id).where(
                                OrbitOrm.organization_id == member.organization_id
                            )
                        ),
                    )
                )
                personal_agents = (
                    AgentOrm.organization_id == member.organization_id,
                    AgentOrm.user_id == member.user_id,
                )
                retired = await retire_agents(session, *personal_agents)
                await session.execute(
                    update(AgentOrm).where(*personal_agents).values(user_id=None)
                )
                await session.delete(member)
                await session.commit()
        for target in retired:
            await agent_transports.release(target)

    async def delete_organization_member_by_user_id(
        self, user_id: UUID, organization_id: UUID
    ) -> None:
        return await self.delete_organization_member_where(
            OrganizationMemberOrm.user_id == user_id,
            OrganizationMemberOrm.organization_id == organization_id,
        )

    async def get_organization_members(
        self, organization_id: UUID
    ) -> list[OrganizationMember]:
        async with self._get_session() as session, session.begin():
            db_members = await self.get_models_where(
                session,
                OrganizationMemberOrm,
                (OrganizationMemberOrm.organization_id == organization_id),
                options=[joinedload(OrganizationMemberOrm.user)],
                order_by=[
                    case(
                        (OrganizationMemberOrm.role == OrgRole.OWNER, 0),
                        (OrganizationMemberOrm.role == OrgRole.ADMIN, 1),
                        (OrganizationMemberOrm.role == OrgRole.MEMBER, 2),
                        else_=3,
                    ),
                    OrganizationMemberOrm.created_at,
                ],
            )

            return OrganizationMemberOrm.to_organization_members(db_members)

    async def get_organization_member(
        self, organization_id: UUID, user_id: UUID
    ) -> OrganizationMemberOrm | None:
        async with self._get_session() as session:
            return await self.get_model_where(
                session,
                OrganizationMemberOrm,
                OrganizationMemberOrm.user_id == user_id,
                OrganizationMemberOrm.organization_id == organization_id,
            )

    async def get_organization_member_by_id(
        self, organization_id: UUID, member_id: UUID
    ) -> OrganizationMember | None:
        async with self._get_session() as session:
            db_member = await self.get_model_where(
                session,
                OrganizationMemberOrm,
                OrganizationMemberOrm.organization_id == organization_id,
                OrganizationMemberOrm.id == member_id,
            )
            return db_member.to_organization_member() if db_member else None

    async def get_organization_member_by_email(
        self, organization_id: UUID, email: EmailStr
    ) -> OrganizationMember | None:
        async with self._get_session() as session:
            result = await session.execute(
                select(OrganizationMemberOrm)
                .join(OrganizationMemberOrm.user)
                .where(
                    OrganizationMemberOrm.organization_id == organization_id,
                    UserOrm.email == email,
                )
                .options(selectinload(OrganizationMemberOrm.user))
            )
            db_member = result.scalar_one_or_none()
            return db_member.to_organization_member() if db_member else None

    async def get_organization_member_role(
        self, organization_id: UUID, user_id: UUID
    ) -> str | None:
        member = await self.get_organization_member(organization_id, user_id)
        return str(member.role) if member else None

    async def get_organization_members_by_user_ids(
        self, organization_id: UUID, user_ids: list[UUID]
    ) -> list[OrganizationMember]:
        async with self._get_session() as session:
            db_members = await self.get_models_where(
                session,
                OrganizationMemberOrm,
                OrganizationMemberOrm.organization_id == organization_id,
                OrganizationMemberOrm.user_id.in_(user_ids),
            )
            return [member.to_organization_member() for member in db_members]

    async def get_user_organizations_limit(self, user_id: UUID) -> int | None:
        async with self._get_session() as session:
            limit: int | None = await session.scalar(
                select(UserOrm.organizations_limit).where(UserOrm.id == user_id)
            )
            return limit

    async def get_user_organizations_membership_count(self, user_id: UUID) -> int:
        async with self._get_session() as session:
            return await self.get_model_count(
                session, OrganizationMemberOrm, OrganizationMemberOrm.user_id == user_id
            )

    async def create_user_api_key(self, user: UpdateUserAPIKey) -> bool:
        async with self._get_session() as session:
            db_user = await self.update_model(session, UserOrm, user)
            return bool(db_user and db_user.hashed_api_key)

    async def get_user_by_api_key_hash(self, key_hash: str) -> UserOut | None:
        async with self._get_session() as session:
            db_user = await self.get_model_where(
                session, UserOrm, UserOrm.hashed_api_key == key_hash
            )
            return db_user.to_public_user() if db_user else None

    async def delete_api_key_by_user_id(self, user_id: UUID) -> None:
        async with self._get_session() as session:
            await self.update_model(
                session, UserOrm, UpdateUserAPIKey(id=user_id, hashed_api_key=None)
            )
