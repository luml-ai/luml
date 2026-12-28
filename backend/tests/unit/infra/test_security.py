from unittest.mock import AsyncMock, Mock, patch

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from luml.handlers.auth import AuthHandler
from luml.infra.dependencies import UserAuthentication
from luml.infra.security import JWTAuthenticationBackend, UnknownKeys
from luml.schemas.user import AuthProvider, CurrentUserOut, User, UserOut
from luml.settings import config
from starlette.middleware.authentication import AuthenticationMiddleware

from tests.support.ids import USER_ID

EMAIL = "caller@example.com"
CALLER = User(id=USER_ID, email=EMAIL, auth_method=AuthProvider.EMAIL)


@pytest.fixture
def bearer_tokens() -> dict[str, str]:
    token_minter = AuthHandler(secret_key=config.AUTH_SECRET_KEY)
    tokens = token_minter._create_tokens(CALLER)
    assert tokens.refresh_token

    return {
        "access": tokens.access_token,
        "refresh": tokens.refresh_token,
        "email_confirmation": token_minter._generate_email_confirmation_token(CALLER),
        "password_reset": token_minter._generate_password_reset_token(CALLER),
        "legacy_typeless": token_minter._create_token(
            data={"sub": str(USER_ID)}, expires_delta=3600
        ),
        "legacy_email_access": token_minter._create_token(
            data={"sub": EMAIL, "type": "access", "pwh": "fingerprint"},
            expires_delta=3600,
        ),
        "forged": AuthHandler(secret_key="another-secret-key-" * 2)
        ._create_tokens(CALLER)
        .access_token,
        "expired": token_minter._create_token(
            data={"sub": str(USER_ID), "type": "access", "fp": "fingerprint"},
            expires_delta=-60,
        ),
    }


def _client(scheme: str) -> TestClient:
    app = FastAPI()

    @app.get("/protected", dependencies=[Depends(UserAuthentication([scheme]))])
    async def protected() -> dict[str, str]:
        return {"detail": "ok"}

    app.add_middleware(AuthenticationMiddleware, backend=JWTAuthenticationBackend())
    return TestClient(app)


