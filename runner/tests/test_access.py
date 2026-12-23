from uuid import uuid4

import pytest
from luml_prisma.client import WorkAccess

from luml_session_runner.access import Access


def session_url(monkeypatch: pytest.MonkeyPatch, setting: str | None) -> str:
    if setting is None:
        monkeypatch.delenv("LUML_RUNNER_SESSION_PLATFORM_URL", raising=False)
    else:
        monkeypatch.setenv("LUML_RUNNER_SESSION_PLATFORM_URL", setting)
    work = WorkAccess("http://127.0.0.1:8000", "work_private", uuid4(), uuid4())
    return Access(secrets={}, work=work).environment(None)["LUML_BASE_URL"]


def test_session_reaches_the_platform_at_the_clients_address_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert session_url(monkeypatch, None) == "http://127.0.0.1:8000"
    assert session_url(monkeypatch, "") == "http://127.0.0.1:8000"


def test_session_platform_address_can_differ_from_the_clients(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    address = "http://172.17.0.1:8000"
    assert session_url(monkeypatch, address) == address
