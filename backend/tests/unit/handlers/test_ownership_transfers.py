from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from unittest.mock import AsyncMock, Mock
from uuid import uuid7

import pytest
from luml.handlers.emails import EmailHandler
from luml.handlers.ownership_transfers import OwnershipTransferHandler
from luml.schemas.organization import OwnershipTransfer
from luml.settings import config


@pytest.fixture
def transfer() -> OwnershipTransfer:
    return OwnershipTransfer(
        id=uuid7(),
        organization_id=uuid7(),
        organization_name="Test organization",
        sender_id=uuid7(),
        sender_email="owner@example.com",
        recipient_id=uuid7(),
        recipient_email="member@example.com",
        status="pending",
        created_at=datetime.now(UTC),
        expires_at=datetime.now(UTC) + timedelta(days=7),
    )


def contents(message: dict[str, Any]) -> dict[str, str]:
    return {item["type"]: item["value"] for item in message["content"]}


async def test_request_email_reaches_the_recipient_with_the_invitations_link(
    transfer: OwnershipTransfer, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(config, "APP_URL", "https://app.example.com")
    handler = EmailHandler(sender_email="sender@example.com")
    client = Mock()
    monkeypatch.setattr(handler, "_email_client", client)

    await handler.send_ownership_transfer_email(transfer, result=False)

    message = client.send.call_args.args[0].get()
    assert message["from"] == {"email": "sender@example.com", "name": "LUML"}
    assert message["personalizations"][0]["to"] == [{"email": "member@example.com"}]
    assert message["subject"] == (
        "owner@example.com wants to make you the owner of Test organization"
    )
    assert "template_id" not in message
    body = contents(message)
    for part in body.values():
        assert "https://app.example.com/invitations" in part
        assert "owner@example.com" in part
        assert "Test organization" in part
        assert "Review request" in part
        assert "expires in 7 days" in part


@pytest.mark.parametrize(
    ("status", "sentence"),
    [
        (
            "accepted",
            "member@example.com accepted your request and is now the owner of "
            "Test organization.",
        ),
        (
            "declined",
            "member@example.com declined your request to transfer ownership of "
            "Test organization.",
        ),
    ],
)
async def test_result_email_tells_the_previous_owner_the_answer(
    transfer: OwnershipTransfer,
    monkeypatch: pytest.MonkeyPatch,
    status: str,
    sentence: str,
) -> None:
    monkeypatch.setattr(config, "APP_URL", "https://app.example.com")
    handler = EmailHandler(sender_email="sender@example.com")
    client = Mock()
    monkeypatch.setattr(handler, "_email_client", client)

    await handler.send_ownership_transfer_email(
        transfer.model_copy(update={"status": status}), result=True
    )

    message = client.send.call_args.args[0].get()
    assert message["personalizations"][0]["to"] == [{"email": "owner@example.com"}]
    assert message["subject"] == (
        f"member@example.com {status} ownership of Test organization"
    )
    body = contents(message)
    assert sentence in body["text/plain"]
    link = f"https://app.example.com/organization/{transfer.organization_id}"
    for part in body.values():
        assert link in part
        assert "Open organization" in part


async def test_organization_name_is_escaped_in_html(
    transfer: OwnershipTransfer, monkeypatch: pytest.MonkeyPatch
) -> None:
    handler = EmailHandler()
    client = Mock()
    monkeypatch.setattr(handler, "_email_client", client)

    await handler.send_ownership_transfer_email(
        transfer.model_copy(update={"organization_name": "Tom's <b>team</b>"}),
        result=False,
    )

    body = contents(client.send.call_args.args[0].get())
    assert "<b>team</b>" not in body["text/html"]
    assert "Tom&#39;s &lt;b&gt;team&lt;/b&gt;" in body["text/html"]
    assert "Tom's <b>team</b>" in body["text/plain"]


async def test_request_email_failure_preserves_saved_request(
    transfer: OwnershipTransfer, monkeypatch: pytest.MonkeyPatch
) -> None:
    handler = OwnershipTransferHandler()
    repository = Mock(create=AsyncMock(return_value=transfer))
    email = Mock(send_ownership_transfer_email=AsyncMock(side_effect=RuntimeError))
    monkeypatch.setattr(handler, "repository", repository)
    monkeypatch.setattr(handler, "email_handler", email)
    result = await handler.create(transfer.organization_id, transfer.sender_id, uuid7())
    assert result.email_delivery_failed is True
    repository.create.assert_awaited_once()


@pytest.mark.parametrize("action", ["accepted", "declined", "cancelled"])
async def test_only_recipient_responses_send_result_email(
    transfer: OwnershipTransfer,
    monkeypatch: pytest.MonkeyPatch,
    action: Literal["accepted", "declined", "cancelled"],
) -> None:
    handler = OwnershipTransferHandler()
    repository = Mock(resolve=AsyncMock(return_value=transfer))
    email = Mock(send_ownership_transfer_email=AsyncMock())
    monkeypatch.setattr(handler, "repository", repository)
    monkeypatch.setattr(handler, "email_handler", email)
    assert transfer.recipient_id is not None
    await handler.resolve(
        transfer.organization_id, transfer.id, transfer.recipient_id, action
    )
    assert email.send_ownership_transfer_email.await_count == (
        0 if action == "cancelled" else 1
    )
