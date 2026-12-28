import asyncio
import logging
import time
from unittest.mock import AsyncMock, patch
from uuid import uuid7

import httpx2
import pytest
from fastapi import HTTPException
from luml.handlers.satellites import SatelliteHandler
from luml.infra.rate_limits import (
    Count,
    RateLimiter,
    RateLimitStatus,
    caller_rate_limits,
)
from luml.infra.security import JWTAuthenticationBackend
from luml.repositories.base import RepositoryBase
from luml.repositories.satellites import SatelliteRepository
from luml.schemas.satellite import SatelliteCreate
from luml.service import AppService
from luml.settings import RateLimit, RateLimits, config
from redis.asyncio import Redis
from sqlalchemy.exc import (
    DBAPIError,
    TimeoutError as PoolTimeoutError,
)
from sqlalchemy.ext.asyncio import AsyncSession

from tests.support.auth import API_KEY_USER, SIGNED_IN_USER, Principal
from tests.support.ids import USER_ID
from tests.support.rate_limits import set_limits, stored_keys
from tests.support.seeds import OrbitFixtureData


@pytest.fixture
def service() -> AppService:
    service = AppService()

    @service.get("/sender-check")
    async def sender_check() -> dict[str, bool]:
        return {"ok": True}

    return service


async def send(
    service: AppService, principal: Principal, times: int
) -> list[httpx2.Response]:
    with patch.object(
        JWTAuthenticationBackend, "authenticate", new=AsyncMock(return_value=principal)
    ):
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=service), base_url="http://test"
        ) as client:
            return [await client.get("/sender-check") for _ in range(times)]


async def admitted(limiter: RateLimiter, *counts: Count, fail: bool = False) -> bool:
    try:
        async with limiter.attempt(counts):
            if fail:
                raise ValueError
    except HTTPException as error:
        if error.status_code != 429:
            raise
        return False
    except ValueError:
        pass
    return True


def limiter_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [
        record for record in caplog.records if record.name == "luml.infra.rate_limits"
    ]


