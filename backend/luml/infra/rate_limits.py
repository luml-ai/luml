import asyncio
import hashlib
import hmac
import ipaddress
import logging
import math
import time
from collections.abc import AsyncGenerator, Coroutine, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Self
from uuid import UUID

from fastapi import HTTPException, Request, status
from redis.asyncio import Redis
from redis.commands.core import AsyncScript
from redis.exceptions import RedisError
from sqlalchemy.exc import (
    DBAPIError,
    TimeoutError as PoolTimeoutError,
)
from starlette.datastructures import MutableHeaders
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from luml.infra.observability import traced
from luml.infra.redis import redis_client
from luml.settings import RateLimit, config

logger = logging.getLogger(__name__)


def client_network(request: Request) -> str:
    host = request.client.host if request.client else "unknown"
    header = config.CLIENT_IP_HEADER
    for value in (request.headers.get(header, "").strip() if header else "", host):
        try:
            address = ipaddress.ip_address(value)
        except ValueError:
            continue
        if isinstance(address, ipaddress.IPv6Address):
            if address.ipv4_mapped is not None:
                return str(address.ipv4_mapped)
            return str(ipaddress.IPv6Network((int(address), 64), strict=False))
        return str(address)
    return host


@dataclass(frozen=True)
class Count:
    limit: str
    key: str
    caller_id: str | None = None
    failures_only: bool = False
    minimum_value: int = 0

    @classmethod
    def per_ip(
        cls, limit: str, request: Request, *, failures_only: bool = False
    ) -> Self:
        return cls(limit, f"ip:{client_network(request)}", failures_only=failures_only)

    @classmethod
    def per_email(cls, limit: str, email: str, *, failures_only: bool = False) -> Self:
        return cls(
            limit, f"email:{email.strip().casefold()}", failures_only=failures_only
        )

    @classmethod
    def per_user(cls, limit: str, user_id: UUID) -> Self:
        return cls(limit, f"user:{user_id}", caller_id=str(user_id))

    @classmethod
    def per_organization(
        cls, limit: str, organization_id: UUID, *, minimum_value: int = 0
    ) -> Self:
        return cls(
            limit,
            f"organization:{organization_id}",
            caller_id=str(organization_id),
            minimum_value=minimum_value,
        )

    @classmethod
    def per_agent(cls, limit: str, agent_id: UUID) -> Self:
        return cls(limit, f"agent:{agent_id}", caller_id=str(agent_id))

    @classmethod
    def per_satellite(cls, limit: str, satellite_id: UUID) -> Self:
        return cls(limit, f"satellite:{satellite_id}", caller_id=str(satellite_id))

    @classmethod
    def per_relay(cls, limit: str, relay_id: UUID) -> Self:
        return cls(limit, f"relay:{relay_id}", caller_id=str(relay_id))


@dataclass(frozen=True)
class RateLimitStatus:
    value: int
    remaining: int
    reset: int


caller_rate_limits: ContextVar[list[RateLimitStatus] | None] = ContextVar(
    "caller_rate_limits", default=None
)


