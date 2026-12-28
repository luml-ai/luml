from datetime import UTC, datetime
from uuid import UUID

from pydantic import EmailStr
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload

from luml.infra.exceptions import (
    DatabaseConstraintError,
    OrganizationInviteAlreadyExistsError,
)
from luml.models import OrganizationInviteOrm
from luml.repositories.base import CrudMixin, RepositoryBase, violates
from luml.repositories.limits import OrganizationResource, reserve_organization_slot
from luml.schemas.organization import (
    CreateOrganizationInvite,
    OrganizationInvite,
    OrganizationInviteSimple,
    UserInvite,
)


class InviteRepository(RepositoryBase, CrudMixin):
    async def create_organization_invite(
        self, invite: CreateOrganizationInvite
    ) -> OrganizationInviteSimple:
        async with self._get_session() as session:
            await reserve_organization_slot(
                session,
                invite.organization_id,
                OrganizationResource.MEMBERS,
                include_pending_invites=True,
            )
            await session.execute(
                delete(OrganizationInviteOrm).where(
                    OrganizationInviteOrm.organization_id == invite.organization_id,
                    OrganizationInviteOrm.expired(datetime.now(UTC)),
                )
            )
            try:
                db_invite = await self.create_model(
                    session, OrganizationInviteOrm, invite
                )
            except IntegrityError as error:
                if violates(error, "uq_organization_invites_organization_id_email"):
                    raise OrganizationInviteAlreadyExistsError() from error
                raise DatabaseConstraintError("Cannot create invite.") from error
            return db_invite.to_organization_invite_simple()

    async def delete_organization_invite(
        self, organization_id: UUID, invite_id: UUID
    ) -> None:
        async with self._get_session() as session, session.begin():
            return await self.delete_models_where(
                session,
                OrganizationInviteOrm,
                OrganizationInviteOrm.id == invite_id,
                OrganizationInviteOrm.organization_id == organization_id,
            )

    async def delete_expired_invites(self) -> None:
        expired = (
            select(OrganizationInviteOrm.id)
            .where(OrganizationInviteOrm.expired(datetime.now(UTC)))
            .with_for_update(skip_locked=True)
        )
        async with self._get_session() as session, session.begin():
            await session.execute(
                delete(OrganizationInviteOrm).where(
                    OrganizationInviteOrm.id.in_(expired)
                )
            )

    async def get_organization_invite_by_email(
        self, organization_id: UUID, email: EmailStr
    ) -> OrganizationInvite | None:
        async with self._get_session() as session:
            invite = await session.scalar(
                select(OrganizationInviteOrm)
                .where(
                    OrganizationInviteOrm.organization_id == organization_id,
                    func.lower(OrganizationInviteOrm.email) == email.lower(),
                    ~OrganizationInviteOrm.expired(datetime.now(UTC)),
                )
                .options(
                    joinedload(OrganizationInviteOrm.invited_by_user),
                    joinedload(OrganizationInviteOrm.organization),
                )
                .limit(1)
            )
            return invite.to_organization_invite() if invite else None

    async def get_invites_by_organization_id(
        self, organization_id: UUID
    ) -> list[OrganizationInvite]:
        async with self._get_session() as session:
            invites = await self.get_models_where(
                session,
                OrganizationInviteOrm,
                OrganizationInviteOrm.organization_id == organization_id,
                ~OrganizationInviteOrm.expired(datetime.now(UTC)),
                options=[
                    joinedload(OrganizationInviteOrm.invited_by_user),
                    joinedload(OrganizationInviteOrm.organization),
                ],
            )
            return OrganizationInviteOrm.to_invites_list(invites)

    async def get_invites_by_user_email(self, email: EmailStr) -> list[UserInvite]:
        async with self._get_session() as session:
            invites = await self.get_models_where(
                session,
                OrganizationInviteOrm,
                func.lower(OrganizationInviteOrm.email) == email.lower(),
                ~OrganizationInviteOrm.expired(datetime.now(UTC)),
                options=[
                    joinedload(OrganizationInviteOrm.invited_by_user),
                    joinedload(OrganizationInviteOrm.organization),
                ],
            )
        return OrganizationInviteOrm.to_user_invites_list(invites)

    async def get_invite(self, invite_id: UUID) -> OrganizationInvite | None:
        async with self._get_session() as session:
            db_invite = await self.get_model(
                session,
                OrganizationInviteOrm,
                invite_id,
                options=[
                    joinedload(OrganizationInviteOrm.invited_by_user),
                    joinedload(OrganizationInviteOrm.organization),
                ],
            )
            return db_invite.to_organization_invite() if db_invite else None

    async def delete_all_organization_invites(self, organization_id: UUID) -> None:
        async with self._get_session() as session, session.begin():
            return await self.delete_models_where(
                session,
                OrganizationInviteOrm,
                OrganizationInviteOrm.organization_id == organization_id,
            )
