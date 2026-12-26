import uuid
from datetime import UTC, datetime

import pytest
from luml.infra.exceptions import (
    DatabaseConstraintError,
    OrganizationInviteNotFoundError,
    OrganizationLimitReachedError,
)
from luml.models import OrganizationInviteOrm, OrganizationOrm
from luml.repositories.bucket_secrets import BucketSecretRepository
from luml.repositories.invites import InviteRepository
from luml.repositories.orbits import OrbitRepository
from luml.repositories.ownership_transfers import OwnershipTransferRepository
from luml.repositories.users import UserRepository
from luml.schemas.bucket_secrets import S3BucketSecretCreate
from luml.schemas.orbit import OrbitMemberCreate, OrbitRole
from luml.schemas.organization import (
    CreateOrganizationInvite,
    OrganizationCreateIn,
    OrganizationMemberCreate,
    OrgRole,
    UpdateOrganizationMember,
)
from luml.schemas.user import CreateUser
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.support.builders import (
    create_sibling_orbit,
    create_sibling_organization,
    set_invite_sent_at,
)
from tests.support.seeds import (
    OrbitFixtureData,
    OrganizationFixtureData,
    OrganizationWithMembersFixtureData,
)


@pytest.fixture
def repository(engine: AsyncEngine) -> UserRepository:
    return UserRepository(engine)


@pytest.fixture
async def seeded_admin_orbit(
    seeded_orbit: OrbitFixtureData, new_user: CreateUser
) -> OrbitFixtureData:
    data = seeded_orbit
    users = UserRepository(data.engine)
    successor = await users.create_user(
        new_user.model_copy(update={"email": f"successor_{uuid.uuid4()}@example.com"})
    )
    member = await users.create_organization_member(
        OrganizationMemberCreate(
            user_id=successor.id,
            organization_id=data.organization.id,
            role=OrgRole.MEMBER,
        )
    )
    transfers = OwnershipTransferRepository(data.engine)
    request = await transfers.create(data.organization.id, data.user.id, member.id)
    await transfers.resolve(data.organization.id, request.id, successor.id, "accepted")
    return data