class TestRateLimiter:
    rate_limit_headers = (
        "X-RateLimit-Limit",
        "X-RateLimit-Remaining",
        "X-RateLimit-Reset",
    )

    async def test_concurrent_attempts_never_pass_more_than_the_limit(
        self, rate_limiter: RateLimiter, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        set_limits(
            monkeypatch,
            signin_per_email=RateLimit(value=5, window_seconds=60, mode="enforced"),
        )
        count = Count.per_email("signin_per_email", "user@example.com")

        async def refusal() -> HTTPException | None:
            try:
                async with rate_limiter.attempt([count]):
                    return None
            except HTTPException as error:
                return error

        results = await asyncio.gather(*(refusal() for _ in range(20)))

        refused = [error for error in results if error is not None]
        assert len(refused) == 15
        assert {(error.status_code, error.detail) for error in refused} == {
            (429, "Too many requests")
        }
        assert all(
            0 < int((error.headers or {})["Retry-After"]) <= 60 for error in refused
        )

    async def test_counters_are_independent(
        self, rate_limiter: RateLimiter, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        set_limits(
            monkeypatch,
            signin_failures_per_ip=RateLimit(
                value=2, window_seconds=60, mode="enforced"
            ),
            signin_per_email=RateLimit(value=1, window_seconds=60, mode="enforced"),
        )

        def ip(name: str) -> Count:
            return Count("signin_failures_per_ip", f"ip:{name}")

        def email(name: str) -> Count:
            return Count("signin_per_email", f"email:{name}")

        assert await admitted(rate_limiter, ip("one"), email("one"))
        assert not await admitted(rate_limiter, ip("two"), email("one"))
        assert await admitted(rate_limiter, ip("one"), email("two"))
        assert not await admitted(rate_limiter, ip("one"), email("three"))
        assert not await admitted(rate_limiter, ip("one"))
        assert await admitted(rate_limiter, Count("signup_per_ip", "ip:one"))

    async def test_a_request_refused_by_one_limit_counts_towards_none_of_them(
        self, rate_limiter: RateLimiter, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        set_limits(
            monkeypatch,
            invitation_per_organization=RateLimit(
                value=1, window_seconds=3600, mode="enforced"
            ),
            invitation_per_invitee=RateLimit(
                value=1, window_seconds=3600, mode="enforced"
            ),
        )

        def organization(name: str) -> Count:
            return Count("invitation_per_organization", f"organization:{name}")

        def invitee(name: str) -> Count:
            return Count("invitation_per_invitee", f"email:{name}")

        assert await admitted(rate_limiter, organization("one"), invitee("ann"))
        for name in ("bob", "eve"):
            assert not await admitted(rate_limiter, organization("one"), invitee(name))
        assert not await admitted(rate_limiter, organization("two"), invitee("ann"))

        assert await admitted(rate_limiter, organization("two"), invitee("bob"))
        assert await admitted(rate_limiter, organization("three"), invitee("eve"))

    async def test_sign_ins_refused_per_minute_use_up_no_failed_password_checks(
        self, rate_limiter: RateLimiter, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        set_limits(
            monkeypatch,
            signin_per_email=RateLimit(value=1, window_seconds=60, mode="enforced"),
            password_failures_per_email=RateLimit(
                value=2, window_seconds=3600, mode="enforced"
            ),
        )
        minute = Count.per_email("signin_per_email", "user@example.com")
        failures = Count.per_email(
            "password_failures_per_email", "user@example.com", failures_only=True
        )
        assert await admitted(rate_limiter, minute, failures, fail=True)
        for _ in range(5):
            assert not await admitted(rate_limiter, minute, failures, fail=True)

        await rate_limiter.clear([minute])

        assert await admitted(rate_limiter, minute, failures, fail=True)

    async def test_a_released_count_leaves_no_counter_so_a_failure_gets_a_full_window(
        self,
        rate_limiter: RateLimiter,
        redis_client: Redis,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        set_limits(
            monkeypatch,
            signin_failures_per_ip=RateLimit(
                value=5, window_seconds=2, mode="enforced"
            ),
        )
        count = Count("signin_failures_per_ip", "ip:one", failures_only=True)

        assert await admitted(rate_limiter, count)
        assert await stored_keys(redis_client) == []
        await asyncio.sleep(1.1)
        assert await admitted(rate_limiter, count, fail=True)

        (key,) = await stored_keys(redis_client)
        assert await redis_client.get(key) == b"1"
        assert 1500 < await redis_client.pttl(key) <= 2000

    @pytest.mark.parametrize(
        "error",
        [
            pytest.param(PoolTimeoutError("no free connection"), id="pool"),
            pytest.param(
                DBAPIError("SELECT 1", None, Exception("canceling statement")),
                id="statement",
            ),
        ],
    )
    async def test_an_attempt_ended_by_a_database_error_counts_as_no_failure(
        self,
        rate_limiter: RateLimiter,
        monkeypatch: pytest.MonkeyPatch,
        error: Exception,
    ) -> None:
        set_limits(
            monkeypatch,
            signin_failures_per_ip=RateLimit(
                value=1, window_seconds=60, mode="enforced"
            ),
        )
        count = Count("signin_failures_per_ip", "ip:one", failures_only=True)

        for _ in range(3):
            with pytest.raises(type(error)):
                async with rate_limiter.attempt([count]):
                    raise error

        assert await admitted(rate_limiter, count, fail=True)
        assert not await admitted(rate_limiter, count)

    async def test_counters_reset_with_their_window(
        self,
        rate_limiter: RateLimiter,
        redis_client: Redis,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        set_limits(
            monkeypatch,
            signin_per_email=RateLimit(value=1, window_seconds=1, mode="enforced"),
        )
        count = Count.per_email("signin_per_email", "user@example.com")

        assert await admitted(rate_limiter, count)
        assert not await admitted(rate_limiter, count)
        await asyncio.sleep(1.1)
        assert await admitted(rate_limiter, count)
        (key,) = await stored_keys(redis_client)
        assert 0 < await redis_client.pttl(key) <= 1000

    async def test_keys_never_contain_the_counted_address(
        self,
        rate_limiter: RateLimiter,
        redis_client: Redis,
    ) -> None:
        assert await admitted(
            rate_limiter, Count.per_email("signin_per_email", "user@example.com")
        )

        (key,) = await stored_keys(redis_client)
        assert b"example" not in key
        assert b"signin" not in key

    async def test_successful_attempts_release_their_failure_only_counts(
        self, rate_limiter: RateLimiter, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        set_limits(
            monkeypatch,
            signin_failures_per_ip=RateLimit(
                value=2, window_seconds=60, mode="enforced"
            ),
        )
        count = Count("signin_failures_per_ip", "ip:one", failures_only=True)

        for _ in range(5):
            assert await admitted(rate_limiter, count)
        assert await admitted(rate_limiter, count, fail=True)
        assert await admitted(rate_limiter, count)
        assert await admitted(rate_limiter, count, fail=True)
        assert not await admitted(rate_limiter, count)

    async def test_concurrent_failures_never_pass_more_than_a_failure_only_limit(
        self, rate_limiter: RateLimiter, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        set_limits(
            monkeypatch,
            signin_failures_per_ip=RateLimit(
                value=5, window_seconds=60, mode="enforced"
            ),
        )
        count = Count("signin_failures_per_ip", "ip:one", failures_only=True)
        checked = 0

        async def fail() -> None:
            nonlocal checked
            async with rate_limiter.attempt([count]):
                checked += 1
                await asyncio.sleep(0.05)
                raise ValueError

        results = await asyncio.gather(
            *(fail() for _ in range(30)), return_exceptions=True
        )

        assert checked == 5
        assert [type(result) for result in results].count(HTTPException) == 25

    async def test_a_release_after_the_window_leaves_no_counter_behind(
        self,
        rate_limiter: RateLimiter,
        redis_client: Redis,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        set_limits(
            monkeypatch,
            signin_failures_per_ip=RateLimit(
                value=1, window_seconds=1, mode="enforced"
            ),
        )
        count = Count("signin_failures_per_ip", "ip:one", failures_only=True)

        async with rate_limiter.attempt([count]):
            await asyncio.sleep(1.1)

        assert await stored_keys(redis_client) == []
        assert await admitted(rate_limiter, count, fail=True)
        assert not await admitted(rate_limiter, count)

    async def test_clearing_a_counter_starts_its_window_again(
        self, rate_limiter: RateLimiter, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        set_limits(
            monkeypatch,
            password_failures_per_email=RateLimit(
                value=2, window_seconds=3600, mode="enforced"
            ),
            signin_per_email=RateLimit(value=1, window_seconds=60, mode="enforced"),
        )
        failures = Count.per_email(
            "password_failures_per_email", "User@Example.com", failures_only=True
        )
        other = Count.per_email("signin_per_email", "user@example.com")
        assert await admitted(rate_limiter, failures, other, fail=True)
        assert await admitted(rate_limiter, failures, fail=True)
        assert not await admitted(rate_limiter, failures)

        await rate_limiter.clear(
            [Count.per_email("password_failures_per_email", " user@example.com ")]
        )

        assert await admitted(rate_limiter, failures, fail=True)
        assert await admitted(rate_limiter, failures, fail=True)
        assert not await admitted(rate_limiter, failures)
        assert not await admitted(rate_limiter, other)

    async def test_log_only_limits_let_requests_pass_and_warn_as_the_count_doubles(
        self,
        rate_limiter: RateLimiter,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        set_limits(
            monkeypatch,
            email_change_request_per_user=RateLimit(
                value=3, window_seconds=60, mode="log-only"
            ),
        )
        user_id = uuid7()
        statuses: list[RateLimitStatus] = []
        token = caller_rate_limits.set(statuses)
        try:
            with caplog.at_level(logging.WARNING, logger="luml.infra.rate_limits"):
                for _ in range(13):
                    assert await admitted(
                        rate_limiter,
                        Count.per_user("email_change_request_per_user", user_id),
                    )
        finally:
            caller_rate_limits.reset(token)

        records = limiter_records(caplog)
        assert [record.getMessage() for record in records] == [
            "Log-only rate limit exceeded"
        ] * 3
        assert [
            (
                getattr(record, "rate_limit.name"),
                getattr(record, "rate_limit.count"),
                getattr(record, "rate_limit.caller_id"),
            )
            for record in records
        ] == [
            ("email_change_request_per_user", count, str(user_id))
            for count in (4, 7, 13)
        ]
        assert statuses == []

    async def test_log_only_warnings_for_ip_and_email_limits_carry_no_id(
        self,
        rate_limiter: RateLimiter,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        set_limits(
            monkeypatch,
            signin_failures_per_ip=RateLimit(
                value=1, window_seconds=60, mode="log-only"
            ),
            signin_per_email=RateLimit(value=1, window_seconds=60, mode="log-only"),
        )
        counts = (
            Count("signin_failures_per_ip", "ip:203.0.113.7"),
            Count.per_email("signin_per_email", "user@example.com"),
        )

        with caplog.at_level(logging.WARNING, logger="luml.infra.rate_limits"):
            assert await admitted(rate_limiter, *counts)
            assert await admitted(rate_limiter, *counts)

        records = limiter_records(caplog)
        assert [getattr(record, "rate_limit.name") for record in records] == [
            "signin_failures_per_ip",
            "signin_per_email",
        ]
        for record in records:
            assert not hasattr(record, "rate_limit.caller_id")
            assert "203.0.113.7" not in str(record.__dict__)
            assert "example.com" not in str(record.__dict__)

    async def test_only_enforced_limits_counted_for_the_caller_report_their_status(
        self, rate_limiter: RateLimiter, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        set_limits(
            monkeypatch,
            email_change_request_per_user=RateLimit(
                value=2, window_seconds=3600, mode="enforced"
            ),
            signin_per_email=RateLimit(value=1, window_seconds=60, mode="enforced"),
            signup_per_email=RateLimit(value=1, window_seconds=60, mode="log-only"),
        )
        caller = Count.per_user("email_change_request_per_user", uuid7())
        statuses: list[RateLimitStatus] = []
        token = caller_rate_limits.set(statuses)
        try:
            for _ in range(3):
                await admitted(
                    rate_limiter,
                    caller,
                    Count("signin_per_email", "email:other"),
                    Count.per_user("signup_per_email", uuid7()),
                )
        finally:
            caller_rate_limits.reset(token)

        assert [(status.value, status.remaining) for status in statuses] == [
            (2, 1),
            (2, 1),
            (2, 1),
        ]
        assert all(0 < status.reset <= 3600 for status in statuses)

    async def test_an_unresponsive_redis_lets_requests_through_after_the_timeout(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        connections = 0

        async def accept(
            reader: asyncio.StreamReader, writer: asyncio.StreamWriter
        ) -> None:
            nonlocal connections
            connections += 1
            await reader.read()
            writer.close()

        server = await asyncio.start_server(accept, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        client = Redis(host="127.0.0.1", port=port)
        limiter = RateLimiter(client)
        count = Count.per_email("signin_per_email", "user@example.com")
        try:
            with caplog.at_level(logging.ERROR, logger="luml.infra.rate_limits"):
                started = time.monotonic()
                assert await admitted(limiter, count)
                assert time.monotonic() - started < 1
                assert await admitted(limiter, count)
        finally:
            await client.aclose()
            server.close()
            await server.wait_closed()

        assert connections == 1
        assert [record.getMessage() for record in limiter_records(caplog)] == [
            "Rate limiter is unavailable"
        ]

    async def test_a_script_over_the_log_only_api_key_limit_is_served_and_logged(
        self,
        service: AppService,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        set_limits(
            monkeypatch,
            api_key_requests_per_user=RateLimit(
                value=600, window_seconds=60, mode="log-only"
            ),
        )

        with caplog.at_level(logging.WARNING, logger="luml.infra.rate_limits"):
            responses = await send(service, API_KEY_USER, 1300)

        assert {response.status_code for response in responses} == {200}
        assert not [
            name
            for response in responses
            for name in self.rate_limit_headers
            if name in response.headers
        ]
        assert [
            (
                getattr(record, "rate_limit.name"),
                getattr(record, "rate_limit.count"),
                getattr(record, "rate_limit.caller_id"),
            )
            for record in limiter_records(caplog)
        ] == [
            ("api_key_requests_per_user", 601, str(USER_ID)),
            ("api_key_requests_per_user", 1201, str(USER_ID)),
        ]

    async def test_an_api_key_over_its_limit_does_not_block_the_web_app(
        self, service: AppService, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        enforced = RateLimit(value=5, window_seconds=60, mode="enforced")
        set_limits(
            monkeypatch,
            api_key_requests_per_user=enforced,
            browser_session_requests_per_user=enforced,
        )

        script = await send(service, API_KEY_USER, 6)
        web_app = await send(service, SIGNED_IN_USER, 5)

        assert [response.status_code for response in script] == [200] * 5 + [429]
        assert [response.status_code for response in web_app] == [200] * 5
        assert [response.headers["X-RateLimit-Remaining"] for response in web_app] == [
            "4",
            "3",
            "2",
            "1",
            "0",
        ]

    async def test_a_satellite_polling_for_a_minute_with_defaults_logs_no_warning(
        self,
        seeded_orbit: OrbitFixtureData,
        redis_client: Redis,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        engine = seeded_orbit.engine
        monkeypatch.setattr(
            RepositoryBase, "_get_session", lambda self: AsyncSession(engine)
        )
        monkeypatch.setattr(config, "RATE_LIMITS", RateLimits())
        await SatelliteRepository(engine).create_satellite(
            SatelliteCreate(
                orbit_id=seeded_orbit.orbit.id,
                name="poller",
                api_key_hash=SatelliteHandler()._get_key_hash("dfssat_poller"),
            )
        )
        capabilities = {"capabilities": {"deploy": {"version": 1}}}
        minute = [
            ("POST", "/satellites/v1/pair", capabilities),
            ("GET", "/satellites/v1/contract", None),
            ("GET", "/satellites/v1/deployments", None),
            ("GET", "/satellites/v1/tasks?status=running", None),
            *[("GET", "/satellites/v1/tasks?status=pending", None)] * 30,
            ("GET", "/satellites/v1/deployments", None),
        ]

        with caplog.at_level(logging.WARNING, logger="luml.infra.rate_limits"):
            async with httpx2.AsyncClient(
                transport=httpx2.ASGITransport(app=AppService()),
                base_url="http://test",
                headers={"Authorization": "Bearer dfssat_poller"},
            ) as client:
                codes = [
                    (await client.request(method, path, json=body)).status_code
                    for method, path, body in minute
                ]

        assert codes == [200] * len(minute)
        assert limiter_records(caplog) == []
        (key,) = await stored_keys(redis_client)
        assert await redis_client.get(key) == str(len(minute)).encode()
