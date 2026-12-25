import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from luml.infra.exceptions import (
    OrganizationInviteAlreadyExistsError,
    OrganizationLimitReachedError,
)
from luml.models import OrganizationInviteOrm, OrganizationOrm
from luml.repositories.invites import InviteRepository
from luml.repositories.users import UserRepository
from luml.schemas.organization import (
    CreateOrganizationInvite,
    OrganizationCreateIn,
    OrganizationMemberCreate,
    OrgRole,
)
from luml.schemas.user import CreateUser, User
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.support.builders import lift_organization_limits, set_invite_sent_at
from tests.support.seeds import OrganizationFixtureData


def get_invite_obj(
    organization: OrganizationOrm, user: User
) -> CreateOrganizationInvite:
    return CreateOrganizationInvite(
        email=f"test_{uuid.uuid4()}@example.com",
        role=OrgRole.MEMBER,
        organization_id=organization.id,
        invited_by=user.id,
    )


@pytest.fixture
def repository(engine: AsyncEngine) -> InviteRepository:
    return InviteRepository(engine)


class TestInviteRepository:
    async def test_create_organization_invite_returns_created_invite(
        self,
        repository: InviteRepository,
        seeded_organization: OrganizationFixtureData,
    ) -> None:
        invite_create = get_invite_obj(
            seeded_organization.organization, seeded_organization.user
        )

        created_invite = await repository.create_organization_invite(invite_create)

        assert created_invite.email == invite_create.email
        assert created_invite.organization_id == invite_create.organization_id

    async def test_delete_organization_invite_removes_invite(
        self,
        repository: InviteRepository,
        seeded_organization: OrganizationFixtureData,
    ) -> None:
        invite_create = get_invite_obj(
            seeded_organization.organization, seeded_organization.user
        )

        created_invite = await repository.create_organization_invite(invite_create)
        assert created_invite

        await repository.delete_organization_invite(
            seeded_organization.organization.id, created_invite.id
        )

        result = await repository.get_invite(created_invite.id)
        assert result is None

    async def test_delete_organization_invite_keeps_invite_when_organization_differs(
        self,
        repository: InviteRepository,
        engine: AsyncEngine,
        seeded_organization: OrganizationFixtureData,
    ) -> None:
        other_organization = await UserRepository(engine).create_organization(
            seeded_organization.user.id, OrganizationCreateIn(name="other org")
        )

        created_invite = await repository.create_organization_invite(
            get_invite_obj(seeded_organization.organization, seeded_organization.user)
        )

        await repository.delete_organization_invite(
            other_organization.id, created_invite.id
        )

        assert await repository.get_invite(created_invite.id) is not None

    async def test_get_invite_returns_invite_with_inviting_user(
        self,
        repository: InviteRepository,
        seeded_organization: OrganizationFixtureData,
    ) -> None:
        created_invite = await repository.create_organization_invite(
            get_invite_obj(seeded_organization.organization, seeded_organization.user)
        )
        assert created_invite
        fetched_invite = await repository.get_invite(created_invite.id)

        assert fetched_invite
        assert fetched_invite.id == created_invite.id
        assert fetched_invite.email == created_invite.email
        assert fetched_invite.invited_by_user
        assert fetched_invite.invited_by_user.id == seeded_organization.user.id
        assert fetched_invite.organization_id == created_invite.organization_id

    async def test_get_invites_by_organization_id_returns_all_invites(
        self,
        repository: InviteRepository,
        seeded_organization: OrganizationFixtureData,
    ) -> None:
        for _ in range(4):
            await repository.create_organization_invite(
                get_invite_obj(
                    seeded_organization.organization, seeded_organization.user
                )
            )

        invites = await repository.get_invites_by_organization_id(
            seeded_organization.organization.id
        )

        assert invites
        assert isinstance(invites, list)
        assert len(invites) == 4
        assert invites[0].organization_id == seeded_organization.organization.id

    async def test_delete_all_organization_invites_removes_all_invites(
        self,
        repository: InviteRepository,
        seeded_organization: OrganizationFixtureData,
    ) -> None:
        for _ in range(4):
            await repository.create_organization_invite(
                get_invite_obj(
                    seeded_organization.organization, seeded_organization.user
                )
            )

        await repository.delete_all_organization_invites(
            seeded_organization.organization.id
        )

        invites = await repository.get_invites_by_organization_id(
            seeded_organization.organization.id
        )

        assert len(invites) == 0

    async def test_email_matching_and_deletion_ignore_case_and_keep_scope(
        self,
        repository: InviteRepository,
        seeded_organization: OrganizationFixtureData,
        new_user: CreateUser,
    ) -> None:
        data = seeded_organization
        users = UserRepository(data.engine)
        other_org = await users.create_organization(
            data.user.id, OrganizationCreateIn(name="other organization")
        )
        await lift_organization_limits(data.engine, other_org.id)
        invite_ids = []
        for organization_id, email in [
            (data.organization.id, "John_x@example.com"),
            (data.organization.id, "JOHN_X@example.com"),
            (data.organization.id, "johnax@example.com"),
            (other_org.id, "John_x@example.com"),
        ]:
            created = await repository.create_organization_invite(
                CreateOrganizationInvite(
                    organization_id=organization_id,
                    email=email,
                    role=OrgRole.MEMBER,
                    invited_by=data.user.id,
                )
            )
            invite_ids.append(created.id)

        listed = await repository.get_invites_by_user_email("john_x@example.com")
        assert {invite.id for invite in listed} == {
            invite_ids[0],
            invite_ids[1],
            invite_ids[3],
        }
        existing = await repository.get_organization_invite_by_email(
            data.organization.id, "john_x@example.com"
        )
        assert existing is not None
        assert existing.id in invite_ids[:2]

        invitee = await users.create_user(
            new_user.model_copy(update={"email": "john_x@example.com"})
        )
        member = await users.accept_organization_invite(
            OrganizationMemberCreate(
                user_id=invitee.id,
                organization_id=data.organization.id,
                role=OrgRole.MEMBER,
            ),
            invite_ids[0],
            "john_x@example.com",
        )
        assert member.user.id == invitee.id

        assert await repository.get_invite(invite_ids[0]) is None
        assert await repository.get_invite(invite_ids[1]) is None
        assert await repository.get_invite(invite_ids[2]) is not None
        assert await repository.get_invite(invite_ids[3]) is not None

    @pytest.mark.parametrize(
        ("age", "pending"),
        [
            (OrganizationInviteOrm.lifetime - timedelta(microseconds=1), True),
            (OrganizationInviteOrm.lifetime, False),
            (OrganizationInviteOrm.lifetime + timedelta(days=1), False),
        ],
        ids=["last-moment", "expiry-moment", "older"],
    )
    async def test_invite_stops_being_pending_once_its_lifetime_has_passed(
        self,
        repository: InviteRepository,
        seeded_organization: OrganizationFixtureData,
        monkeypatch: pytest.MonkeyPatch,
        age: timedelta,
        pending: bool,
    ) -> None:
        data = seeded_organization
        sent_at = datetime(2026, 1, 1, 12, tzinfo=UTC)
        invite = await repository.create_organization_invite(
            get_invite_obj(data.organization, data.user)
        )
        await set_invite_sent_at(data.engine, invite.id, sent_at)
        clock = Mock()
        clock.now.return_value = sent_at + age
        monkeypatch.setattr("luml.repositories.invites.datetime", clock)

        by_organization = await repository.get_invites_by_organization_id(
            data.organization.id
        )
        by_email = await repository.get_invites_by_user_email(invite.email)
        existing = await repository.get_organization_invite_by_email(
            data.organization.id, invite.email
        )
        stored = await repository.get_invite(invite.id)

        listed = [invite.id] if pending else []
        assert [item.id for item in by_organization] == listed
        assert [item.id for item in by_email] == listed
        assert (existing is not None) is pending
        assert stored is not None
        assert stored.expires_at == sent_at + OrganizationInviteOrm.lifetime

    async def test_delete_expired_invites_removes_them_in_every_organization(
        self,
        repository: InviteRepository,
        engine: AsyncEngine,
        seeded_organization: OrganizationFixtureData,
    ) -> None:
        data = seeded_organization
        other_organization = await UserRepository(engine).create_organization(
            data.user.id, OrganizationCreateIn(name="other org")
        )
        await lift_organization_limits(engine, other_organization.id)
        now = datetime.now(UTC)
        expired = []
        pending = []
        for organization in (data.organization, other_organization):
            for age, group in [
                (OrganizationInviteOrm.lifetime - timedelta(minutes=1), pending),
                (timedelta(0), pending),
                (OrganizationInviteOrm.lifetime + timedelta(minutes=1), expired),
            ]:
                invite = await repository.create_organization_invite(
                    get_invite_obj(organization, data.user)
                )
                await set_invite_sent_at(engine, invite.id, now - age)
                group.append(invite.id)

        await repository.delete_expired_invites()

        for invite_id in expired:
            assert await repository.get_invite(invite_id) is None
        for invite_id in pending:
            assert await repository.get_invite(invite_id) is not None

    async def test_delete_expired_invites_does_not_wait_for_a_locked_invite(
        self,
        repository: InviteRepository,
        engine: AsyncEngine,
        seeded_organization: OrganizationFixtureData,
    ) -> None:
        data = seeded_organization
        long_ago = datetime.now(UTC) - OrganizationInviteOrm.lifetime
        locked, free = [
            await repository.create_organization_invite(
                get_invite_obj(data.organization, data.user)
            )
            for _ in range(2)
        ]
        for invite in (locked, free):
            await set_invite_sent_at(engine, invite.id, long_ago)

        async with AsyncSession(engine) as session, session.begin():
            await session.execute(
                select(OrganizationInviteOrm.id)
                .where(OrganizationInviteOrm.id == locked.id)
                .with_for_update()
            )
            async with asyncio.timeout(5):
                await repository.delete_expired_invites()

        assert await repository.get_invite(locked.id) is not None
        assert await repository.get_invite(free.id) is None

    async def test_expired_invite_does_not_block_a_new_invite_to_the_same_email(
        self,
        repository: InviteRepository,
        engine: AsyncEngine,
        seeded_organization: OrganizationFixtureData,
    ) -> None:
        data = seeded_organization
        other_organization = await UserRepository(engine).create_organization(
            data.user.id, OrganizationCreateIn(name="other org")
        )
        await lift_organization_limits(engine, other_organization.id)
        invite_create = get_invite_obj(data.organization, data.user)
        long_ago = datetime.now(UTC) - OrganizationInviteOrm.lifetime
        first = await repository.create_organization_invite(invite_create)
        elsewhere = await repository.create_organization_invite(
            get_invite_obj(other_organization, data.user)
        )
        with pytest.raises(OrganizationInviteAlreadyExistsError):
            await repository.create_organization_invite(invite_create)
        await set_invite_sent_at(engine, first.id, long_ago)
        await set_invite_sent_at(engine, elsewhere.id, long_ago)

        second = await repository.create_organization_invite(invite_create)

        assert second.id != first.id
        assert await repository.get_invite(first.id) is None
        assert await repository.get_invite(elsewhere.id) is not None
        listed = await repository.get_invites_by_organization_id(data.organization.id)
        assert [invite.id for invite in listed] == [second.id]

    async def test_expired_invite_frees_its_member_slot(
        self,
        repository: InviteRepository,
        engine: AsyncEngine,
        seeded_organization: OrganizationFixtureData,
    ) -> None:
        data = seeded_organization
        async with AsyncSession(engine) as session, session.begin():
            await session.execute(
                update(OrganizationOrm)
                .where(OrganizationOrm.id == data.organization.id)
                .values(members_limit=2)
            )
        first = await repository.create_organization_invite(
            get_invite_obj(data.organization, data.user)
        )
        with pytest.raises(OrganizationLimitReachedError):
            await repository.create_organization_invite(
                get_invite_obj(data.organization, data.user)
            )
        await set_invite_sent_at(
            engine, first.id, datetime.now(UTC) - OrganizationInviteOrm.lifetime
        )

        second = await repository.create_organization_invite(
            get_invite_obj(data.organization, data.user)
        )

        assert await repository.get_invite(second.id) is not None
        assert await repository.get_invite(first.id) is None
