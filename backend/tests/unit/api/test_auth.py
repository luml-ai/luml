from unittest.mock import AsyncMock, call, patch
from uuid import UUID

import httpx2
import pytest
from fastapi.testclient import TestClient
from luml.handlers.auth import AuthHandler
from luml.infra.exceptions import AuthError, RefreshTokenReusedError
from luml.infra.rate_limits import Count
from luml.schemas.auth import Token
from luml.schemas.user import AuthProvider, ChangePasswordIn, CurrentUserOut
from luml.settings import RateLimit, config

from tests.support.auth import ANONYMOUS, API_KEY_USER, CALLER_EMAIL, SIGNED_IN_USER
from tests.support.ids import OTHER_USER_ID, USER_ID
from tests.support.rate_limits import set_limits

UPDATE_PROFILE_PATH = "/v1/auth/users/me"


def issued_token(
    token_type: str,
    user_id: UUID = USER_ID,
    secret_key: str = config.AUTH_SECRET_KEY,
) -> str:
    return AuthHandler(secret_key=secret_key)._create_token(
        {"sub": str(user_id), "type": token_type}, expires_delta=3600
    )


def send_token(client: TestClient, path: str, token: str) -> httpx2.Response:
    if path == "/v1/auth/confirm-email":
        return client.get(
            path, params={"confirmation_token": token}, follow_redirects=False
        )
    client.cookies.set("refresh_token", token)
    return client.post(path, headers={"Origin": "https://app.luml.ai"})


