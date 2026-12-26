import asyncio
import logging
import time
from collections.abc import Callable
from typing import Literal
from unittest.mock import AsyncMock, Mock
from uuid import uuid7

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient
from luml.infra.rate_limits import (
    Count,
    RateLimiter,
    RateLimitHeadersMiddleware,
    client_network,
)
from luml.settings import RateLimit, config
from redis.exceptions import RedisError


def limiter_with(script: AsyncMock) -> RateLimiter:
    return RateLimiter(Mock(register_script=Mock(return_value=script)))


def answering(*replies: tuple[int, int]) -> Callable[..., list[int]]:
    def reply(keys: list[str], args: list[int]) -> list[int]:
        return [value for hits, ttl in replies for value in (hits, ttl)]

    return reply


def connection(
    host: str | None = "198.51.100.1", headers: dict[str, str] | None = None
) -> Request:
    return Request(
        {
            "type": "http",
            "headers": [
                (name.lower().encode(), value.encode())
                for name, value in (headers or {}).items()
            ],
            "client": (host, 1234) if host is not None else None,
        }
    )


def limiter_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [
        record for record in caplog.records if record.name == "luml.infra.rate_limits"
    ]


class TestRateLimits:
    rate_limit_headers = (
        "X-RateLimit-Limit",
        "X-RateLimit-Remaining",
        "X-RateLimit-Reset",
    )

    @pytest.mark.parametrize(
        ("host", "network"),
        [
            ("198.51.100.7", "198.51.100.7"),
            ("2001:db8:1:2:3:4:5:6", "2001:db8:1:2::/64"),
            ("2001:DB8:1:2::1", "2001:db8:1:2::/64"),
            ("fe80::1%eth0", "fe80::/64"),
            ("::ffff:198.51.100.7", "198.51.100.7"),
            ("testclient", "testclient"),
            (None, "unknown"),
        ],
    )
    def test_clients_count_by_ipv4_address_or_ipv6_network(
        self, host: str | None, network: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(config, "CLIENT_IP_HEADER", None)

        assert client_network(connection(host)) == network

    @pytest.mark.parametrize(
        ("value", "network"),
        [
            ("203.0.113.7", "203.0.113.7"),
            (" 2001:DB8::1 ", "2001:db8::/64"),
            ("", "198.51.100.1"),
            ("not-an-ip", "198.51.100.1"),
            ("203.0.113.7, 192.0.2.1", "198.51.100.1"),
        ],
    )
    def test_client_ip_header_sets_the_address_or_falls_back_to_the_client(
        self, value: str, network: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(config, "CLIENT_IP_HEADER", "do-connecting-ip")

        request = connection(
            headers={"do-connecting-ip": value, "X-Forwarded-For": "192.0.2.9"}
        )

        assert client_network(request) == network

    def test_client_ip_header_is_ignored_when_not_configured(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(config, "CLIENT_IP_HEADER", None)

        request = connection(headers={"do-connecting-ip": "203.0.113.7"})

        assert client_network(request) == "198.51.100.1"

    def test_email_counts_ignore_case_and_surrounding_spaces(self) -> None:
        assert Count.per_email("signin_per_email", " User@Example.com ") == (
            Count.per_email("signin_per_email", "user@example.com")
        )

    async def test_a_log_only_limit_of_600_warns_at_requests_601_and_1201(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        monkeypatch.setattr(
            config,
            "RATE_LIMITS",
            config.RATE_LIMITS.model_copy(
                update={
                    "email_change_request_per_user": RateLimit(
                        value=600, window_seconds=60, mode="log-only"
                    )
                }
            ),
        )
        hits = iter(range(1, 1301))
        limiter = limiter_with(
            AsyncMock(side_effect=lambda keys, args: [next(hits), 60_000])
        )
        count = Count.per_user("email_change_request_per_user", uuid7())

        with caplog.at_level(logging.WARNING, logger="luml.infra.rate_limits"):
            for _ in range(1300):
                async with limiter.attempt([count]):
                    pass

        assert [
            getattr(record, "rate_limit.count") for record in limiter_records(caplog)
        ] == [601, 1201]

    @pytest.mark.parametrize("failure", ["error", "timeout"])
    async def test_redis_failures_let_requests_through_and_pause_the_limiter(
        self,
        failure: str,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        monkeypatch.setattr(config, "RATE_LIMIT_REDIS_TIMEOUT_SECONDS", 0.05)

        async def broken(keys: list[str], args: list[int]) -> list[int]:
            if failure == "timeout":
                await asyncio.sleep(1)
                return [1_000, 60_000]
            raise RedisError("secret detail")

        script = AsyncMock(side_effect=broken)
        limiter = limiter_with(script)
        count = Count.per_email("signin_per_email", "user@example.com")

        with caplog.at_level(logging.ERROR, logger="luml.infra.rate_limits"):
            for _ in range(3):
                async with limiter.attempt([count]):
                    pass

        assert script.await_count == 1
        (record,) = limiter_records(caplog)
        assert record.levelno == logging.ERROR
        assert record.getMessage() == "Rate limiter is unavailable"
        assert record.exc_info is not None

    async def test_failures_of_concurrent_requests_are_logged_once(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        monkeypatch.setattr(config, "RATE_LIMIT_REDIS_TIMEOUT_SECONDS", 0.05)

        async def slow(keys: list[str], args: list[int]) -> list[int]:
            await asyncio.sleep(1)
            return [1_000, 60_000]

        limiter = limiter_with(AsyncMock(side_effect=slow))
        count = Count.per_email("signin_per_email", "user@example.com")

        async def attempt() -> None:
            async with limiter.attempt([count]):
                pass

        with caplog.at_level(logging.ERROR, logger="luml.infra.rate_limits"):
            await asyncio.gather(*(attempt() for _ in range(10)))

        assert len(limiter_records(caplog)) == 1

    async def test_a_stalled_event_loop_is_not_taken_for_a_slow_redis(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        monkeypatch.setattr(config, "RATE_LIMIT_REDIS_TIMEOUT_SECONDS", 0.05)
        monkeypatch.setattr(
            config,
            "RATE_LIMITS",
            config.RATE_LIMITS.model_copy(
                update={
                    "signin_per_email": RateLimit(
                        value=1, window_seconds=60, mode="enforced"
                    )
                }
            ),
        )

        async def quick(keys: list[str], args: list[int]) -> list[int]:
            await asyncio.sleep(0.01)
            return [2, 30_000]

        script = AsyncMock(side_effect=quick)
        limiter = limiter_with(script)
        count = Count.per_email("signin_per_email", "user@example.com")

        async def attempt() -> None:
            async with limiter.attempt([count]):
                pass

        async def stall() -> None:
            await asyncio.sleep(0)
            time.sleep(0.2)

        with caplog.at_level(logging.ERROR, logger="luml.infra.rate_limits"):
            refused, _ = await asyncio.gather(
                attempt(), stall(), return_exceptions=True
            )
            with pytest.raises(HTTPException):
                await attempt()

        assert isinstance(refused, HTTPException)
        assert refused.status_code == 429
        assert refused.headers == {"Retry-After": "30"}
        assert script.await_count == 2
        assert limiter_records(caplog) == []

    async def test_the_limiter_asks_redis_again_after_the_pause(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        monkeypatch.setattr(
            config,
            "RATE_LIMITS",
            config.RATE_LIMITS.model_copy(
                update={
                    "signin_per_email": RateLimit(
                        value=1, window_seconds=60, mode="enforced"
                    )
                }
            ),
        )
        script = AsyncMock(side_effect=RedisError)
        limiter = limiter_with(script)
        limiter.pause_seconds = 0.05
        count = Count.per_email("signin_per_email", "user@example.com")

        with caplog.at_level(logging.ERROR, logger="luml.infra.rate_limits"):
            async with limiter.attempt([count]):
                pass
            await asyncio.sleep(0.1)
            async with limiter.attempt([count]):
                pass
        script.side_effect = answering((2, 30_000))
        await asyncio.sleep(0.1)
        with pytest.raises(HTTPException) as refused:
            async with limiter.attempt([count]):
                pass

        assert script.await_count == 3
        assert len(limiter_records(caplog)) == 2
        assert refused.value.status_code == 429
        assert refused.value.headers == {"Retry-After": "30"}

    def test_headers_describe_the_caller_limit_closest_to_running_out(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            config,
            "RATE_LIMITS",
            config.RATE_LIMITS.model_copy(
                update={
                    "email_change_request_per_user": RateLimit(
                        value=600, window_seconds=60, mode="enforced"
                    ),
                    "signin_per_email": RateLimit(
                        value=20, window_seconds=3600, mode="enforced"
                    ),
                    "signup_per_email": RateLimit(
                        value=5, window_seconds=60, mode="enforced"
                    ),
                }
            ),
        )
        limiter = limiter_with(
            AsyncMock(side_effect=answering((200, 30_000), (17, 2_999_001), (5, 9_000)))
        )
        app = FastAPI()
        app.add_middleware(RateLimitHeadersMiddleware)

        @app.get("/")
        async def endpoint() -> dict[str, str]:
            async with limiter.attempt(
                [
                    Count.per_user("email_change_request_per_user", uuid7()),
                    Count("signin_per_email", "organization:one", caller_id="one"),
                    Count.per_email("signup_per_email", "user@example.com"),
                ]
            ):
                return {}

        response = TestClient(app).get("/")

        assert response.status_code == 200
        assert {name: response.headers[name] for name in self.rate_limit_headers} == {
            "X-RateLimit-Limit": "20",
            "X-RateLimit-Remaining": "3",
            "X-RateLimit-Reset": "3000",
        }

    def test_refused_and_failed_requests_carry_the_headers(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            config,
            "RATE_LIMITS",
            config.RATE_LIMITS.model_copy(
                update={
                    "email_change_request_per_user": RateLimit(
                        value=5, window_seconds=3600, mode="enforced"
                    )
                }
            ),
        )
        script = AsyncMock(side_effect=answering((5, 1_800_000)))
        limiter = limiter_with(script)
        app = FastAPI()
        app.add_middleware(RateLimitHeadersMiddleware)

        @app.get("/")
        async def endpoint() -> None:
            async with limiter.attempt(
                [Count.per_user("email_change_request_per_user", uuid7())]
            ):
                raise HTTPException(400, "Invalid current password")

        client = TestClient(app)
        failed = client.get("/")
        script.side_effect = answering((6, 1_799_500))
        refused = client.get("/")

        assert failed.status_code == 400
        assert failed.headers["X-RateLimit-Remaining"] == "0"
        assert refused.status_code == 429
        assert refused.headers["Retry-After"] == "1800"
        assert {name: refused.headers[name] for name in self.rate_limit_headers} == {
            "X-RateLimit-Limit": "5",
            "X-RateLimit-Remaining": "0",
            "X-RateLimit-Reset": "1800",
        }

    @pytest.mark.parametrize(
        ("minimum_value", "hits", "status_code", "value", "remaining"),
        [
            (30, 25, 200, "30", "5"),
            (30, 31, 429, "30", "0"),
            (5, 19, 200, "20", "1"),
            (5, 21, 429, "20", "0"),
        ],
    )
    def test_a_minimum_value_raises_the_limit_but_never_lowers_it(
        self,
        minimum_value: int,
        hits: int,
        status_code: int,
        value: str,
        remaining: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(
            config,
            "RATE_LIMITS",
            config.RATE_LIMITS.model_copy(
                update={
                    "invitation_per_organization": RateLimit(
                        value=20, window_seconds=3600, mode="enforced"
                    )
                }
            ),
        )
        limiter = limiter_with(AsyncMock(side_effect=answering((hits, 1_800_000))))
        app = FastAPI()
        app.add_middleware(RateLimitHeadersMiddleware)

        @app.get("/")
        async def endpoint() -> dict[str, str]:
            await limiter.hit(
                [
                    Count.per_organization(
                        "invitation_per_organization",
                        uuid7(),
                        minimum_value=minimum_value,
                    )
                ]
            )
            return {}

        response = TestClient(app).get("/")

        assert response.status_code == status_code
        assert (
            response.headers["X-RateLimit-Limit"],
            response.headers["X-RateLimit-Remaining"],
        ) == (value, remaining)

    @pytest.mark.parametrize("mode", ["enforced", "log-only"])
    def test_ip_email_and_log_only_limits_never_set_headers(
        self,
        mode: Literal["enforced", "log-only"],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(
            config,
            "RATE_LIMITS",
            config.RATE_LIMITS.model_copy(
                update={
                    "email_change_request_per_user": RateLimit(
                        value=5, window_seconds=3600, mode="log-only"
                    ),
                    "signin_failures_per_ip": RateLimit(
                        value=60, window_seconds=60, mode=mode
                    ),
                    "signin_per_email": RateLimit(
                        value=5, window_seconds=60, mode=mode
                    ),
                }
            ),
        )
        limiter = limiter_with(
            AsyncMock(side_effect=answering((9, 60_000), (1, 60_000), (1, 60_000)))
        )
        app = FastAPI()
        app.add_middleware(RateLimitHeadersMiddleware)

        @app.get("/")
        async def endpoint(request: Request) -> dict[str, str]:
            async with limiter.attempt(
                [
                    Count.per_user("email_change_request_per_user", uuid7()),
                    Count.per_ip("signin_failures_per_ip", request),
                    Count.per_email("signin_per_email", "user@example.com"),
                ]
            ):
                return {}

        response = TestClient(app).get("/")

        assert response.status_code == 200
        assert not [
            name for name in self.rate_limit_headers if name in response.headers
        ]
