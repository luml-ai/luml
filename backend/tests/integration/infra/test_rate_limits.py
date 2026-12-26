import asyncio
import logging
import time
from uuid import uuid7

import pytest
from fastapi import HTTPException
from luml.infra.rate_limits import (
    Count,
    RateLimiter,
    RateLimitStatus,
    caller_rate_limits,
)
from luml.settings import RateLimit
from redis.asyncio import Redis

from tests.support.rate_limits import set_limits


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


async def stored_keys(redis_client: Redis) -> list[bytes]:
    return [key async for key in redis_client.scan_iter(f"{RateLimiter.key_prefix}*")]


def limiter_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [
        record for record in caplog.records if record.name == "luml.infra.rate_limits"
    ]


class TestRateLimiter:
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

    async def test_counters_are_independent_and_refused_attempts_count(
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
            (2, 0),
            (2, 0),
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
