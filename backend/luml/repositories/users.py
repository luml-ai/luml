from typing import Any
from uuid import UUID, uuid4

from pydantic import EmailStr
from sqlalchemy import case, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from luml.infra.exceptions import (
    AccountDeleteError,
    AuthError,
    DatabaseConstraintError,
    NotFoundError,
    OrganizationDeleteError,
)
from luml.models import (
    OrbitMembersOrm,
    OrbitOrm,
    OrganizationInviteOrm,
    OrganizationMemberOrm,
    OrganizationOrm,
    TokenBlackListOrm,
    UserOrm,
)
from luml.repositories.base import (
    CrudMixin,
    RepositoryBase,
    violates,
)
from luml.repositories.limits import (
    OrganizationResource,
    reserve_organization_slot,
    reserve_user_membership_slot,
)
from luml.schemas.organization import (
    Organization,
    OrganizationCreate,
    OrganizationCreateIn,
    OrganizationDetails,
    OrganizationMember,
    OrganizationMemberCreate,
    OrganizationOwnerCreate,
    OrganizationSwitcher,
    OrganizationUpdate,
    OrgRole,
    UpdateOrganizationMember,
)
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


class UserRepository(RepositoryBase, CrudMixin):
    async def create_user(
        self,
        create_user: CreateUser,
    ) -> User:
        async with self._get_session() as session:
            db_user = UserOrm.from_user(create_user)
            session.add(db_user)

            await session.flush()
            await session.refresh(db_user)
            user_response = db_user.to_user()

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

    async def get_current_user(self, email: EmailStr) -> CurrentUserOut | None:
        async with self._get_session() as session:
            db_user = await self.get_model_where(
                session, UserOrm, UserOrm.email == email
            )
            return db_user.to_current_user() if db_user else None

    async def get_public_user_by_id(self, user_id: UUID) -> UserOut | None:
        async with self._get_session() as session:
            db_user = await self.get_model(session, UserOrm, user_id)
            return db_user.to_public_user() if db_user else None

    async def delete_user(
        self, email: EmailStr, *, expected_identity: tuple[UUID, UUID]
    ) -> None:
        expected_user_id, email_version = expected_identity
        async with self._get_session() as session, session.begin():
            user_id = await session.scalar(
                select(UserOrm.id).where(
                    UserOrm.email == email,
                    UserOrm.id == expected_user_id,
                    UserOrm.email_version == email_version,
                )
            )
            if user_id is None:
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
            if (
                await session.scalar(
                    select(UserOrm.id)
                    .where(
                        UserOrm.id == user_id,
                        UserOrm.email == email,
                        UserOrm.email_version == email_version,
                    )
                    .with_for_update()
                )
                is None
            ):
                return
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
                    await session.delete(organization)

            await session.flush()
            await session.execute(delete(UserOrm).where(UserOrm.id == user_id))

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
            await session.execute(delete(UserOrm).where(UserOrm.id == user_id))

    async def update_user(
        self,
        update_user: UpdateUser,
        *,
        expected_identity: tuple[UUID, UUID] | None = None,
    ) -> bool:
        async with self._get_session() as session:
            changed = False
            query = select(UserOrm).filter(UserOrm.email == update_user.email)
            if expected_identity is not None:
                user_id, email_version = expected_identity
                query = query.where(
                    UserOrm.id == user_id, UserOrm.email_version == email_version
                )
            result = await session.execute(query.with_for_update())

            if not (db_user := result.scalars().first()):
                return False

            fields_to_update = update_user.model_dump(exclude_unset=True)

            for field, value in fields_to_update.items():
                setattr(db_user, field, value)
                changed = True

            if changed:
                await session.commit()
        return changed

    async def update_password(
        self,
        email: EmailStr,
        hashed_password: str,
        *,
        reset_token: tuple[str, int] | None = None,
        expected_identity: tuple[UUID, UUID] | None = None,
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
            query = update(UserOrm).where(UserOrm.email == email)
            if expected_identity is not None:
                user_id, email_version = expected_identity
                query = query.where(
                    UserOrm.id == user_id, UserOrm.email_version == email_version
                )
            user_id = await session.scalar(
                query.values(hashed_password=hashed_password).returning(UserOrm.id)
            )
            return user_id is not None

    async def start_email_change(
        self, user_id: UUID, email_version: UUID
    ) -> UUID | None:
        request_id = uuid4()
        async with self._get_session() as session, session.begin():
            updated = await session.scalar(
                update(UserOrm)
                .where(UserOrm.id == user_id, UserOrm.email_version == email_version)
                .values(pending_email_change_id=request_id)
                .returning(UserOrm.id)
            )
            return request_id if updated is not None else None

    async def change_email(
        self,
        user_id: UUID,
        old_email: EmailStr,
        new_email: EmailStr,
        hashed_password: str,
        token: str,
        expire_at: int,
        email_version: UUID,
        request_id: UUID,
    ) -> bool:
        try:
            async with self._get_session() as session, session.begin():
                user = await session.scalar(
                    select(UserOrm).where(UserOrm.id == user_id).with_for_update()
                )
                if (
                    user is None
                    or user.email != old_email
                    or user.email_version != email_version
                    or user.pending_email_change_id != request_id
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
                user.email_version = uuid4()
                user.pending_email_change_id = None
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

            await session.delete(organization)
            await session.commit()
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
        self, organization_id: UUID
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
            details.total_artifacts = sum(
                orbit.total_artifacts for orbit in db_organization.orbits
            )
            details.members_by_role = get_members_roles_count(db_organization.members)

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
            db_member = await self.update_model_where(
                session,
                OrganizationMemberOrm,
                member,
                OrganizationMemberOrm.organization_id == organization_id,
                OrganizationMemberOrm.id == member_id,
            )
            return db_member.to_organization_member() if db_member else None

    async def transfer_organization_ownership(
        self, organization_id: UUID, owner_user_id: UUID, member_id: UUID
    ) -> OrganizationMember | None:
        async with self._get_session() as session, session.begin():
            await session.scalar(
                select(OrganizationOrm.id)
                .where(OrganizationOrm.id == organization_id)
                .with_for_update()
            )
            members = list(
                await session.scalars(
                    select(OrganizationMemberOrm)
                    .where(
                        OrganizationMemberOrm.organization_id == organization_id,
                        or_(
                            OrganizationMemberOrm.user_id == owner_user_id,
                            OrganizationMemberOrm.id == member_id,
                        ),
                    )
                    .order_by(OrganizationMemberOrm.id)
                    .with_for_update()
                )
            )
            owner = next(
                (member for member in members if member.user_id == owner_user_id),
                None,
            )
            successor = next(
                (member for member in members if member.id == member_id), None
            )
            if (
                owner is None
                or successor is None
                or owner is successor
                or owner.role != OrgRole.OWNER
                or successor.role == OrgRole.OWNER
            ):
                return None

            owner.role = OrgRole.ADMIN
            successor.role = OrgRole.OWNER
            await session.flush()
            await session.refresh(successor)
            return successor.to_organization_member()

    async def delete_organization_member(
        self, organization_id: UUID, member_id: UUID
    ) -> None:
        return await self.delete_organization_member_where(
            OrganizationMemberOrm.organization_id == organization_id,
            OrganizationMemberOrm.id == member_id,
        )

    async def delete_organization_member_where(self, *where_conditions: Any) -> None:  # noqa: ANN401
        async with self._get_session() as session:
            result = await session.execute(
                select(OrganizationMemberOrm).where(*where_conditions)
            )
            member = result.scalar_one_or_none()

            if member:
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
                await session.delete(member)
                await session.commit()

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
