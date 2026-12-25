from unittest.mock import ANY, Mock, patch

import jwt
import pytest
from jwt.exceptions import InvalidTokenError
from luml.handlers.auth import AuthHandler
from luml.infra.exceptions import AuthError
from luml.schemas.user import User

from tests.support.mocks import CollaboratorMocks


def _unverified(user: User) -> User:
    return user.model_copy(update={"email_verified": False})


class TestAuthEmailFlows:
    def test_generate_password_reset_token_binds_id_and_credentials(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        monkeypatch: pytest.MonkeyPatch,
        user: User,
    ) -> None:
        create_token = Mock(return_value="test_token")
        monkeypatch.setattr(mocks.handler, "_create_token", create_token)

        actual = mocks.handler._generate_password_reset_token(user)

        assert actual == "test_token"
        create_token.assert_called_once_with(
            data={
                "sub": str(user.id),
                "type": "password_reset",
                "fp": mocks.handler._credentials_fingerprint(user),
                "jti": ANY,
            },
            expires_delta=AuthHandler.password_reset_token_expire,
        )

    def test_email_confirmation_token_names_the_account_by_id(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        payload = jwt.decode(
            mocks.handler._generate_email_confirmation_token(user),
            mocks.handler.secret_key,
            algorithms=[mocks.handler.algorithm],
        )

        assert (payload["sub"], payload["type"]) == (
            str(user.id),
            "email_confirmation",
        )
        assert user.email not in str(payload)

    async def test_send_password_reset_email_sends_reset_link(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        monkeypatch: pytest.MonkeyPatch,
        user: User,
    ) -> None:
        token = "token"
        link = f"https://example.com/reset?token=${token}"
        generate_password_reset_token = Mock(return_value=token)
        get_password_reset_link = Mock(return_value=link)
        monkeypatch.setattr(
            mocks.handler,
            "_generate_password_reset_token",
            generate_password_reset_token,
        )
        monkeypatch.setattr(
            mocks.handler, "_get_password_reset_link", get_password_reset_link
        )
        mocks.user_repository.get_user.return_value = user

        await mocks.handler.send_password_reset_email(user.email)

        mocks.user_repository.get_user.assert_awaited_once_with(user.email)
        generate_password_reset_token.assert_called_once_with(user)
        get_password_reset_link.assert_called_once_with(token)
        mocks.emails_handler.send_password_reset_email.assert_awaited_once_with(
            user.email, link, user.full_name
        )

    async def test_send_password_reset_email_does_nothing_when_user_not_found(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        mocks.user_repository.get_user.return_value = None

        await mocks.handler.send_password_reset_email(user.email)

        mocks.user_repository.get_user.assert_awaited_once_with(user.email)
        mocks.emails_handler.send_password_reset_email.assert_not_awaited()

    def test_get_password_reset_link_points_to_the_app(
        self, mocks: CollaboratorMocks[AuthHandler]
    ) -> None:
        with patch("luml.handlers.auth.config.APP_URL", "https://app.example.com"):
            actual = mocks.handler._get_password_reset_link("token")

        assert actual == "https://app.example.com/change-password?token=token"

    def test_get_email_confirmation_link_points_to_the_api(
        self, mocks: CollaboratorMocks[AuthHandler]
    ) -> None:
        with patch("luml.handlers.auth.config.API_URL", "https://api.example.com"):
            actual = mocks.handler._get_email_confirmation_link("token")

        assert actual == (
            "https://api.example.com/v1/auth/confirm-email?confirmation_token=token"
        )

    async def test_handle_email_confirmation_marks_email_verified(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        unverified = _unverified(user)
        mocks.user_repository.get_user_by_id.return_value = unverified

        await mocks.handler.handle_email_confirmation(
            mocks.handler._generate_email_confirmation_token(unverified)
        )

        mocks.user_repository.get_user_by_id.assert_awaited_once_with(user.id)
        mocks.user_repository.update_user_by_id.assert_awaited_once_with(
            user.id, {"email_verified": True}
        )

    async def test_handle_email_confirmation_does_not_update_when_already_verified(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        mocks.user_repository.get_user_by_id.return_value = user.model_copy(
            update={"email_verified": True}
        )

        await mocks.handler.handle_email_confirmation(
            mocks.handler._generate_email_confirmation_token(user)
        )

        mocks.user_repository.update_user_by_id.assert_not_awaited()

    async def test_handle_email_confirmation_raises_when_user_not_found(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        mocks.user_repository.get_user_by_id.return_value = None

        with pytest.raises(AuthError) as error:
            await mocks.handler.handle_email_confirmation(
                mocks.handler._generate_email_confirmation_token(user)
            )

        assert error.value.status_code == 400
        assert error.value.message == (
            "This confirmation link is no longer valid. Please sign up again."
        )
        mocks.user_repository.update_user_by_id.assert_not_awaited()

    async def test_handle_email_confirmation_raises_when_signup_is_deleted_meanwhile(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        unverified = _unverified(user)
        mocks.user_repository.get_user_by_id.return_value = unverified
        mocks.user_repository.update_user_by_id.return_value = False

        with pytest.raises(AuthError) as error:
            await mocks.handler.handle_email_confirmation(
                mocks.handler._generate_email_confirmation_token(unverified)
            )

        assert error.value.status_code == 400
        assert error.value.message == (
            "This confirmation link is no longer valid. Please sign up again."
        )

    async def test_handle_email_confirmation_raises_when_token_invalid(
        self, mocks: CollaboratorMocks[AuthHandler]
    ) -> None:
        with patch("luml.handlers.auth.jwt.decode") as mock_jwt_decode:
            mock_jwt_decode.side_effect = InvalidTokenError()

            with pytest.raises(AuthError, match="Invalid token") as error:
                await mocks.handler.handle_email_confirmation("token")

        assert error.value.status_code == 400

    @pytest.mark.parametrize(
        "purpose", ["access", "refresh", "password_reset", "legacy_typeless"]
    )
    async def test_handle_email_confirmation_rejects_other_token_purposes(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        purpose: str,
        tokens_by_purpose: dict[str, str],
    ) -> None:
        with pytest.raises(AuthError, match="Invalid token") as error:
            await mocks.handler.handle_email_confirmation(tokens_by_purpose[purpose])

        assert error.value.status_code == 400
        mocks.user_repository.update_user_by_id.assert_not_awaited()

    @pytest.mark.parametrize("created_before", [True, False])
    async def test_legacy_confirmation_link_works_only_for_an_older_account(
        self, mocks: CollaboratorMocks[AuthHandler], user: User, created_before: bool
    ) -> None:
        unverified = _unverified(user)
        legacy = mocks.handler._create_token(
            {"sub": unverified.email, "type": "email_confirmation"},
            AuthHandler.email_confirmation_token_expire,
        )
        mocks.user_repository.get_user_created_before.return_value = (
            unverified if created_before else None
        )

        if created_before:
            await mocks.handler.handle_email_confirmation(legacy)
            mocks.user_repository.update_user_by_id.assert_awaited_once_with(
                user.id, {"email_verified": True}
            )
        else:
            with pytest.raises(AuthError, match="no longer valid"):
                await mocks.handler.handle_email_confirmation(legacy)
            mocks.user_repository.update_user_by_id.assert_not_awaited()
        mocks.user_repository.get_user_created_before.assert_awaited_once_with(
            unverified.email, ANY
        )

    async def test_handle_reset_password_stores_new_password_hash(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        monkeypatch: pytest.MonkeyPatch,
        user: User,
    ) -> None:
        get_password_hash = Mock(return_value="argon_hash")
        monkeypatch.setattr(mocks.handler, "_get_password_hash", get_password_hash)
        mocks.user_repository.get_user_by_id.return_value = user
        token = mocks.handler._generate_password_reset_token(user)

        await mocks.handler.handle_reset_password(token, "new_pass")

        get_password_hash.assert_called_once_with("new_pass")
        mocks.user_repository.update_password.assert_awaited_once_with(
            user.id, "argon_hash", reset_token=(token, ANY)
        )

    @pytest.mark.parametrize(
        "change",
        [None, {"hashed_password": "replacement-hash"}, {"email": "new@example.com"}],
        ids=["missing-user", "password-changed", "email-changed"],
    )
    async def test_handle_reset_password_rejects_link_that_no_longer_matches(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        user: User,
        change: dict[str, str] | None,
    ) -> None:
        token = mocks.handler._generate_password_reset_token(user)
        mocks.user_repository.get_user_by_id.return_value = (
            None if change is None else user.model_copy(update=change)
        )

        with pytest.raises(AuthError, match="Invalid token") as error:
            await mocks.handler.handle_reset_password(token, "new_pass")

        assert error.value.status_code == 400
        mocks.user_repository.update_password.assert_not_awaited()

    async def test_handle_reset_password_raises_when_token_invalid(
        self, mocks: CollaboratorMocks[AuthHandler]
    ) -> None:
        with patch("luml.handlers.auth.jwt.decode") as mock_jwt_decode:
            mock_jwt_decode.side_effect = InvalidTokenError()

            with pytest.raises(AuthError, match="Invalid token") as exc:
                await mocks.handler.handle_reset_password("token", "new_pass")

        assert exc.value.status_code == 400

    @pytest.mark.parametrize(
        "purpose", ["access", "refresh", "email_confirmation", "legacy_typeless"]
    )
    async def test_handle_reset_password_rejects_other_token_purposes(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        purpose: str,
        tokens_by_purpose: dict[str, str],
    ) -> None:
        with pytest.raises(AuthError, match="Invalid token") as error:
            await mocks.handler.handle_reset_password(
                tokens_by_purpose[purpose], "new_pass"
            )

        assert error.value.status_code == 400
        mocks.user_repository.update_password.assert_not_awaited()

    @pytest.mark.parametrize("created_before", [True, False])
    async def test_legacy_reset_link_works_only_for_an_older_account(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        monkeypatch: pytest.MonkeyPatch,
        user: User,
        created_before: bool,
    ) -> None:
        monkeypatch.setattr(
            mocks.handler, "_get_password_hash", Mock(return_value="argon_hash")
        )
        legacy = mocks.handler._create_token(
            {"sub": user.email, "type": "password_reset", "jti": "legacy"},
            AuthHandler.password_reset_token_expire,
        )
        mocks.user_repository.get_user_created_before.return_value = (
            user if created_before else None
        )

        if created_before:
            await mocks.handler.handle_reset_password(legacy, "new_pass")
            mocks.user_repository.update_password.assert_awaited_once_with(
                user.id, "argon_hash", reset_token=(legacy, ANY)
            )
        else:
            with pytest.raises(AuthError, match="Invalid token"):
                await mocks.handler.handle_reset_password(legacy, "new_pass")
            mocks.user_repository.update_password.assert_not_awaited()

    def test_password_reset_tokens_are_unique_even_within_same_second(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        with patch("luml.handlers.auth.time", return_value=1_800_000_000):
            first = mocks.handler._generate_password_reset_token(user)
            second = mocks.handler._generate_password_reset_token(user)

        assert first != second

    async def test_used_reset_token_does_not_update_password(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        mocks.user_repository.get_user_by_id.return_value = user
        mocks.user_repository.update_password.return_value = False
        token = mocks.handler._generate_password_reset_token(user)

        with pytest.raises(AuthError, match="revoked"):
            await mocks.handler.handle_reset_password(token, "new-password")