class TestJWTAuthenticationBackend:
    key_lookups = [
        pytest.param(
            "dfs_revoked",
            "api_key",
            "luml.handlers.api_keys.UserRepository.get_user_by_api_key_hash",
            id="api-key",
        ),
        pytest.param(
            "pair_revoked",
            "agent",
            "luml.handlers.agents.AgentRepository.active_id_for_key",
            id="pairing-key",
        ),
        pytest.param(
            "work_revoked",
            "agent_work",
            "luml.handlers.agents.AgentWorkRepository.token_holder",
            id="work-token",
        ),
        pytest.param(
            "dfssat_revoked",
            "satellite",
            "luml.handlers.satellites.SatelliteRepository.get_satellite_by_hash",
            id="satellite-key",
        ),
        pytest.param(
            "dfsrelay_revoked",
            "relay",
            "luml.handlers.relays.RelayRepository.get_relay_by_token_hash",
            id="relay-token",
        ),
    ]

    @pytest.mark.parametrize(
        "purpose",
        [
            "refresh",
            "email_confirmation",
            "password_reset",
            "legacy_typeless",
            "legacy_email_access",
        ],
    )
    def test_get_protected_returns_401_when_bearer_is_not_access_token(
        self, purpose: str, bearer_tokens: dict[str, str]
    ) -> None:
        with (
            patch(
                "luml.handlers.auth.TokenBlackListRepository.is_token_blacklisted",
                new_callable=AsyncMock,
                return_value=False,
            ),
            patch(
                "luml.handlers.auth.UserRepository.get_current_user_by_id",
                new_callable=AsyncMock,
            ) as get_current_user,
        ):
            response = _client("jwt").get(
                "/protected",
                headers={"Authorization": f"Bearer {bearer_tokens[purpose]}"},
            )

        assert response.status_code == 401
        get_current_user.assert_not_awaited()

    def test_get_protected_returns_200_when_bearer_is_access_token(
        self, bearer_tokens: dict[str, str], user: User
    ) -> None:
        current_user = CurrentUserOut(
            id=USER_ID,
            email=EMAIL,
            full_name="Caller",
            disabled=False,
            photo=None,
            has_api_key=False,
            auth_method=AuthProvider.EMAIL,
        )

        with (
            patch(
                "luml.handlers.auth.TokenBlackListRepository.is_token_blacklisted",
                new_callable=AsyncMock,
                return_value=False,
            ),
            patch(
                "luml.handlers.auth.UserRepository.get_current_user_by_id",
                new_callable=AsyncMock,
                return_value=current_user,
            ),
            patch(
                "luml.handlers.auth.UserRepository.get_user",
                new_callable=AsyncMock,
                return_value=user,
            ),
        ):
            response = _client("jwt").get(
                "/protected",
                headers={"Authorization": f"Bearer {bearer_tokens['access']}"},
            )

        assert response.status_code == 200

    @pytest.mark.parametrize(
        ("disabled", "expected_status"), [(True, 401), (False, 200)]
    )
    def test_get_protected_with_api_key_returns_401_only_when_user_disabled(
        self, disabled: bool, expected_status: int
    ) -> None:
        with patch(
            "luml.handlers.api_keys.UserRepository.get_user_by_api_key_hash",
            new_callable=AsyncMock,
            return_value=UserOut(
                id=USER_ID, email=EMAIL, disabled=disabled, has_api_key=True
            ),
        ):
            response = _client("api_key").get(
                "/protected", headers={"Authorization": "Bearer dfs_some-api-key"}
            )

        assert response.status_code == expected_status

    def test_get_protected_returns_401_when_password_fingerprint_is_stale(
        self, bearer_tokens: dict[str, str]
    ) -> None:
        current_user = CurrentUserOut(
            id=USER_ID,
            email=EMAIL,
            full_name="Caller",
            disabled=False,
            photo=None,
            has_api_key=False,
            auth_method=AuthProvider.EMAIL,
            hashed_password="replacement-hash",
        )

        with (
            patch(
                "luml.handlers.auth.TokenBlackListRepository.is_token_blacklisted",
                new_callable=AsyncMock,
                return_value=False,
            ),
            patch(
                "luml.handlers.auth.UserRepository.get_current_user_by_id",
                new_callable=AsyncMock,
                return_value=current_user,
            ) as get_current_user,
        ):
            response = _client("jwt").get(
                "/protected",
                headers={"Authorization": f"Bearer {bearer_tokens['access']}"},
            )

        assert response.status_code == 401
        get_current_user.assert_awaited_once()

    @pytest.mark.parametrize("purpose", ["forged", "expired"])
    def test_a_forged_or_expired_session_token_reads_nothing_from_the_database(
        self, purpose: str, bearer_tokens: dict[str, str]
    ) -> None:
        with (
            patch(
                "luml.handlers.auth.TokenBlackListRepository.is_token_blacklisted",
                new_callable=AsyncMock,
                return_value=False,
            ) as is_token_blacklisted,
            patch(
                "luml.handlers.auth.UserRepository.get_current_user_by_id",
                new_callable=AsyncMock,
            ) as get_current_user,
        ):
            response = _client("jwt").get(
                "/protected",
                headers={"Authorization": f"Bearer {bearer_tokens[purpose]}"},
            )

        assert response.status_code == 401
        is_token_blacklisted.assert_not_awaited()
        get_current_user.assert_not_awaited()

    @pytest.mark.parametrize(("key", "scheme", "lookup"), key_lookups)
    def test_an_unknown_key_is_looked_up_once_and_then_refused_without_a_lookup(
        self, key: str, scheme: str, lookup: str
    ) -> None:
        client = _client(scheme)

        with patch(lookup, new_callable=AsyncMock, return_value=None) as find:
            codes = [
                client.get(
                    "/protected", headers={"Authorization": f"Bearer {key}"}
                ).status_code
                for _ in range(100)
            ]

        assert codes == [401] * 100
        find.assert_awaited_once()

    def test_a_key_that_was_found_is_looked_up_on_every_request(self) -> None:
        client = _client("api_key")
        disabled = UserOut(id=USER_ID, email=EMAIL, disabled=True, has_api_key=True)

        with patch(
            "luml.handlers.api_keys.UserRepository.get_user_by_api_key_hash",
            new_callable=AsyncMock,
            return_value=disabled,
        ) as find:
            refused = [
                client.get(
                    "/protected", headers={"Authorization": "Bearer dfs_key"}
                ).status_code
                for _ in range(3)
            ]
            find.return_value = disabled.model_copy(update={"disabled": False})
            served = client.get(
                "/protected", headers={"Authorization": "Bearer dfs_key"}
            )

        assert refused == [401] * 3
        assert served.status_code == 200
        assert find.await_count == 4

    async def test_an_unknown_key_is_remembered_for_a_minute(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        now = 1_000.0
        monkeypatch.setattr("luml.infra.security.time", Mock(monotonic=lambda: now))
        unknown_keys = UnknownKeys()
        find = AsyncMock(return_value=None)

        await unknown_keys.lookup("dfs_mistyped", find)
        now += 59
        await unknown_keys.lookup("dfs_mistyped", find)
        lookups_within_the_minute = find.await_count
        now += 2
        await unknown_keys.lookup("dfs_mistyped", find)

        assert lookups_within_the_minute == 1
        assert find.await_count == 2

    async def test_a_full_memory_of_unknown_keys_forgets_the_oldest(self) -> None:
        unknown_keys = UnknownKeys()
        unknown_keys.size = 2
        find = AsyncMock(return_value=None)

        for key in ["dfs_1", "dfs_2", "dfs_3", "dfs_3", "dfs_2", "dfs_1"]:
            await unknown_keys.lookup(key, find)

        assert [call.args for call in find.await_args_list] == [
            ("dfs_1",),
            ("dfs_2",),
            ("dfs_3",),
            ("dfs_1",),
        ]

    async def test_the_memory_of_unknown_keys_holds_no_readable_key(self) -> None:
        unknown_keys = UnknownKeys()

        await unknown_keys.lookup("dfs_mistyped-key", AsyncMock(return_value=None))

        assert "mistyped-key" not in repr(vars(unknown_keys))
