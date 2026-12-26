from collections.abc import Generator
from contextlib import contextmanager
from time import time
from unittest.mock import AsyncMock, Mock, patch

import jwt
import pytest
from luml.clients.oauth_providers import OAuthGoogleProvider, OAuthMicrosoftProvider
from luml.handlers.auth import AuthHandler
from luml.infra.exceptions import ApplicationError, AuthError, NotFoundError
from luml.schemas.auth import OAuthLogin, OAuthSignupPending, Token, UserInfo
from luml.schemas.terms import TermsAcceptanceMethod, TermsOut
from luml.schemas.user import (
    AuthProvider,
    CreateUser,
    CreateUserIn,
    CurrentUserOut,
    UpdateUser,
    User,
)
from luml.settings import config
from sqlalchemy.exc import IntegrityError

from tests.support.mocks import CollaboratorMocks
from tests.unit.handlers.auth.conftest import ALGORITHM, SECRET_KEY

VERSION = "2026-12-06"
TERMS_URL = "https://example.com/terms"
PRIVACY_POLICY_URL = "https://example.com/privacy"
PHOTO_URL = "https://example.com/photo.jpg"
SIGNUP_AUDIENCE = "luml-user-oauth-signup"


@pytest.fixture
def terms(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "TERMS_VERSION", VERSION)
    monkeypatch.setattr(config, "TERMS_URL", TERMS_URL)
    monkeypatch.setattr(config, "PRIVACY_POLICY_URL", PRIVACY_POLICY_URL)


@contextmanager
def _google_identity(email: str) -> Generator[None]:
    with (
        patch.object(
            OAuthGoogleProvider,
            "exchange_code_for_token",
            new=AsyncMock(return_value="access_token"),
        ),
        patch.object(
            OAuthGoogleProvider,
            "get_user_info",
            new=AsyncMock(
                return_value=UserInfo(
                    email=email,
                    full_name="Test User",
                    photo_url=PHOTO_URL,
                    email_verified=True,
                )
            ),
        ),
    ):
        yield


def _signup_token(user: User, **changes: object) -> str:
    payload = {
        "type": "oauth_signup",
        "aud": SIGNUP_AUDIENCE,
        "provider": "google",
        "email": user.email,
        "full_name": "Test User",
        "photo": PHOTO_URL,
        "exp": int(time()) + 900,
        **changes,
    }
    return jwt.encode(
        {claim: value for claim, value in payload.items() if value is not None},
        SECRET_KEY,
        algorithm=ALGORITHM,
    )


