from datetime import UTC
from time import time
from unittest.mock import ANY, Mock, patch
from uuid import uuid4

import jwt
import pytest
from jwt.exceptions import InvalidTokenError
from luml.handlers.auth import AuthHandler
from luml.infra.exceptions import AuthError, RefreshTokenReusedError
from luml.schemas.auth import Token
from luml.schemas.user import CurrentUserOut, SignInUser, User

from tests.support.mocks import CollaboratorMocks
from tests.unit.handlers.auth.conftest import Passwords


@pytest.fixture(autouse=True)
def stored_user(mocks: CollaboratorMocks[AuthHandler], user: User) -> None:
    mocks.user_repository.get_user.return_value = user
    mocks.user_repository.get_user_by_id.return_value = user
    mocks.token_black_list_repository.add_token.return_value = True


def _current_user(user: User, **changes: object) -> CurrentUserOut:
    current = CurrentUserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        disabled=user.disabled,
        photo=user.photo,
        has_api_key=False,
        auth_method=user.auth_method,
        hashed_password=user.hashed_password,
    )
    return current.model_copy(update=changes)


def _payload(mocks: CollaboratorMocks[AuthHandler], token: str) -> dict[str, object]:
    return jwt.decode(
        token, mocks.handler.secret_key, algorithms=[mocks.handler.algorithm]
    )