class TestOrganizationMemberRepository:
    async def test_delete_member_preserves_orbit_roles_in_other_organizations(
        self,
        repository: UserRepository,
        seeded_admin_orbit: OrbitFixtureData,
    ) -> None:
        data = seeded_admin_orbit
        orbit_repository = OrbitRepository(data.engine)
        other_org = await create_sibling_organization(data.engine, data.user.id)
        secret = await BucketSecretRepository(data.engine).create_bucket_secret(
            S3BucketSecretCreate(
                organization_id=other_org.id,
                endpoint="s3",
                bucket_name="other-bucket",
                region="us-east-1",
            )
        )
        other_orbit = await create_sibling_orbit(data.engine, other_org.id, secret.id)
        for orbit in [data.orbit, other_orbit]:
            await orbit_repository.create_orbit_member(
                OrbitMemberCreate(
                    user_id=data.user.id, orbit_id=orbit.id, role=OrbitRole.ADMIN
                )
            )
        member = await repository.get_organization_member(
            data.organization.id, data.user.id
        )
        assert member is not None

        await repository.delete_organization_member(other_org.id, member.id)
        await repository.delete_organization_member(data.organization.id, uuid.uuid4())
        assert (
            await orbit_repository.get_orbit_member_role(data.orbit.id, data.user.id)
            == OrbitRole.ADMIN
        )

        await repository.delete_organization_member(data.organization.id, member.id)

        assert (
            await orbit_repository.get_orbit_member_role(data.orbit.id, data.user.id)
            is None
        )
        assert (
            await orbit_repository.get_orbit_member_role(other_orbit.id, data.user.id)
            == OrbitRole.ADMIN
        )
        assert (
            await repository.get_organization_member(other_org.id, data.user.id)
            is not None
        )

    @pytest.mark.parametrize("leave", [False, True], ids=["remove", "leave"])
    async def test_organization_exit_rolls_back_all_memberships_on_failure(
        self,
        repository: UserRepository,
        seeded_admin_orbit: OrbitFixtureData,
        monkeypatch: pytest.MonkeyPatch,
        leave: bool,
    ) -> None:
        data = seeded_admin_orbit
        orbit_repository = OrbitRepository(data.engine)
        await orbit_repository.create_orbit_member(
            OrbitMemberCreate(
                user_id=data.user.id, orbit_id=data.orbit.id, role=OrbitRole.ADMIN
            )
        )
        member = await repository.get_organization_member(
            data.organization.id, data.user.id
        )
        assert member is not None

        async def fail_commit(session: AsyncSession) -> None:
            await session.flush()
            raise RuntimeError("commit failed")

        with monkeypatch.context() as patch:
            patch.setattr(AsyncSession, "commit", fail_commit)
            if leave:
                with pytest.raises(RuntimeError, match="commit failed"):
                    await repository.delete_organization_member_by_user_id(
                        data.user.id, data.organization.id
                    )
            else:
                with pytest.raises(RuntimeError, match="commit failed"):
                    await repository.delete_organization_member(
                        data.organization.id, member.id
                    )

        assert (
            await repository.get_organization_member(data.organization.id, data.user.id)
            is not None
        )
        assert (
            await orbit_repository.get_orbit_member_role(data.orbit.id, data.user.id)
            == OrbitRole.ADMIN
        )

    async def test_create_organization_member_returns_member_with_user(
        self,
        repository: UserRepository,
        seeded_organization: OrganizationFixtureData,
        new_user: CreateUser,
    ) -> None:
        new_user.email = f"test_{uuid.uuid4()}@example.com"
        created_user = await repository.create_user(new_user)
        created_member = await repository.create_organization_member(
            OrganizationMemberCreate(
                user_id=created_user.id,
                organization_id=seeded_organization.organization.id,
                role=OrgRole.MEMBER,
            )
        )

        assert created_member.id
        assert created_member.organization_id == seeded_organization.organization.id
        assert created_member.user.id == created_user.id
        assert created_member.role == OrgRole.MEMBER

    @pytest.mark.parametrize(
        ("failure", "error"),
        [
            ("already_member", DatabaseConstraintError),
            ("members_limit", OrganizationLimitReachedError),
        ],
    )
    async def test_accept_organization_invite_keeps_invites_when_member_is_not_added(
        self,
        repository: UserRepository,
        seeded_organization: OrganizationFixtureData,
        new_user: CreateUser,
        failure: str,
        error: type[Exception],
    ) -> None:
        data = seeded_organization
        invites = InviteRepository(data.engine)
        invitee = await repository.create_user(
            new_user.model_copy(
                update={"email": f"invitee_{uuid.uuid4().hex}@example.com"}
            )
        )
        invite = await invites.create_organization_invite(
            CreateOrganizationInvite(
                email=invitee.email,
                role=OrgRole.MEMBER,
                organization_id=data.organization.id,
                invited_by=data.user.id,
            )
        )
        member = OrganizationMemberCreate(
            user_id=invitee.id,
            organization_id=data.organization.id,
            role=OrgRole.MEMBER,
        )
        if failure == "already_member":
            await repository.create_organization_member(member)
        else:
            async with AsyncSession(data.engine) as session:
                await session.execute(
                    update(OrganizationOrm)
                    .where(OrganizationOrm.id == data.organization.id)
                    .values(
                        members_limit=await repository.get_organization_members_count(
                            data.organization.id
                        )
                    )
                )
                await session.commit()
        members_before = await repository.get_organization_members_count(
            data.organization.id
        )

        with pytest.raises(error):
            await repository.accept_organization_invite(
                member, invite.id, invitee.email
            )

        assert await invites.get_invite(invite.id) is not None
        assert (
            await repository.get_organization_members_count(data.organization.id)
            == members_before
        )

    @pytest.mark.parametrize("invite_state", ["expired", "missing"])
    async def test_accept_organization_invite_adds_no_member_without_a_pending_invite(
        self,
        repository: UserRepository,
        seeded_organization: OrganizationFixtureData,
        new_user: CreateUser,
        invite_state: str,
    ) -> None:
        data = seeded_organization
        invites = InviteRepository(data.engine)
        invitee = await repository.create_user(
            new_user.model_copy(
                update={"email": f"invitee_{uuid.uuid4().hex}@example.com"}
            )
        )
        invite = await invites.create_organization_invite(
            CreateOrganizationInvite(
                email=invitee.email,
                role=OrgRole.MEMBER,
                organization_id=data.organization.id,
                invited_by=data.user.id,
            )
        )
        if invite_state == "expired":
            await set_invite_sent_at(
                data.engine,
                invite.id,
                datetime.now(UTC) - OrganizationInviteOrm.lifetime,
            )
        else:
            await invites.delete_organization_invite(data.organization.id, invite.id)

        with pytest.raises(OrganizationInviteNotFoundError):
            await repository.accept_organization_invite(
                OrganizationMemberCreate(
                    user_id=invitee.id,
                    organization_id=data.organization.id,
                    role=OrgRole.MEMBER,
                ),
                invite.id,
                invitee.email,
            )

        members = await repository.get_organization_members_count(data.organization.id)
        assert members == 1
        stored = await invites.get_invite(invite.id)
        assert (stored is not None) is (invite_state == "expired")

    async def test_accept_organization_invite_refuses_a_replaced_invite(
        self,
        repository: UserRepository,
        seeded_organization: OrganizationFixtureData,
        new_user: CreateUser,
    ) -> None:
        data = seeded_organization
        invites = InviteRepository(data.engine)
        invitee = await repository.create_user(
            new_user.model_copy(
                update={"email": f"invitee_{uuid.uuid4().hex}@example.com"}
            )
        )
        original = await invites.create_organization_invite(
            CreateOrganizationInvite(
                email=invitee.email,
                role=OrgRole.ADMIN,
                organization_id=data.organization.id,
                invited_by=data.user.id,
            )
        )
        await set_invite_sent_at(
            data.engine,
            original.id,
            datetime.now(UTC) - OrganizationInviteOrm.lifetime,
        )
        replacement = await invites.create_organization_invite(
            CreateOrganizationInvite(
                email=invitee.email,
                role=OrgRole.MEMBER,
                organization_id=data.organization.id,
                invited_by=data.user.id,
            )
        )

        with pytest.raises(OrganizationInviteNotFoundError):
            await repository.accept_organization_invite(
                OrganizationMemberCreate(
                    user_id=invitee.id,
                    organization_id=data.organization.id,
                    role=OrgRole.ADMIN,
                ),
                original.id,
                invitee.email,
            )

        members = await repository.get_organization_members_count(data.organization.id)
        assert members == 1
        assert await invites.get_invite(original.id) is None
        stored = await invites.get_invite(replacement.id)
        assert stored is not None
        assert stored.role == OrgRole.MEMBER

    async def test_update_organization_member_changes_role(
        self,
        repository: UserRepository,
        seeded_organization_with_members: OrganizationWithMembersFixtureData,
    ) -> None:
        updated_member = await repository.update_organization_member(
            seeded_organization_with_members.organization.id,
            seeded_organization_with_members.members[1].id,
            UpdateOrganizationMember(role=OrgRole.ADMIN),
        )

        assert updated_member
        assert updated_member.id == seeded_organization_with_members.members[1].id
        assert updated_member.role == OrgRole.ADMIN

    async def test_delete_organization_member_removes_member(
        self,
        repository: UserRepository,
        seeded_organization_with_members: OrganizationWithMembersFixtureData,
    ) -> None:
        await repository.delete_organization_member(
            seeded_organization_with_members.organization.id,
            seeded_organization_with_members.members[1].id,
        )
        fetched_member = await repository.get_organization_member_by_id(
            seeded_organization_with_members.organization.id,
            seeded_organization_with_members.members[1].id,
        )

        assert fetched_member is None

    async def test_foreign_organization_cannot_read_update_or_delete_member(
        self,
        repository: UserRepository,
        seeded_organization: OrganizationFixtureData,
    ) -> None:
        data = seeded_organization
        other_org = await repository.create_organization(
            data.user.id, OrganizationCreateIn(name="other organization")
        )

        assert (
            await repository.get_organization_member_by_id(other_org.id, data.member.id)
            is None
        )
        assert (
            await repository.update_organization_member(
                other_org.id,
                data.member.id,
                UpdateOrganizationMember(role=OrgRole.MEMBER),
            )
            is None
        )
        await repository.delete_organization_member(other_org.id, data.member.id)

        unchanged = await repository.get_organization_member_by_id(
            data.organization.id, data.member.id
        )
        assert unchanged is not None
        assert unchanged.id == data.member.id
        assert unchanged.role == OrgRole.OWNER

    async def test_get_organization_members_count_returns_number_of_members(
        self,
        repository: UserRepository,
        seeded_organization_with_members: OrganizationWithMembersFixtureData,
    ) -> None:
        count = await repository.get_organization_members_count(
            seeded_organization_with_members.organization.id
        )

        assert len(seeded_organization_with_members.members) == count

    async def test_get_organization_members_returns_members_ordered_by_role(
        self,
        repository: UserRepository,
        seeded_organization_with_members: OrganizationWithMembersFixtureData,
    ) -> None:
        data = seeded_organization_with_members
        transfers = OwnershipTransferRepository(data.engine)
        request = await transfers.create(
            data.organization.id, data.user.id, data.members[-1].id
        )
        await transfers.resolve(
            data.organization.id, request.id, data.members[-1].user.id, "accepted"
        )
        await repository.update_organization_member(
            data.organization.id,
            data.member.id,
            UpdateOrganizationMember(role=OrgRole.MEMBER),
        )
        await repository.update_organization_member(
            seeded_organization_with_members.organization.id,
            seeded_organization_with_members.members[-2].id,
            UpdateOrganizationMember(role=OrgRole.ADMIN),
        )
        db_members = await repository.get_organization_members(
            seeded_organization_with_members.organization.id
        )

        assert db_members
        assert len(seeded_organization_with_members.members) == len(db_members)
        assert db_members[0].id
        assert (
            db_members[0].organization_id
            == seeded_organization_with_members.organization.id
        )
        assert db_members[0].user.id
        assert [member.role for member in db_members] == [
            OrgRole.OWNER,
            OrgRole.ADMIN,
            *([OrgRole.MEMBER] * (len(seeded_organization_with_members.members) - 2)),
        ]
