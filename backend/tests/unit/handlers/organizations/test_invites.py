from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from luml.handlers.organizations import OrganizationHandler
from luml.infra.exceptions import (
    ApplicationError,
    InsufficientPermissionsError,
    OrganizationInviteExpiredError,
    OrganizationLimitReachedError,
)
from luml.models import OrganizationInviteOrm
from luml.schemas.organization import (
    CreateOrganizationInvite,
    CreateOrganizationInviteIn,
    OrganizationInvite,
    OrganizationMemberCreate,
    OrgRole,
    UserInvite,
)
from luml.schemas.permissions import Action, Resource
from luml.schemas.user import UserOut
from luml.settings import config

from tests.support.ids import INVITE_ID, ORGANIZATION_ID, USER_ID
from tests.support.mocks import CollaboratorMocks


class TestOrganizationInvites:
    @pytest.mark.parametrize(
        ("inviter_role", "invite_role"),
        [
            (OrgRole.OWNER, OrgRole.ADMIN),
            (OrgRole.ADMIN, OrgRole.MEMBER),
        ],
    )
    @pytest.mark.parametrize("email", ["test@example.com", "Test@Example.com"])
    async def test_send_invite_creates_invite_and_sends_email(
        self,
        mocks: CollaboratorMocks[OrganizationHandler],
        new_invite: CreateOrganizationInvite,
        user_out: UserOut,
        inviter_role: OrgRole,
        invite_role: OrgRole,
        email: str,
    ) -> None:
        invite_in = CreateOrganizationInviteIn(
            email=email,
            role=invite_role,
        )
        sent_at = datetime(2026, 1, 1, 12, tzinfo=UTC)
        created_invite = OrganizationInvite(
            id=INVITE_ID,
            email=new_invite.email,
            role=invite_role,
            organization_id=new_invite.organization_id,
            created_at=sent_at,
            expires_at=sent_at + OrganizationInviteOrm.lifetime,
        )

        mocks.invites_repository.get_organization_invite_by_email.return_value = None
        mocks.user_repository.get_organization_member_by_email.return_value = None
        mocks.user_repository.get_public_user_by_id.return_value = user_out
        mocks.invites_repository.create_organization_invite.return_value = (
            created_invite
        )
        mocks.invites_repository.get_invite.return_value = created_invite
        mocks.user_repository.get_organization_member_role.return_value = inviter_role
        mocks.user_repository.get_organization_details.return_value = Mock(
            members_limit=50, total_members=0
        )

        result = await mocks.handler.send_invite(
            user_out.id, new_invite.organization_id, invite_in
        )

        assert result == created_invite

        mocks.email_handler.send_organization_invite_email.assert_awaited_once_with(
            created_invite.email,
            "",
            "",
            f"{config.APP_URL}/invitations?expires=1769860800",
        )
        mocks.invites_repository.create_organization_invite.assert_awaited_once_with(
            CreateOrganizationInvite(
                email=new_invite.email,
                role=invite_role,
                organization_id=new_invite.organization_id,
                invited_by=user_out.id,
            )
        )
        mocks.permissions_handler.check_permissions.assert_awaited_once_with(
            new_invite.organization_id,
            user_out.id,
            Resource.ORGANIZATION_INVITE,
            Action.CREATE,
        )

    async def test_send_invite_raises_when_admin_invites_admin(
        self,
        mocks: CollaboratorMocks[OrganizationHandler],
        new_invite: CreateOrganizationInvite,
    ) -> None:
        invite_in = CreateOrganizationInviteIn(
            email=new_invite.email,
            role=OrgRole.ADMIN,
        )
        mocks.user_repository.get_organization_member_role.return_value = OrgRole.ADMIN

        with pytest.raises(
            InsufficientPermissionsError,
            match="Only Organization Owner can invite new admins.",
        ):
            await mocks.handler.send_invite(
                new_invite.invited_by, new_invite.organization_id, invite_in
            )

        mocks.invites_repository.create_organization_invite.assert_not_awaited()
        mocks.permissions_handler.check_permissions.assert_awaited_once_with(
            new_invite.organization_id,
            new_invite.invited_by,
            Resource.ORGANIZATION_INVITE,
            Action.CREATE,
        )

    @pytest.mark.parametrize("uppercase", [False, True])
    async def test_send_invite_raises_when_user_invites_themselves(
        self,
        mocks: CollaboratorMocks[OrganizationHandler],
        new_invite: CreateOrganizationInvite,
        user_out: UserOut,
        uppercase: bool,
    ) -> None:
        invite_in = CreateOrganizationInviteIn(
            email=user_out.email.upper() if uppercase else user_out.email,
            role=new_invite.role,
        )

        mocks.user_repository.get_public_user_by_id.return_value = user_out
        mocks.user_repository.get_organization_member_role.return_value = OrgRole.OWNER

        with pytest.raises(ApplicationError, match="You can't invite yourself"):
            await mocks.handler.send_invite(
                user_out.id, new_invite.organization_id, invite_in
            )

        mocks.permissions_handler.check_permissions.assert_awaited_once_with(
            new_invite.organization_id,
            user_out.id,
            Resource.ORGANIZATION_INVITE,
            Action.CREATE,
        )

    async def test_cancel_invite_deletes_invite(
        self, mocks: CollaboratorMocks[OrganizationHandler]
    ) -> None:
        mocks.invites_repository.delete_organization_invite.return_value = None

        await mocks.handler.cancel_invite(USER_ID, ORGANIZATION_ID, INVITE_ID)
        mocks.invites_repository.delete_organization_invite.assert_awaited_once_with(
            ORGANIZATION_ID, INVITE_ID
        )
        mocks.permissions_handler.check_permissions.assert_awaited_once_with(
            ORGANIZATION_ID, USER_ID, Resource.ORGANIZATION_INVITE, Action.DELETE
        )

    @pytest.mark.parametrize("email", ["test@example.com", "Test@Example.com"])
    async def test_accept_invite_creates_member_and_deletes_user_invites(
        self,
        mocks: CollaboratorMocks[OrganizationHandler],
        new_invite: CreateOrganizationInvite,
        email: str,
    ) -> None:
        stored_invite = OrganizationInviteOrm(
            **new_invite.model_dump(exclude={"email"}),
            id=INVITE_ID,
            email=email,
            created_at=datetime.now(UTC),
        )

        mocks.invites_repository.get_invite.return_value = stored_invite
        mocks.user_repository.get_user_organizations_limit.return_value = 5
        mocks.user_repository.get_user_organizations_membership_count.return_value = 0
        mocks.user_repository.get_organization_details.return_value = Mock(
            members_limit=50, total_members=0
        )

        await mocks.handler.accept_invite(stored_invite.id, USER_ID, "test@example.com")
        mocks.invites_repository.get_invite.assert_awaited_once_with(stored_invite.id)
        mocks.user_repository.get_organization_details.assert_awaited_once_with(
            stored_invite.organization_id
        )
        mocks.user_repository.accept_organization_invite.assert_awaited_once_with(
            OrganizationMemberCreate(
                user_id=USER_ID,
                organization_id=stored_invite.organization_id,
                role=OrgRole(stored_invite.role),
            ),
            INVITE_ID,
            stored_invite.email,
        )

    @pytest.mark.parametrize("limit", ["user", "organization"])
    async def test_accept_invite_at_capacity_preserves_invite_without_membership(
        self,
        mocks: CollaboratorMocks[OrganizationHandler],
        invite: OrganizationInvite,
        limit: str,
    ) -> None:
        mocks.invites_repository.get_invite.return_value = invite
        mocks.user_repository.get_user_organizations_limit.return_value = 2
        mocks.user_repository.get_user_organizations_membership_count.return_value = (
            2 if limit == "user" else 1
        )
        mocks.user_repository.get_organization_details.return_value = Mock(
            members_limit=1, total_members=1
        )

        with pytest.raises(OrganizationLimitReachedError):
            await mocks.handler.accept_invite(invite.id, USER_ID, invite.email)

        mocks.user_repository.accept_organization_invite.assert_not_awaited()

    @pytest.mark.parametrize("email", ["test@example.com", "Test@Example.com"])
    async def test_reject_invite_deletes_invite(
        self, mocks: CollaboratorMocks[OrganizationHandler], email: str
    ) -> None:
        mocks.invites_repository.delete_organization_invite.return_value = None
        mocks.invites_repository.get_invite.return_value = Mock(
            email=email,
            organization_id=ORGANIZATION_ID,
            expires_at=datetime.now(UTC) + timedelta(minutes=1),
        )

        await mocks.handler.reject_invite(INVITE_ID, "test@example.com")
        mocks.invites_repository.delete_organization_invite.assert_awaited_once_with(
            ORGANIZATION_ID, INVITE_ID
        )

    @pytest.mark.parametrize("action", ["accept", "reject"])
    @pytest.mark.parametrize(
        "expired_for", [timedelta(0), timedelta(days=1)], ids=["boundary", "older"]
    )
    async def test_expired_invite_is_refused_and_deleted(
        self,
        mocks: CollaboratorMocks[OrganizationHandler],
        monkeypatch: pytest.MonkeyPatch,
        invite: OrganizationInvite,
        action: str,
        expired_for: timedelta,
    ) -> None:
        clock = Mock()
        clock.now.return_value = invite.expires_at + expired_for
        monkeypatch.setattr("luml.handlers.organizations.datetime", clock)
        mocks.invites_repository.get_invite.return_value = invite
        attempt = (
            mocks.handler.accept_invite(invite.id, USER_ID, invite.email)
            if action == "accept"
            else mocks.handler.reject_invite(invite.id, invite.email)
        )

        with pytest.raises(OrganizationInviteExpiredError) as error:
            await attempt

        assert error.value.status_code == 410
        assert error.value.message == (
            "This invitation has expired. "
            "Ask an organization owner or admin to send a new one."
        )
        mocks.invites_repository.delete_organization_invite.assert_awaited_once_with(
            invite.organization_id, invite.id
        )
        mocks.user_repository.accept_organization_invite.assert_not_awaited()

    async def test_invite_is_accepted_until_the_moment_it_expires(
        self,
        mocks: CollaboratorMocks[OrganizationHandler],
        monkeypatch: pytest.MonkeyPatch,
        invite: OrganizationInvite,
    ) -> None:
        clock = Mock()
        clock.now.return_value = invite.expires_at - timedelta(microseconds=1)
        monkeypatch.setattr("luml.handlers.organizations.datetime", clock)
        mocks.invites_repository.get_invite.return_value = invite
        mocks.user_repository.get_user_organizations_limit.return_value = 5
        mocks.user_repository.get_user_organizations_membership_count.return_value = 0
        mocks.user_repository.get_organization_details.return_value = Mock(
            members_limit=50, total_members=0
        )

        await mocks.handler.accept_invite(invite.id, USER_ID, invite.email)

        mocks.user_repository.accept_organization_invite.assert_awaited_once()
        mocks.invites_repository.delete_organization_invite.assert_not_awaited()

    @pytest.mark.parametrize("action", ["accept", "reject"])
    async def test_expired_invite_of_another_email_stays_forbidden(
        self,
        mocks: CollaboratorMocks[OrganizationHandler],
        invite: OrganizationInvite,
        action: str,
    ) -> None:
        mocks.invites_repository.get_invite.return_value = invite.model_copy(
            update={"expires_at": datetime.now(UTC) - timedelta(days=1)}
        )

        attempt = (
            mocks.handler.accept_invite(invite.id, USER_ID, "other@example.com")
            if action == "accept"
            else mocks.handler.reject_invite(invite.id, "other@example.com")
        )

        with pytest.raises(
            InsufficientPermissionsError, match="This invite is not for you"
        ):
            await attempt

        mocks.invites_repository.delete_organization_invite.assert_not_awaited()
        mocks.user_repository.accept_organization_invite.assert_not_awaited()

    async def test_get_organization_invites_returns_organization_invites(
        self,
        mocks: CollaboratorMocks[OrganizationHandler],
        invite: OrganizationInvite,
    ) -> None:
        expected = [invite]

        mocks.invites_repository.get_invites_by_organization_id.return_value = expected

        actual = await mocks.handler.get_organization_invites(USER_ID, ORGANIZATION_ID)

        assert actual == expected
        mocks.invites_repository.get_invites_by_organization_id.assert_awaited_once()
        mocks.permissions_handler.check_permissions.assert_awaited_once_with(
            ORGANIZATION_ID, USER_ID, Resource.ORGANIZATION_INVITE, Action.LIST
        )

    async def test_get_user_invites_returns_invites_for_email(
        self,
        mocks: CollaboratorMocks[OrganizationHandler],
        user_invite: UserInvite,
    ) -> None:
        expected = [user_invite]
        mocks.invites_repository.get_invites_by_user_email.return_value = expected

        actual = await mocks.handler.get_user_invites(user_invite.email)

        assert actual == expected
        mocks.invites_repository.get_invites_by_user_email.assert_awaited_once()