class TestAuthTokens:
    def test_create_tokens_identify_the_user_by_id(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        actual = mocks.handler._create_tokens(user)

        access = _payload(mocks, actual.access_token)
        refresh = _payload(mocks, actual.refresh_token or "")
        fingerprint = mocks.handler._credentials_fingerprint(user)
        assert actual.token_type == "bearer"
        assert (access["sub"], access["type"], access["fp"]) == (
            str(user.id),
            "access",
            fingerprint,
        )
        assert (refresh["sub"], refresh["type"], refresh["fp"]) == (
            str(user.id),
            "refresh",
            fingerprint,
        )
        assert user.email not in str(access) + str(refresh)
        assert access["jti"] != refresh["jti"]
        assert (
            access["jti"]
            != _payload(mocks, mocks.handler._create_tokens(user).access_token)["jti"]
        )

    def test_fingerprint_changes_with_password_and_with_email(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        fingerprint = mocks.handler._credentials_fingerprint(user)

        assert fingerprint != mocks.handler._credentials_fingerprint(
            user.model_copy(update={"hashed_password": "other-hash"})
        )
        assert fingerprint != mocks.handler._credentials_fingerprint(
            user.model_copy(update={"email": "other@example.com"})
        )

    def test_verify_token_returns_user_id_and_fingerprint(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        tokens = mocks.handler._create_tokens(user)

        assert mocks.handler._verify_token(tokens.access_token) == (
            user.id,
            mocks.handler._credentials_fingerprint(user),
        )

    @pytest.mark.parametrize(
        "payload",
        [
            {"type": "access", "fp": "fingerprint"},
            {"sub": "user@example.com", "type": "access", "fp": "fingerprint"},
            {"sub": "user@example.com", "type": "access", "pwh": "fingerprint"},
            {"sub": "not-a-uuid", "type": "access", "fp": "fingerprint"},
            {"sub": "00000000-0000-0000-0000-000000000001", "type": "access"},
        ],
        ids=["no-subject", "legacy-email", "legacy-fingerprint", "bad-id", "no-fp"],
    )
    def test_verify_token_rejects_tokens_without_an_id_and_fingerprint(
        self, mocks: CollaboratorMocks[AuthHandler], payload: dict[str, object]
    ) -> None:
        token = mocks.handler._create_token(payload, 3600)

        with pytest.raises(AuthError, match="Invalid token") as error:
            mocks.handler._verify_token(token)

        assert error.value.status_code == 401

    def test_verify_token_raises_when_jwt_invalid(
        self, mocks: CollaboratorMocks[AuthHandler]
    ) -> None:
        with patch("luml.handlers.auth.jwt.decode") as mock_jwt_decode:
            mock_jwt_decode.side_effect = InvalidTokenError()

            with pytest.raises(AuthError, match="Invalid token") as exc_info:
                mocks.handler._verify_token("invalid_token")

        assert exc_info.value.status_code == 401

    @pytest.mark.parametrize(
        "purpose",
        ["refresh", "email_confirmation", "password_reset", "legacy_typeless"],
    )
    def test_verify_token_rejects_tokens_not_minted_for_api_access(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        purpose: str,
        tokens_by_purpose: dict[str, str],
    ) -> None:
        with pytest.raises(AuthError) as error:
            mocks.handler._verify_token(tokens_by_purpose[purpose])

        assert error.value.status_code == 401

    async def test_handle_refresh_token_returns_new_tokens(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        monkeypatch: pytest.MonkeyPatch,
        user: User,
        tokens: Token,
    ) -> None:
        refresh_token = mocks.handler._create_tokens(user).refresh_token or ""
        create_tokens = Mock(return_value=tokens)
        monkeypatch.setattr(mocks.handler, "_create_tokens", create_tokens)

        result = await mocks.handler.handle_refresh_token(refresh_token)

        assert result == tokens
        mocks.user_repository.get_user_by_id.assert_awaited_once_with(user.id)
        mocks.user_repository.get_user.assert_not_awaited()
        mocks.token_black_list_repository.add_token.assert_awaited_once_with(
            refresh_token, ANY
        )
        create_tokens.assert_called_once_with(user)
        mocks.invites_repository.delete_expired_invites.assert_awaited_once_with()
        mocks.user_repository.delete_expired_signups.assert_awaited_once_with()

    async def test_handle_refresh_token_raises_when_token_type_is_not_refresh(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        with pytest.raises(AuthError, match="Invalid token type") as error:
            await mocks.handler.handle_refresh_token(
                mocks.handler._create_tokens(user).access_token
            )

        assert error.value.status_code == 400

    async def test_handle_refresh_token_raises_when_reused(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        mocks.token_black_list_repository.add_token.return_value = False
        refresh_token = mocks.handler._create_tokens(user).refresh_token or ""

        with pytest.raises(
            RefreshTokenReusedError, match="Token has been revoked"
        ) as error:
            await mocks.handler.handle_refresh_token(refresh_token)

        assert error.value.status_code == 400
        mocks.token_black_list_repository.add_token.assert_awaited_once_with(
            refresh_token, ANY
        )

    @pytest.mark.parametrize(
        "change",
        [{"hashed_password": "replacement-hash"}, {"email": "changed@example.com"}],
        ids=["password", "email"],
    )
    async def test_handle_refresh_token_rejects_token_issued_before_a_change(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        user: User,
        change: dict[str, str],
    ) -> None:
        refresh_token = mocks.handler._create_tokens(user).refresh_token or ""
        mocks.user_repository.get_user_by_id.return_value = user.model_copy(
            update=change
        )

        with pytest.raises(AuthError, match="Token has been revoked") as error:
            await mocks.handler.handle_refresh_token(refresh_token)

        assert not isinstance(error.value, RefreshTokenReusedError)
        assert error.value.status_code == 400
        mocks.token_black_list_repository.add_token.assert_not_awaited()

    async def test_handle_refresh_token_raises_when_user_not_found(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        mocks.user_repository.get_user_by_id.return_value = None

        with pytest.raises(AuthError, match="Token has been revoked") as error:
            await mocks.handler.handle_refresh_token(
                mocks.handler._create_tokens(user).refresh_token or ""
            )

        assert error.value.status_code == 400

    async def test_legacy_refresh_token_is_exchanged_for_id_tokens(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        expires = int(time()) + 600
        legacy = mocks.handler._create_token(
            {
                "sub": user.email,
                "type": "refresh",
                "pwh": mocks.handler._legacy_password_fingerprint(user.hashed_password),
                "jti": str(uuid4()),
            },
            600,
        )
        mocks.user_repository.get_user_created_before.return_value = user

        tokens = await mocks.handler.handle_refresh_token(legacy)

        email, moment = mocks.user_repository.get_user_created_before.await_args.args
        assert email == user.email
        assert (
            abs(
                moment.timestamp()
                - (
                    expires
                    - mocks.handler.refresh_token_expire
                    + AuthHandler.legacy_token_clock_skew
                )
            )
            <= 2
        )
        assert moment.tzinfo == UTC
        assert mocks.handler._verify_token(tokens.access_token) == (
            user.id,
            mocks.handler._credentials_fingerprint(user),
        )
        mocks.token_black_list_repository.add_token.assert_awaited_once_with(
            legacy, ANY
        )

    @pytest.mark.parametrize("case", ["stale-password", "account-created-later"])
    async def test_legacy_refresh_token_is_rejected_when_it_cannot_be_trusted(
        self, mocks: CollaboratorMocks[AuthHandler], user: User, case: str
    ) -> None:
        legacy = mocks.handler._create_token(
            {
                "sub": user.email,
                "type": "refresh",
                "pwh": mocks.handler._legacy_password_fingerprint("previous-hash"),
            },
            600,
        )
        mocks.user_repository.get_user_created_before.return_value = (
            user if case == "stale-password" else None
        )

        with pytest.raises(AuthError, match="Token has been revoked"):
            await mocks.handler.handle_refresh_token(legacy)

        mocks.token_black_list_repository.add_token.assert_not_awaited()

    async def test_handle_logout_blacklists_access_and_refresh_tokens(
        self, mocks: CollaboratorMocks[AuthHandler]
    ) -> None:
        access_token = "access.token"
        refresh_token = "refresh.token"

        with patch("luml.handlers.auth.jwt.decode") as mock_jwt_decode:
            mock_jwt_decode.side_effect = [{"exp": 12345}, {"exp": 67890}]

            await mocks.handler.handle_logout(access_token, refresh_token)

        assert mock_jwt_decode.call_count == 2
        add_token = mocks.token_black_list_repository.add_token
        add_token.assert_any_await(access_token, 67890)
        add_token.assert_any_await(refresh_token, 12345)
        assert add_token.await_count == 2

    async def test_handle_logout_raises_when_refresh_token_invalid(
        self, mocks: CollaboratorMocks[AuthHandler]
    ) -> None:
        with patch("luml.handlers.auth.jwt.decode") as mock_jwt_decode:
            mock_jwt_decode.side_effect = InvalidTokenError("Invalid refresh")

            with pytest.raises(AuthError, match="Invalid refresh token") as error:
                await mocks.handler.handle_logout(None, "token")

        assert error.value.status_code == 400

    async def test_signin_refresh_and_logout_flow_survives_token_typing(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        user: User,
        passwords: Passwords,
    ) -> None:
        signin = await mocks.handler.handle_signin(
            SignInUser(email=user.email, password=passwords.password)
        )
        assert signin.token.refresh_token
        identity = (user.id, mocks.handler._credentials_fingerprint(user))
        assert mocks.handler._verify_token(signin.token.access_token) == identity

        refreshed = await mocks.handler.handle_refresh_token(signin.token.refresh_token)
        assert refreshed.refresh_token
        assert mocks.handler._verify_token(refreshed.access_token) == identity

        await mocks.handler.handle_logout(
            refreshed.access_token, refreshed.refresh_token
        )

        blacklisted = {
            call.args[0]
            for call in mocks.token_black_list_repository.add_token.await_args_list
        }
        assert {refreshed.access_token, refreshed.refresh_token} <= blacklisted

    async def test_is_token_blacklisted_returns_repository_verdict(
        self, mocks: CollaboratorMocks[AuthHandler]
    ) -> None:
        mocks.token_black_list_repository.is_token_blacklisted.return_value = True
        token = "token"

        result = await mocks.handler.is_token_blacklisted(token)

        assert result is True
        mocks.token_black_list_repository.is_token_blacklisted.assert_awaited_once_with(
            token
        )

    @pytest.mark.parametrize(
        "change",
        [{"hashed_password": "replacement-hash"}, {"email": "changed@example.com"}],
        ids=["password", "email"],
    )
    async def test_current_user_rejects_fingerprint_issued_before_a_change(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        user: User,
        change: dict[str, str],
    ) -> None:
        fingerprint = mocks.handler._credentials_fingerprint(user)
        mocks.user_repository.get_current_user_by_id.return_value = _current_user(
            user, **change
        )

        with pytest.raises(AuthError, match="revoked") as error:
            await mocks.handler.handle_get_current_user(user.id, fingerprint)

        assert error.value.status_code == 401

    @pytest.mark.parametrize("with_fingerprint", [True, False])
    async def test_current_user_is_read_by_id(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        user: User,
        with_fingerprint: bool,
    ) -> None:
        mocks.user_repository.get_current_user_by_id.return_value = _current_user(user)
        fingerprint = (
            mocks.handler._credentials_fingerprint(user) if with_fingerprint else None
        )

        current = await mocks.handler.handle_get_current_user(user.id, fingerprint)

        assert current.email == user.email
        assert "hashed_password" not in current.model_dump()
        mocks.user_repository.get_current_user_by_id.assert_awaited_once_with(user.id)

    async def test_current_user_rejects_disabled_and_missing_accounts(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        mocks.user_repository.get_current_user_by_id.return_value = _current_user(
            user, disabled=True
        )
        with pytest.raises(AuthError, match="disabled"):
            await mocks.handler.handle_get_current_user(user.id)

        mocks.user_repository.get_current_user_by_id.return_value = None
        with pytest.raises(AuthError, match="User not found"):
            await mocks.handler.handle_get_current_user(user.id)