class TestAuth:
    token_routes = [
        pytest.param(
            "/v1/auth/refresh",
            "refresh",
            (
                "handle_refresh_token",
                Token(access_token="new", refresh_token="new", token_type="bearer"),
            ),
            id="refresh",
        ),
        pytest.param(
            "/v1/auth/logout", "refresh", ("handle_logout", None), id="logout"
        ),
        pytest.param(
            "/v1/auth/confirm-email",
            "email_confirmation",
            ("handle_email_confirmation", None),
            id="confirm-email",
        ),
    ]

    @pytest.mark.parametrize("field", ["disabled", "auth_method", "password"])
    @patch("luml.api.auth.auth_handler.update_user", new_callable=AsyncMock)
    def test_update_profile_rejects_protected_fields(
        self, mock_update_user: AsyncMock, field: str, client: TestClient
    ) -> None:
        values: dict[str, bool | str] = {
            "disabled": True,
            "auth_method": "GOOGLE",
            "password": "new-password",
        }
        value = values[field]

        response = client.patch(UPDATE_PROFILE_PATH, json={field: value})

        assert response.status_code == 422
        assert response.json()["detail"][0]["loc"] == ["body", field]
        mock_update_user.assert_not_awaited()

    @patch("luml.api.auth.auth_handler.update_user", new_callable=AsyncMock)
    def test_update_profile_accepts_profile_fields(
        self, mock_update_user: AsyncMock, client: TestClient
    ) -> None:
        mock_update_user.return_value = True

        response = client.patch(
            UPDATE_PROFILE_PATH,
            json={
                "full_name": "Updated Name",
                "photo": "https://example.com/photo.jpg",
            },
        )

        assert response.status_code == 200
        mock_update_user.assert_awaited_once()

    @patch("luml.api.auth.limit_requests", new_callable=AsyncMock)
    @patch("luml.api.auth.auth_handler.handle_change_password", new_callable=AsyncMock)
    def test_change_password(
        self,
        mock_change_password: AsyncMock,
        mock_limit_requests: AsyncMock,
        client: TestClient,
    ) -> None:
        mock_change_password.return_value = Token(
            access_token="fresh-access",
            refresh_token="fresh-refresh",
            token_type="bearer",
        )
        response = client.post(
            "/v1/auth/change-password",
            json={
                "current_password": "current-password",
                "new_password": "new-password",
            },
        )

        assert response.status_code == 200
        assert response.json() == {"detail": "Password changed successfully"}
        cookies = "\n".join(response.headers.get_list("set-cookie"))
        assert "access_token=fresh-access" in cookies
        assert "refresh_token=fresh-refresh" in cookies
        mock_change_password.assert_awaited_once_with(
            USER_ID,
            ChangePasswordIn(
                current_password="current-password", new_password="new-password"
            ),
        )
        mock_limit_requests.assert_awaited_once_with(
            Count.per_user("password_change_per_user", USER_ID)
        )

    @patch("luml.api.auth.auth_handler.handle_change_password", new_callable=AsyncMock)
    def test_change_password_rejects_short_passwords(
        self, mock_change_password: AsyncMock, client: TestClient
    ) -> None:
        response = client.post(
            "/v1/auth/change-password",
            json={"current_password": "short", "new_password": "new-password"},
        )

        assert response.status_code == 422
        mock_change_password.assert_not_awaited()

    @patch("luml.api.auth.auth_handler.handle_get_current_user", new_callable=AsyncMock)
    def test_get_current_user_returns_auth_method(
        self, mock_get_current_user: AsyncMock, client: TestClient
    ) -> None:
        mock_get_current_user.return_value = CurrentUserOut(
            id=USER_ID,
            email=CALLER_EMAIL,
            full_name="Caller",
            disabled=False,
            photo=None,
            has_api_key=False,
            auth_method=AuthProvider.EMAIL,
        )

        response = client.get(UPDATE_PROFILE_PATH)

        assert response.status_code == 200
        assert response.json()["auth_method"] == "EMAIL"
        mock_get_current_user.assert_awaited_once_with(USER_ID)

    @pytest.mark.parametrize(("path", "token_type", "handler"), token_routes)
    @pytest.mark.parametrize(
        ("principal", "token_user", "counts"),
        [
            pytest.param(
                ANONYMOUS,
                USER_ID,
                [("browser_session_requests_per_user", USER_ID)],
                id="signed-out",
            ),
            pytest.param(
                SIGNED_IN_USER,
                USER_ID,
                [("browser_session_requests_per_user", USER_ID)],
                id="own-session",
            ),
            pytest.param(
                SIGNED_IN_USER,
                OTHER_USER_ID,
                [
                    ("browser_session_requests_per_user", USER_ID),
                    ("browser_session_requests_per_user", OTHER_USER_ID),
                ],
                id="other-session",
            ),
            pytest.param(
                API_KEY_USER,
                USER_ID,
                [
                    ("api_key_requests_per_user", USER_ID),
                    ("browser_session_requests_per_user", USER_ID),
                ],
                id="api-key",
            ),
        ],
        indirect=["principal"],
    )
    def test_token_routes_count_once_towards_the_session_limit_of_the_tokens_user(
        self,
        client: TestClient,
        monkeypatch: pytest.MonkeyPatch,
        path: str,
        token_type: str,
        handler: tuple[str, Token | None],
        token_user: UUID,
        counts: list[tuple[str, UUID]],
    ) -> None:
        counted = AsyncMock()
        monkeypatch.setattr("luml.api.auth.limit_requests", counted)
        monkeypatch.setattr("luml.infra.rate_limits.limit_requests", counted)

        with patch(
            f"luml.api.auth.auth_handler.{handler[0]}",
            new_callable=AsyncMock,
            return_value=handler[1],
        ):
            response = send_token(client, path, issued_token(token_type, token_user))

        assert response.status_code < 400
        assert counted.await_args_list == [
            call(Count.per_user(limit, user_id)) for limit, user_id in counts
        ]

    @pytest.mark.parametrize(("path", "token_type", "handler"), token_routes)
    @pytest.mark.parametrize("principal", [ANONYMOUS], indirect=True)
    def test_token_routes_count_nothing_for_tokens_the_platform_did_not_issue(
        self,
        client: TestClient,
        monkeypatch: pytest.MonkeyPatch,
        path: str,
        token_type: str,
        handler: tuple[str, Token | None],
    ) -> None:
        counted = AsyncMock()
        monkeypatch.setattr("luml.api.auth.limit_requests", counted)
        tokens = [
            issued_token(token_type, secret_key="another-secret-key-" * 2),
            issued_token("access"),
            "made-up",
        ]

        with patch(
            f"luml.api.auth.auth_handler.{handler[0]}",
            new_callable=AsyncMock,
            side_effect=AuthError("Invalid token", 400),
        ):
            codes = [send_token(client, path, token).status_code for token in tokens]

        assert codes == [400] * 3
        counted.assert_not_awaited()

    @pytest.mark.parametrize("principal", [ANONYMOUS], indirect=True)
    def test_a_refused_refresh_keeps_the_session(
        self,
        client: TestClient,
        rate_limit_script: AsyncMock,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        set_limits(
            monkeypatch,
            browser_session_requests_per_user=RateLimit(
                value=600, window_seconds=60, mode="enforced"
            ),
        )
        rate_limit_script.side_effect = lambda keys, args: [601, 30_000]

        with patch(
            "luml.api.auth.auth_handler.handle_refresh_token", new_callable=AsyncMock
        ) as refresh:
            response = send_token(client, "/v1/auth/refresh", issued_token("refresh"))

        assert response.status_code == 429
        assert response.json() == {"detail": "Too many requests"}
        assert response.headers["Retry-After"] == "30"
        assert response.headers.get_list("set-cookie") == []
        refresh.assert_not_awaited()


@pytest.mark.parametrize("path", ["/v1/auth/refresh", "/v1/auth/logout"])
@pytest.mark.parametrize("authorization", [None, "Bearer ignored-token"])
@patch("luml.api.auth.auth_handler.handle_refresh_token", new_callable=AsyncMock)
@patch("luml.api.auth.auth_handler.handle_logout", new_callable=AsyncMock)
def test_refresh_and_logout_reject_cross_site_cookies(
    mock_logout: AsyncMock,
    mock_refresh: AsyncMock,
    path: str,
    authorization: str | None,
    client: TestClient,
) -> None:
    client.cookies.set("refresh_token", "refresh-cookie")
    headers = {"Origin": "https://evil.example"}
    if authorization:
        headers["Authorization"] = authorization

    response = client.post(path, headers=headers)

    assert response.status_code == 403
    mock_logout.assert_not_awaited()
    mock_refresh.assert_not_awaited()


@pytest.mark.parametrize(
    ("error", "clears_cookies"),
    [
        (AuthError("Invalid refresh token", 400), True),
        (AuthError("Token has been revoked", 400), True),
        (AuthError("User not found", 404), True),
        (RefreshTokenReusedError(), False),
    ],
    ids=["invalid", "password-changed", "user-deleted", "reused"],
)
@patch("luml.api.auth.auth_handler.handle_refresh_token", new_callable=AsyncMock)
def test_failed_refresh_clears_session_cookies_unless_token_was_reused(
    mock_refresh: AsyncMock,
    error: AuthError,
    clears_cookies: bool,
    client: TestClient,
) -> None:
    mock_refresh.side_effect = error
    client.cookies.set("access_token", "access-cookie")
    client.cookies.set("refresh_token", "refresh-cookie")

    response = client.post(
        "/v1/auth/refresh", headers={"Origin": "https://app.luml.ai"}
    )

    assert response.status_code == error.status_code
    assert response.json() == {"detail": error.message}
    cookies = response.headers.get_list("set-cookie")
    if clears_cookies:
        assert sorted(cookie.split("=")[0] for cookie in cookies) == [
            "access_token",
            "refresh_token",
        ]
        assert all("Max-Age=0" in cookie for cookie in cookies)
    else:
        assert cookies == []
    mock_refresh.assert_awaited_once_with("refresh-cookie")


@patch("luml.api.auth.auth_handler.update_user", new_callable=AsyncMock)
def test_cookie_profile_mutation_requires_trusted_origin(
    mock_update: AsyncMock, client: TestClient
) -> None:
    client.cookies.set("access_token", "access-cookie")

    response = client.patch(UPDATE_PROFILE_PATH, json={"full_name": "updated"})

    assert response.status_code == 403
    mock_update.assert_not_awaited()

    mock_update.return_value = True
    response = client.patch(
        UPDATE_PROFILE_PATH,
        json={"full_name": "updated"},
        headers={"Origin": "https://app.luml.ai"},
    )

    assert response.status_code == 200
    mock_update.assert_awaited_once()


@pytest.mark.parametrize("principal", [ANONYMOUS], indirect=True)
@pytest.mark.parametrize("refresh_cookie", [None, "", "unvalidated-cookie"])
@patch("luml.api.auth.auth_handler.handle_get_current_user", new_callable=AsyncMock)
def test_session_check_signals_refresh_without_granting_access(
    mock_get_current_user: AsyncMock,
    refresh_cookie: str | None,
    client: TestClient,
) -> None:
    if refresh_cookie is not None:
        client.cookies.set("refresh_token", refresh_cookie)

    response = client.get(UPDATE_PROFILE_PATH)

    assert response.status_code == 401
    assert response.json() == {
        "detail": "Session refresh required" if refresh_cookie else "Not authenticated"
    }
    mock_get_current_user.assert_not_awaited()


@pytest.mark.parametrize("principal", [API_KEY_USER], indirect=True)
@patch("luml.api.auth.auth_handler.handle_get_current_user", new_callable=AsyncMock)
def test_session_check_still_requires_jwt_scope(
    mock_get_current_user: AsyncMock, client: TestClient
) -> None:
    client.cookies.set("refresh_token", "unvalidated-cookie")

    response = client.get(UPDATE_PROFILE_PATH)

    assert response.status_code == 403
    mock_get_current_user.assert_not_awaited()


@pytest.mark.parametrize("principal", [ANONYMOUS], indirect=True)
@pytest.mark.parametrize("method", ["patch", "delete"])
def test_profile_mutations_do_not_offer_session_refresh(
    method: str, client: TestClient
) -> None:
    client.cookies.set("refresh_token", "unvalidated-cookie")

    response = client.request(
        method,
        UPDATE_PROFILE_PATH,
        headers={"Origin": "https://app.luml.ai"},
        json={"full_name": "updated"} if method == "patch" else None,
    )

    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


@pytest.mark.parametrize(
    ("method", "path", "payload", "handler"),
    [
        ("get", UPDATE_PROFILE_PATH, None, "handle_get_current_user"),
        ("delete", UPDATE_PROFILE_PATH, None, "handle_delete_account"),
        ("patch", UPDATE_PROFILE_PATH, {"full_name": "Changed"}, "update_user"),
        (
            "post",
            "/v1/auth/change-password",
            {"current_password": "test_password", "new_password": "new-password"},
            "handle_change_password",
        ),
        (
            "post",
            "/v1/auth/change-email",
            {"current_password": "test_password", "new_email": "new@example.com"},
            "handle_change_email",
        ),
    ],
)
def test_account_routes_act_on_the_authenticated_user_id(
    client: TestClient,
    method: str,
    path: str,
    payload: dict[str, str] | None,
    handler: str,
) -> None:
    with (
        patch(
            f"luml.api.auth.auth_handler.{handler}", new_callable=AsyncMock
        ) as mocked,
        patch("luml.api.auth.limit_auth_attempts"),
        patch("luml.api.auth.limit_requests"),
    ):
        if handler == "handle_change_password":
            mocked.return_value = Token(
                access_token="new", refresh_token="new", token_type="bearer"
            )
        elif handler == "handle_get_current_user":
            mocked.return_value = CurrentUserOut(
                id=USER_ID, email=CALLER_EMAIL, auth_method=AuthProvider.EMAIL
            )
        elif handler == "handle_change_email":
            mocked.return_value = {"detail": "Sent"}
        else:
            mocked.return_value = True
        client.request(method, path, json=payload)

    assert mocked.await_args is not None
    assert mocked.await_args.args[0] == USER_ID
    assert mocked.await_args.kwargs == {}