class TestAuthTerms:
    def test_terms_are_absent_until_set_up(self) -> None:
        assert AuthHandler.terms() is None

    @pytest.mark.usefixtures("terms")
    def test_terms_name_the_version_and_documents(self) -> None:
        assert AuthHandler.terms() == TermsOut(
            version=VERSION,
            terms_url=TERMS_URL,
            privacy_policy_url=PRIVACY_POLICY_URL,
        )

    @pytest.mark.usefixtures("terms")
    async def test_signup_records_the_accepted_current_version(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        monkeypatch: pytest.MonkeyPatch,
        new_user_in: CreateUserIn,
        new_user: CreateUser,
        user: User,
    ) -> None:
        monkeypatch.setattr(
            mocks.handler,
            "_get_password_hash",
            Mock(return_value=new_user.hashed_password),
        )
        mocks.user_repository.get_user.return_value = None
        mocks.user_repository.create_user.return_value = user
        new_user_in.terms_version = VERSION

        await mocks.handler.handle_signup(new_user_in)

        mocks.user_repository.create_user.assert_awaited_once_with(
            create_user=new_user, accepted_terms_version=VERSION
        )

    @pytest.mark.usefixtures("terms")
    @pytest.mark.parametrize(
        ("accepted_version", "status_code"), [(None, 400), ("2026-01-01", 409)]
    )
    async def test_signup_without_the_current_version_is_refused_before_any_lookup(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        new_user_in: CreateUserIn,
        accepted_version: str | None,
        status_code: int,
    ) -> None:
        new_user_in.terms_version = accepted_version

        with pytest.raises(ApplicationError, match="Terms of Service") as error:
            await mocks.handler.handle_signup(new_user_in)

        assert error.value.status_code == status_code
        mocks.user_repository.get_user.assert_not_awaited()
        mocks.user_repository.create_user.assert_not_awaited()
        mocks.emails_handler.send_activation_email.assert_not_awaited()

    @pytest.mark.usefixtures("terms")
    async def test_repeated_signup_of_an_unconfirmed_account_records_the_acceptance(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        monkeypatch: pytest.MonkeyPatch,
        new_user_in: CreateUserIn,
        user: User,
    ) -> None:
        unconfirmed = user.model_copy(update={"email_verified": False})
        monkeypatch.setattr(mocks.handler, "_verify_password", Mock(return_value=True))
        mocks.user_repository.get_user.return_value = unconfirmed
        new_user_in.terms_version = VERSION

        await mocks.handler.handle_signup(new_user_in)

        mocks.user_repository.accept_terms.assert_awaited_once_with(
            unconfirmed.id, VERSION, TermsAcceptanceMethod.SIGNUP
        )
        mocks.user_repository.create_user.assert_not_awaited()
        mocks.emails_handler.send_activation_email.assert_awaited_once()

    @pytest.mark.usefixtures("terms")
    async def test_repeated_signup_of_another_persons_account_records_nothing(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        new_user_in: CreateUserIn,
        user: User,
    ) -> None:
        mocks.user_repository.get_user.return_value = user
        new_user_in.terms_version = VERSION

        await mocks.handler.handle_signup(new_user_in)

        mocks.user_repository.accept_terms.assert_not_awaited()
        mocks.user_repository.create_user.assert_not_awaited()

    @pytest.mark.usefixtures("terms")
    async def test_repeated_signup_with_a_wrong_password_records_nothing(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        new_user_in: CreateUserIn,
        user: User,
    ) -> None:
        mocks.user_repository.get_user.return_value = user.model_copy(
            update={"email_verified": False}
        )
        new_user_in.password = "different-password"
        new_user_in.terms_version = VERSION

        await mocks.handler.handle_signup(new_user_in)

        mocks.user_repository.accept_terms.assert_not_awaited()
        mocks.emails_handler.send_activation_email.assert_not_awaited()

    async def test_signup_records_nothing_when_terms_are_not_set_up(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        monkeypatch: pytest.MonkeyPatch,
        new_user_in: CreateUserIn,
        new_user: CreateUser,
        user: User,
    ) -> None:
        monkeypatch.setattr(
            mocks.handler,
            "_get_password_hash",
            Mock(return_value=new_user.hashed_password),
        )
        mocks.user_repository.get_user.return_value = None
        mocks.user_repository.create_user.return_value = user
        new_user_in.terms_version = VERSION

        await mocks.handler.handle_signup(new_user_in)

        mocks.user_repository.create_user.assert_awaited_once_with(
            create_user=new_user, accepted_terms_version=None
        )

    @pytest.mark.usefixtures("terms")
    async def test_oauth_identity_without_an_account_gets_a_pending_signup(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        monkeypatch: pytest.MonkeyPatch,
        user: User,
    ) -> None:
        create_tokens = Mock()
        monkeypatch.setattr(mocks.handler, "_create_tokens", create_tokens)
        mocks.user_repository.get_user.return_value = None
        issued = int(time())

        with _google_identity(user.email):
            pending = await mocks.handler.handle_oauth("code")

        assert isinstance(pending, OAuthSignupPending)
        assert pending.email == user.email
        claims = jwt.decode(
            pending.signup_token,
            SECRET_KEY,
            algorithms=[ALGORITHM],
            audience=SIGNUP_AUDIENCE,
        )
        expires = claims.pop("exp")
        assert 0 <= expires - issued - 900 <= 5
        assert claims == {
            "type": "oauth_signup",
            "aud": SIGNUP_AUDIENCE,
            "provider": "google",
            "email": user.email,
            "full_name": "Test User",
            "photo": PHOTO_URL,
        }
        mocks.user_repository.create_user.assert_not_awaited()
        mocks.user_repository.accept_terms.assert_not_awaited()
        create_tokens.assert_not_called()

    @pytest.mark.usefixtures("terms")
    async def test_pending_signup_token_opens_no_session(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        mocks.user_repository.get_user.return_value = None
        with _google_identity(user.email):
            pending = await mocks.handler.handle_oauth("code")
        assert isinstance(pending, OAuthSignupPending)

        with pytest.raises(AuthError):
            mocks.handler._verify_token(pending.signup_token)
        with pytest.raises(AuthError):
            await mocks.handler.handle_refresh_token(pending.signup_token)

    async def test_oauth_identity_without_an_account_signs_up_when_terms_are_not_set_up(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        monkeypatch: pytest.MonkeyPatch,
        tokens: Token,
        user: User,
    ) -> None:
        monkeypatch.setattr(mocks.handler, "_create_tokens", Mock(return_value=tokens))
        mocks.user_repository.get_user.return_value = None
        mocks.user_repository.create_user.return_value = user

        with _google_identity(user.email):
            login = await mocks.handler.handle_oauth("code")

        assert login == OAuthLogin(token=tokens, user_id=user.id)
        mocks.user_repository.create_user.assert_awaited_once_with(
            CreateUser(
                email=user.email,
                full_name="Test User",
                photo=PHOTO_URL,
                email_verified=True,
                auth_method=AuthProvider.GOOGLE,
                hashed_password=None,
            )
        )

    @pytest.mark.usefixtures("terms")
    async def test_oauth_signin_of_an_existing_account_needs_no_pending_signup(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        monkeypatch: pytest.MonkeyPatch,
        tokens: Token,
        user: User,
    ) -> None:
        monkeypatch.setattr(mocks.handler, "_create_tokens", Mock(return_value=tokens))
        mocks.user_repository.get_user.return_value = user

        with _google_identity(user.email):
            login = await mocks.handler.handle_oauth("code")

        assert login == OAuthLogin(token=tokens, user_id=user.id)
        mocks.user_repository.create_user.assert_not_awaited()
        mocks.user_repository.accept_terms.assert_not_awaited()

    @pytest.mark.usefixtures("terms")
    async def test_oauth_takeover_of_an_unconfirmed_signup_discards_its_acceptances(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        monkeypatch: pytest.MonkeyPatch,
        tokens: Token,
        user: User,
    ) -> None:
        unconfirmed = user.model_copy(update={"email_verified": False})
        monkeypatch.setattr(mocks.handler, "_create_tokens", Mock(return_value=tokens))
        mocks.user_repository.get_user.return_value = unconfirmed

        with _google_identity(user.email):
            login = await mocks.handler.handle_oauth("code")

        assert login == OAuthLogin(token=tokens, user_id=user.id)
        mocks.user_repository.update_user.assert_awaited_once_with(
            UpdateUser(
                email=user.email, auth_method=AuthProvider.GOOGLE, photo=PHOTO_URL
            ),
            discard_unconfirmed_signup_acceptances=True,
        )
        mocks.user_repository.accept_terms.assert_not_awaited()

    @pytest.mark.usefixtures("terms")
    @pytest.mark.parametrize(
        ("auth_method", "email_verified"),
        [
            (AuthProvider.EMAIL, True),
            (AuthProvider.GOOGLE, False),
            (AuthProvider.GOOGLE, True),
            (AuthProvider.MICROSOFT, False),
        ],
    )
    async def test_oauth_signin_leaves_the_takeover_decision_to_the_repository(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        monkeypatch: pytest.MonkeyPatch,
        tokens: Token,
        user: User,
        auth_method: AuthProvider,
        email_verified: bool,
    ) -> None:
        monkeypatch.setattr(mocks.handler, "_create_tokens", Mock(return_value=tokens))
        mocks.user_repository.get_user.return_value = user.model_copy(
            update={"auth_method": auth_method, "email_verified": email_verified}
        )

        with _google_identity(user.email):
            await mocks.handler.handle_oauth("code")

        update = mocks.user_repository.update_user.await_args
        assert update.kwargs == {"discard_unconfirmed_signup_acceptances": True}

    @pytest.mark.usefixtures("terms")
    async def test_pending_signup_creates_the_account_once_the_terms_are_accepted(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        monkeypatch: pytest.MonkeyPatch,
        tokens: Token,
        user: User,
    ) -> None:
        create_tokens = Mock(return_value=tokens)
        monkeypatch.setattr(mocks.handler, "_create_tokens", create_tokens)
        mocks.user_repository.create_user.return_value = user

        login = await mocks.handler.handle_oauth_signup(_signup_token(user), VERSION)

        assert login == OAuthLogin(token=tokens, user_id=user.id)
        mocks.user_repository.create_user.assert_awaited_once_with(
            CreateUser(
                email=user.email,
                full_name="Test User",
                photo=PHOTO_URL,
                email_verified=True,
                auth_method=AuthProvider.GOOGLE,
                hashed_password=None,
            ),
            accepted_terms_version=VERSION,
        )
        create_tokens.assert_called_once_with(user)

    @pytest.mark.usefixtures("terms")
    @pytest.mark.parametrize(
        "changes",
        [
            {"exp": int(time()) - 1},
            {"exp": None},
            {"type": "oauth_state"},
            {"aud": "luml-user-oauth"},
            {"aud": None},
            {"provider": "microsoft"},
            {"email": None},
            {"email": "not-an-email"},
        ],
    )
    async def test_pending_signup_refuses_a_token_it_did_not_issue_for_this_step(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        user: User,
        changes: dict[str, object],
    ) -> None:
        with pytest.raises(AuthError, match="sign-up session") as error:
            await mocks.handler.handle_oauth_signup(
                _signup_token(user, **changes), VERSION
            )

        assert error.value.status_code == 400
        mocks.user_repository.create_user.assert_not_awaited()

    @pytest.mark.usefixtures("terms")
    async def test_pending_signup_refuses_tokens_of_other_purposes(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        tokens_by_purpose: dict[str, str],
    ) -> None:
        for token in [*tokens_by_purpose.values(), "not-a-token"]:
            with pytest.raises(AuthError, match="sign-up session"):
                await mocks.handler.handle_oauth_signup(token, VERSION)

        mocks.user_repository.create_user.assert_not_awaited()

    @pytest.mark.usefixtures("terms")
    async def test_pending_signup_of_one_provider_cannot_finish_with_another(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        mocks.handler.oauth_provider = OAuthMicrosoftProvider

        with pytest.raises(AuthError, match="sign-up session"):
            await mocks.handler.handle_oauth_signup(_signup_token(user), VERSION)

        mocks.user_repository.create_user.assert_not_awaited()

    @pytest.mark.usefixtures("terms")
    async def test_pending_signup_with_another_terms_version_is_a_conflict(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        with pytest.raises(ApplicationError, match="have changed") as error:
            await mocks.handler.handle_oauth_signup(_signup_token(user), "2026-01-01")

        assert error.value.status_code == 409
        mocks.user_repository.create_user.assert_not_awaited()

    @pytest.mark.usefixtures("terms")
    async def test_pending_signup_is_a_conflict_once_the_account_exists(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        monkeypatch: pytest.MonkeyPatch,
        user: User,
    ) -> None:
        create_tokens = Mock()
        monkeypatch.setattr(mocks.handler, "_create_tokens", create_tokens)
        mocks.user_repository.create_user.side_effect = IntegrityError(
            None, None, Exception('unique constraint "users_email_key"')
        )

        with pytest.raises(ApplicationError, match="already exists") as error:
            await mocks.handler.handle_oauth_signup(_signup_token(user), VERSION)

        assert error.value.status_code == 409
        create_tokens.assert_not_called()

    async def test_pending_signup_records_nothing_when_terms_are_no_longer_set_up(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        monkeypatch: pytest.MonkeyPatch,
        tokens: Token,
        user: User,
    ) -> None:
        monkeypatch.setattr(mocks.handler, "_create_tokens", Mock(return_value=tokens))
        mocks.user_repository.create_user.return_value = user

        await mocks.handler.handle_oauth_signup(_signup_token(user), VERSION)

        create_user = mocks.user_repository.create_user
        create_user.assert_awaited_once()
        assert create_user.await_args.kwargs == {"accepted_terms_version": None}

    @pytest.mark.usefixtures("terms")
    @pytest.mark.parametrize("accepted", [True, False])
    async def test_profile_asks_for_acceptance_of_the_current_version(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        current_user_out: CurrentUserOut,
        accepted: bool,
    ) -> None:
        mocks.user_repository.get_current_user_by_id.return_value = current_user_out
        mocks.user_repository.has_accepted_terms.return_value = accepted

        profile = await mocks.handler.handle_get_profile(current_user_out.id)

        assert profile.terms_acceptance_required is not accepted
        mocks.user_repository.has_accepted_terms.assert_awaited_once_with(
            current_user_out.id, VERSION
        )

    async def test_profile_asks_for_nothing_when_terms_are_not_set_up(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        current_user_out: CurrentUserOut,
    ) -> None:
        mocks.user_repository.get_current_user_by_id.return_value = current_user_out

        profile = await mocks.handler.handle_get_profile(current_user_out.id)

        assert profile.terms_acceptance_required is False
        mocks.user_repository.has_accepted_terms.assert_not_awaited()

    @pytest.mark.usefixtures("terms")
    async def test_accepting_the_current_version_records_a_prompt_acceptance(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        await mocks.handler.handle_accept_terms(user.id, VERSION)

        mocks.user_repository.accept_terms.assert_awaited_once_with(
            user.id, VERSION, TermsAcceptanceMethod.PROMPT
        )

    @pytest.mark.usefixtures("terms")
    async def test_accepting_another_version_is_a_conflict(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        with pytest.raises(ApplicationError) as error:
            await mocks.handler.handle_accept_terms(user.id, "2026-01-01")

        assert error.value.status_code == 409
        mocks.user_repository.accept_terms.assert_not_awaited()

    async def test_accepting_is_not_found_when_terms_are_not_set_up(
        self, mocks: CollaboratorMocks[AuthHandler], user: User
    ) -> None:
        with pytest.raises(NotFoundError):
            await mocks.handler.handle_accept_terms(user.id, VERSION)

        mocks.user_repository.accept_terms.assert_not_awaited()
