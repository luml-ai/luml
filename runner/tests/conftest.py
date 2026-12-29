import pytest

from luml_session_runner import claude, codex, opencode


@pytest.fixture(autouse=True)
def machine_without_logins(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in {*claude.LOGINS, *codex.LOGINS, *opencode.LOGINS}:
        monkeypatch.delenv(name, raising=False)
