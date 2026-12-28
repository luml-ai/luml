from unittest.mock import AsyncMock, Mock

import pytest
from luml.infra.rate_limits import RateLimiter


@pytest.fixture(autouse=True)
def rate_limit_script(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    script = AsyncMock(side_effect=lambda keys, args: [1, 60_000] * len(keys))
    monkeypatch.setattr(
        "luml.infra.rate_limits.rate_limiter",
        RateLimiter(Mock(register_script=Mock(return_value=script))),
    )
    return script