class RateLimiter:
    key_prefix = "rate-limit:"
    pause_seconds = 5.0
    redis_wait_checks = 4
    redis_wait_ceiling_factor = 10
    loop_lag_seconds = 0.01
    count_script = """
local counts = {}
local refused = false
for index, key in ipairs(KEYS) do
    counts[index] = tonumber(redis.call('GET', key) or '0') + 1
    local value = tonumber(ARGV[index * 2])
    if value > 0 and counts[index] > value then
        refused = true
    end
end
local results = {}
for index, key in ipairs(KEYS) do
    local window = tonumber(ARGV[index * 2 - 1])
    if not refused then
        redis.call('INCR', key)
    end
    local ttl = redis.call('PTTL', key)
    if ttl < 0 then
        ttl = window * 1000
        if not refused then
            redis.call('EXPIRE', key, window)
        end
    end
    results[#results + 1] = counts[index]
    results[#results + 1] = ttl
end
return results
"""
    release_script = """
for _, key in ipairs(KEYS) do
    if tonumber(redis.call('GET', key) or '0') > 0 then
        if redis.call('DECR', key) == 0 then
            redis.call('DEL', key)
        end
    end
end
return 0
"""
    clear_script = """
return redis.call('DEL', unpack(KEYS))
"""

    def __init__(self, client: Redis) -> None:
        self._count = client.register_script(self.count_script)
        self._release = client.register_script(self.release_script)
        self._clear = client.register_script(self.clear_script)
        self._paused_until = 0.0

    @asynccontextmanager
    async def attempt(
        self, counts: Sequence[Count], *, detail: str = "Too many requests"
    ) -> AsyncGenerator[None]:
        counted = await self.hit(counts, detail=detail)
        failures = [self._key(count) for count in counts if count.failures_only]
        try:
            yield
        except (PoolTimeoutError, DBAPIError):
            if counted and failures:
                await self._run(self._release, failures, [])
            raise
        if counted and failures:
            await self._run(self._release, failures, [])

    async def hit(
        self, counts: Sequence[Count], *, detail: str = "Too many requests"
    ) -> bool:
        limits: list[RateLimit] = [
            getattr(config.RATE_LIMITS, count.limit) for count in counts
        ]
        values = [
            max(limit.value, count.minimum_value)
            for count, limit in zip(counts, limits, strict=True)
        ]
        results = await self._run(
            self._count,
            [self._key(count) for count in counts],
            [
                argument
                for limit, value in zip(limits, values, strict=True)
                for argument in (
                    limit.window_seconds,
                    value if limit.mode == "enforced" else 0,
                )
            ],
        )
        if results is None:
            return False
        answers = list(zip(results[::2], results[1::2], strict=True))
        refused = any(
            limit.mode == "enforced" and hits > value
            for limit, value, (hits, _) in zip(limits, values, answers, strict=True)
        )
        statuses = caller_rate_limits.get()
        retry_after = 0
        for count, limit, value, (hits, ttl) in zip(
            counts, limits, values, answers, strict=True
        ):
            if limit.mode == "log-only":
                if not refused:
                    self._warn_when_doubled(count, value, hits)
                continue
            reset = max(math.ceil(ttl / 1000), 1)
            if count.caller_id is not None and statuses is not None:
                used = hits - 1 if refused else hits
                statuses.append(RateLimitStatus(value, max(value - used, 0), reset))
            if hits > value:
                retry_after = max(retry_after, reset)
        if retry_after:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=detail,
                headers={"Retry-After": str(retry_after)},
            )
        return True

    async def clear(self, counts: Sequence[Count]) -> None:
        keys = [self._key(count) for count in counts]
        await self._run(self._clear, keys, [], while_paused=True)

    async def _run(
        self,
        script: AsyncScript,
        keys: list[str],
        args: list[int],
        *,
        while_paused: bool = False,
    ) -> list[int] | None:
        if not while_paused and time.monotonic() < self._paused_until:
            return None
        try:
            with traced("rate limit"):
                return await self._answer(script(keys=keys, args=args))
        except (RedisError, TimeoutError):
            if time.monotonic() >= self._paused_until:
                self._paused_until = time.monotonic() + self.pause_seconds
                logger.exception("Rate limiter is unavailable")
            return None

    async def _answer(self, call: Coroutine[None, None, list[int]]) -> list[int]:
        loop = asyncio.get_running_loop()
        answer = asyncio.ensure_future(call)
        timeout = config.RATE_LIMIT_REDIS_TIMEOUT_SECONDS
        step = timeout / self.redis_wait_checks
        given_up_at = loop.time() + timeout * self.redis_wait_ceiling_factor
        checks = 0
        try:
            while checks < self.redis_wait_checks and loop.time() < given_up_at:
                deadline = loop.time() + step
                await asyncio.wait([answer], timeout=step)
                if answer.done():
                    return answer.result()
                if loop.time() - deadline < self.loop_lag_seconds:
                    checks += 1
            raise TimeoutError
        finally:
            answer.cancel()

    def _key(self, count: Count) -> str:
        digest = hmac.new(
            config.AUTH_SECRET_KEY.encode(),
            f"{count.limit}:{count.key}".encode(),
            hashlib.sha256,
        ).hexdigest()
        return f"{self.key_prefix}{digest}"

    @staticmethod
    def _warn_when_doubled(count: Count, value: int, hits: int) -> None:
        times, rest = divmod(hits - 1, value)
        if rest or not times or times & (times - 1):
            return
        details: dict[str, str | int] = {
            "rate_limit.name": count.limit,
            "rate_limit.count": hits,
        }
        if count.caller_id is not None:
            details["rate_limit.caller_id"] = count.caller_id
        logger.warning("Log-only rate limit exceeded", extra=details)


class RateLimitHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        statuses: list[RateLimitStatus] = []

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start" and statuses:
                closest = min(statuses, key=lambda entry: entry.remaining)
                headers = MutableHeaders(scope=message)
                headers["X-RateLimit-Limit"] = str(closest.value)
                headers["X-RateLimit-Remaining"] = str(closest.remaining)
                headers["X-RateLimit-Reset"] = str(closest.reset)
            await send(message)

        token = caller_rate_limits.set(statuses)
        try:
            await self.app(scope, receive, send_with_headers)
        finally:
            caller_rate_limits.reset(token)


def sender_count(connection: HTTPConnection) -> Count | None:
    if not connection.user.is_authenticated:
        return None
    scopes, sender_id = connection.auth.scopes, connection.user.id
    if "jwt" in scopes:
        return Count.per_user("browser_session_requests_per_user", sender_id)
    if "api_key" in scopes:
        return Count.per_user("api_key_requests_per_user", sender_id)
    if "agent" in scopes or "agent_work" in scopes:
        return Count.per_agent("agent_requests_per_agent", sender_id)
    if "satellite" in scopes:
        return Count.per_satellite("satellite_requests_per_satellite", sender_id)
    if "relay" in scopes:
        return Count.per_relay("relay_requests_per_relay", sender_id)
    return None


class SenderRateLimitMiddleware:
    checks_counted_by_handlers = {
        "satellite_requests_per_satellite": {
            ("POST", "/satellites/v1/deployments/inference-access"),
            ("POST", "/satellites/v1/monitoring/introspect"),
        },
        "relay_requests_per_relay": {
            ("POST", "/relays/v1/tokens/validate"),
            ("POST", "/relays/v1/grants/check"),
        },
    }

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        count = sender_count(HTTPConnection(scope)) if scope["type"] == "http" else None
        if count is not None and not self._counted_by_handler(scope, count):
            try:
                await limit_requests(count)
            except HTTPException as refusal:
                response = JSONResponse(
                    {"detail": refusal.detail},
                    status_code=refusal.status_code,
                    headers=refusal.headers,
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)

    def _counted_by_handler(self, scope: Scope, count: Count) -> bool:
        checks = self.checks_counted_by_handlers.get(count.limit, set())
        return (scope["method"], scope["path"]) in checks


rate_limiter = RateLimiter(redis_client)


def limit_auth_attempts(*counts: Count) -> AbstractAsyncContextManager[None]:
    return rate_limiter.attempt(counts, detail="Too many authentication attempts")


def limit_attempts(*counts: Count) -> AbstractAsyncContextManager[None]:
    return rate_limiter.attempt(counts)


async def limit_requests(*counts: Count) -> None:
    await rate_limiter.hit(counts)


async def clear_counts(*counts: Count) -> None:
    await rate_limiter.clear(counts)
