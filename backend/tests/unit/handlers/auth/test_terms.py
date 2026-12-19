from unittest.mock import AsyncMock, Mock, patch

import pytest
from luml.clients.oauth_providers import OAuthGoogleProvider
from luml.handlers.auth import AuthHandler
from luml.infra.exceptions import ApplicationError, NotFoundError
from luml.schemas.auth import Token, UserInfo
from luml.schemas.terms import TermsAcceptanceMethod, TermsOut
from luml.schemas.user import CreateUser, CreateUserIn, CurrentUserOut, User
from luml.settings import config

from tests.support.mocks import CollaboratorMocks

VERSION = "2026-12-06"
TERMS_URL = "https://example.com/terms"
PRIVACY_POLICY_URL = "https://example.com/privacy"


@pytest.fixture
def terms(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(config, "TERMS_VERSION", VERSION)
    monkeypatch.setattr(config, "TERMS_URL", TERMS_URL)
    monkeypatch.setattr(config, "PRIVACY_POLICY_URL", PRIVACY_POLICY_URL)


async def _oauth_signup(
    mocks: CollaboratorMocks[AuthHandler], user: User, terms_version: str | None
) -> None:
    mocks.user_repository.get_user.return_value = None
    mocks.user_repository.create_user.return_value = user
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
                    email=user.email, full_name="Test User", email_verified=True
                )
            ),
        ),
    ):
        await mocks.handler.handle_oauth("code", terms_version)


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
    @pytest.mark.parametrize(
        ("shown_version", "recorded_version"),
        [(VERSION, VERSION), ("2026-01-01", None), (None, None)],
    )
    async def test_signup_records_only_the_current_version_the_client_showed(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        monkeypatch: pytest.MonkeyPatch,
        new_user_in: CreateUserIn,
        new_user: CreateUser,
        user: User,
        shown_version: str | None,
        recorded_version: str | None,
    ) -> None:
        monkeypatch.setattr(
            mocks.handler,
            "_get_password_hash",
            Mock(return_value=new_user.hashed_password),
        )
        mocks.user_repository.get_user.return_value = None
        mocks.user_repository.create_user.return_value = user
        new_user_in.terms_version = shown_version

        await mocks.handler.handle_signup(new_user_in)

        mocks.user_repository.create_user.assert_awaited_once_with(
            create_user=new_user, accepted_terms_version=recorded_version
        )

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
    @pytest.mark.parametrize(
        ("shown_version", "recorded_version"),
        [(VERSION, VERSION), ("2026-01-01", None), (None, None)],
    )
    async def test_oauth_signup_records_only_the_current_version_the_client_showed(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        monkeypatch: pytest.MonkeyPatch,
        tokens: Token,
        user: User,
        shown_version: str | None,
        recorded_version: str | None,
    ) -> None:
        monkeypatch.setattr(mocks.handler, "_create_tokens", Mock(return_value=tokens))

        await _oauth_signup(mocks, user, shown_version)

        create_user = mocks.user_repository.create_user
        create_user.assert_awaited_once()
        assert create_user.await_args.kwargs == {
            "accepted_terms_version": recorded_version
        }

    @pytest.mark.usefixtures("terms")
    async def test_oauth_signin_of_an_existing_account_records_nothing(
        self,
        mocks: CollaboratorMocks[AuthHandler],
        monkeypatch: pytest.MonkeyPatch,
        tokens: Token,
        user: User,
    ) -> None:
        monkeypatch.setattr(mocks.handler, "_create_tokens", Mock(return_value=tokens))
        mocks.user_repository.get_user.return_value = user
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
                        email=user.email, full_name="Test User", email_verified=True
                    )
                ),
            ),
        ):
            await mocks.handler.handle_oauth("code", VERSION)

        mocks.user_repository.create_user.assert_not_awaited()
        mocks.user_repository.accept_terms.assert_not_awaited()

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
