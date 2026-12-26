from collections import Counter
from collections.abc import Callable

import pytest
from luml.infra.rate_limits import RateLimiter
from luml.settings import RateLimit, config
from redis.asyncio import Redis

UNLIMITED = RateLimit(value=1000, window_seconds=60, mode="enforced")


def set_limits(monkeypatch: pytest.MonkeyPatch, **limits: RateLimit) -> None:
    monkeypatch.setattr(
        config, "RATE_LIMITS", config.RATE_LIMITS.model_copy(update=limits)
    )


def counting_in_memory() -> Callable[[list[str], list[int]], list[int]]:
    hits: Counter[str] = Counter()

    def count(keys: list[str], args: list[int]) -> list[int]:
        counts = [hits[key] + 1 for key in keys]
        if not any(
            0 < value < count for count, value in zip(counts, args[1::2], strict=True)
        ):
            hits.update(keys)
        return [value for count in counts for value in (count, 60_000)]

    return count


async def stored_keys(redis_client: Redis) -> list[bytes]:
    return [key async for key in redis_client.scan_iter(f"{RateLimiter.key_prefix}*")]
