from datetime import timedelta
from importlib.metadata import EntryPoint
from uuid import uuid7

import pytest
from luml.repositories import agent_messages
from luml.repositories.agent_messages import MessageType
from luml.schemas.agent_message import AgentMessage, MessageConfirmation, MessageOutcome
from pydantic import ValidationError


async def record(outcome: MessageOutcome) -> None:
    assert outcome.type == "test extension"


extension = MessageType("test", timedelta(days=1), False, record)


def test_installed_package_registers_message_type(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def entries(group: str) -> list[EntryPoint]:
        assert group == "luml.agent_message_types"
        return [
            EntryPoint(
                name="test extension", value=f"{__name__}:extension", group=group
            )
        ]

    monkeypatch.setattr(agent_messages, "entry_points", entries)
    definitions = agent_messages.registered_message_types.__wrapped__()
    assert definitions["test extension"] is extension
    assert definitions["setup changed"].replace


@pytest.mark.parametrize(
    ("name", "export", "error"),
    [
        ("setup changed", "extension", ValueError),
        ("test", "record", TypeError),
    ],
)
def test_registration_rejects_duplicate_or_invalid_definitions(
    monkeypatch: pytest.MonkeyPatch, name: str, export: str, error: type[Exception]
) -> None:
    def entries(group: str) -> list[EntryPoint]:
        return [EntryPoint(name=name, value=f"{__name__}:{export}", group=group)]

    monkeypatch.setattr(agent_messages, "entry_points", entries)
    with pytest.raises(error, match=name):
        agent_messages.registered_message_types.__wrapped__()


@pytest.mark.parametrize(("package", "lifetime"), [("", 1), ("test", 0), ("test", -1)])
def test_invalid_type_policy(package: str, lifetime: int) -> None:
    with pytest.raises(ValueError, match="package and positive lifetime"):
        MessageType(package, timedelta(days=lifetime), False, record)


@pytest.mark.parametrize("reason", [None, "", "  ", "null\x00byte"])
def test_failed_confirmations_require_reason(reason: str | None) -> None:
    with pytest.raises(ValidationError):
        MessageConfirmation(status="failed", reason=reason)


def test_confirmation_limits_reason_length() -> None:
    limit = "x" * 2048
    assert MessageConfirmation(status="failed", reason=limit).reason == limit
    with pytest.raises(ValidationError, match="2048 characters"):
        MessageConfirmation(status="failed", reason=limit + "x")


def test_rejects_large_content() -> None:
    with pytest.raises(ValidationError, match="64 KiB"):
        AgentMessage(
            id=uuid7(), type="test", key=None, content={"message": "a" * 65536}
        )
