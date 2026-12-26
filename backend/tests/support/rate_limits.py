import pytest
from luml.settings import RateLimit, config

UNLIMITED = RateLimit(value=1000, window_seconds=60, mode="enforced")


def set_limits(monkeypatch: pytest.MonkeyPatch, **limits: RateLimit) -> None:
    monkeypatch.setattr(
        config, "RATE_LIMITS", config.RATE_LIMITS.model_copy(update=limits)
    )
