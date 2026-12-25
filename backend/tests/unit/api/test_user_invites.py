from unittest.mock import AsyncMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from luml.infra.exceptions import OrganizationInviteExpiredError
from luml.service import AppService

from tests.support.auth import CALLER_EMAIL
from tests.support.ids import INVITE_ID, USER_ID

ACCEPT_PATH = f"/v1/users/me/invitations/{INVITE_ID}/accept"


class TestUserInvites:
    @patch(
        "luml.api.user.user_invites.organization_handler.accept_invite",
        new_callable=AsyncMock,
    )
    def test_accept_invitation_returns_detail_response(
        self, mock_accept_invite: AsyncMock, app: AppService, client: TestClient
    ) -> None:
        response = client.post(ACCEPT_PATH)

        assert response.status_code == 200
        assert response.json() == {"detail": "Invitation accepted successfully"}
        mock_accept_invite.assert_awaited_once_with(INVITE_ID, USER_ID, CALLER_EMAIL)

        operation = app.openapi()["paths"][
            "/v1/users/me/invitations/{invite_id}/accept"
        ]["post"]
        response_schema = operation["responses"]["200"]["content"]["application/json"][
            "schema"
        ]
        assert response_schema == {"$ref": "#/components/schemas/DetailResponse"}

    @patch(
        "luml.api.user.user_invites.organization_handler.accept_invite",
        new_callable=AsyncMock,
    )
    def test_accept_invitation_does_not_report_success_on_failure(
        self, mock_accept_invite: AsyncMock, client: TestClient
    ) -> None:
        mock_accept_invite.side_effect = HTTPException(
            status_code=404, detail="Not found"
        )

        response = client.post(ACCEPT_PATH)

        assert response.status_code == 404
        assert response.json() == {"detail": "Not found"}

    @pytest.mark.parametrize("action", ["accept", "reject"])
    def test_expired_invitation_is_reported_as_gone(
        self, client: TestClient, action: str
    ) -> None:
        with patch(
            f"luml.api.user.user_invites.organization_handler.{action}_invite",
            new_callable=AsyncMock,
            side_effect=OrganizationInviteExpiredError(),
        ):
            response = client.post(f"/v1/users/me/invitations/{INVITE_ID}/{action}")

        assert response.status_code == 410
        assert response.json() == {
            "detail": "This invitation has expired. "
            "Ask an organization owner or admin to send a new one."
        }
