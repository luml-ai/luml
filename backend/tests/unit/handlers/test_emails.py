import asyncio
import html
import threading
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from unittest.mock import Mock
from uuid import uuid7

import pytest
from fastapi import BackgroundTasks
from luml.handlers.emails import EmailHandler, TransferRequestNotes
from luml.schemas.organization import OwnershipTransfer

EmailCase = tuple[str, tuple[str | None, ...], str, tuple[str, ...]]


@pytest.fixture(
    params=[
        (
            "send_activation_email",
            ("recipient@example.com", "https://example.com/activate?a=1&b=2", None),
            "Confirm your email address",
            ("Hello,", "Confirm email", "expires in 24 hours"),
        ),
        (
            "send_password_reset_email",
            ("recipient@example.com", "https://example.com/reset", "Recipient"),
            "Reset your LUML password",
            ("Hello Recipient,", "Reset password", "expires in 1 hour"),
        ),
        (
            "send_email_change_confirmation",
            (
                "recipient@example.com",
                "https://example.com/change?token=a&b",
                "Recipient",
            ),
            "Confirm your new email address",
            ("Hello Recipient,", "Confirm new email", "expires in 24 hours"),
        ),
        (
            "send_email_changed_notice",
            ("recipient@example.com", "n***@example.com", None),
            "Your LUML account email was changed",
            ("Hello,", "changed to n***@example.com", "Contact support"),
        ),
        (
            "send_organization_invite_email",
            ("recipient@example.com", "Sender", "Organization", "https://example.com"),
            "You have been invited to join Organization",
            ("Sender", "Organization", "Review invitation"),
        ),
        (
            "send_added_to_orbit_email",
            ("Recipient", "recipient@example.com", "Orbit", "https://example.com"),
            "You have been added to Orbit",
            ("Hello Recipient,", "Orbit", "Open LUML"),
        ),
    ],
    ids=[
        "activation",
        "password_reset",
        "email_change",
        "email_notice",
        "organization_invite",
        "orbit_member",
    ],
)
def email_case(request: pytest.FixtureRequest) -> EmailCase:
    return cast(EmailCase, request.param)


def contents(message: dict[str, Any]) -> dict[str, str]:
    return {item["type"]: item["value"] for item in message["content"]}


async def test_send_keeps_event_loop_responsive_and_delivers_message(
    email_case: EmailCase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    method_name, args, subject, fragments = email_case
    handler = EmailHandler(sender_email="sender@example.com")
    started = threading.Event()
    release = threading.Event()
    sender_threads: list[int] = []

    def send(message: object) -> None:
        sender_threads.append(threading.get_ident())
        started.set()
        if not release.wait(timeout=5):
            raise TimeoutError("event loop did not release email send")

    client = Mock(send=Mock(side_effect=send))
    monkeypatch.setattr(handler, "_email_client", client)

    async def deliver() -> None:
        await getattr(handler, method_name)(*args)

    delivery = asyncio.create_task(deliver())
    try:
        assert await asyncio.to_thread(started.wait, 5)
        assert len(sender_threads) == 1
        assert sender_threads[0] != threading.get_ident()
        assert not delivery.done()
    finally:
        release.set()
        await asyncio.gather(delivery, return_exceptions=True)
    await delivery

    client.send.assert_called_once()
    message = client.send.call_args.args[0].get()
    assert message["from"] == {"email": handler.sender_email, "name": "LUML"}
    assert message["subject"] == subject
    assert message["personalizations"][0]["to"] == [{"email": "recipient@example.com"}]
    assert "template_id" not in message
    body = contents(message)
    assert set(body) == {"text/plain", "text/html"}
    link = next((arg for arg in args if arg and arg.startswith("https://")), None)
    if link is not None:
        assert link in body["text/plain"]
        assert html.escape(link) in body["text/html"]
    for fragment in fragments:
        assert fragment in body["text/plain"]
        assert fragment in body["text/html"]


async def test_send_propagates_delivery_failure(
    email_case: EmailCase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    method_name, args, _, _ = email_case
    handler = EmailHandler()
    failure = RuntimeError("email rejected")
    client = Mock(send=Mock(side_effect=failure))
    monkeypatch.setattr(handler, "_email_client", client)

    with pytest.raises(RuntimeError, match="email rejected") as error:
        await getattr(handler, method_name)(*args)

    assert error.value is failure
    client.send.assert_called_once()


async def test_orbit_email_is_delivered_by_background_tasks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    handler = EmailHandler()
    client = Mock()
    monkeypatch.setattr(handler, "_email_client", client)
    background_tasks = BackgroundTasks()
    background_tasks.add_task(
        handler.send_added_to_orbit_email,
        name="Recipient",
        email="recipient@example.com",
        orbit="Orbit",
        link="https://example.com",
    )

    client.send.assert_not_called()
    await background_tasks()

    client.send.assert_called_once()


async def test_user_text_is_escaped_in_html_and_kept_in_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    handler = EmailHandler()
    client = Mock()
    monkeypatch.setattr(handler, "_email_client", client)

    await handler.send_organization_invite_email(
        "recipient@example.com",
        "<script>alert(1)</script>",
        "Tom's <b>team</b>",
        "https://example.com",
    )

    body = contents(client.send.call_args.args[0].get())
    assert "<script>" not in body["text/html"]
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in body["text/html"]
    assert "Tom&#39;s &lt;b&gt;team&lt;/b&gt;" in body["text/html"]
    assert "<script>alert(1)</script> invited you" in body["text/plain"]
    assert "Tom's <b>team</b>" in body["text/plain"]


@pytest.mark.parametrize(
    ("method_name", "args", "subject", "sentence"),
    [
        (
            "send_organization_invite_email",
            ("recipient@example.com", "Sender", "", "https://example.com"),
            "You have been invited to join an organization",
            "Sender invited you to join an organization.",
        ),
        (
            "send_added_to_orbit_email",
            ("", "recipient@example.com", "", "https://example.com"),
            "You have been added to an orbit",
            "You have been added to an orbit.",
        ),
    ],
)
async def test_missing_names_read_naturally(
    method_name: str,
    args: tuple[str, ...],
    subject: str,
    sentence: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    handler = EmailHandler()
    client = Mock()
    monkeypatch.setattr(handler, "_email_client", client)

    await getattr(handler, method_name)(*args)

    message = client.send.call_args.args[0].get()
    body = contents(message)
    assert message["subject"] == subject
    assert sentence in body["text/plain"]
    assert "Hello," in body["text/html"]
    assert "Hello ," not in body["text/plain"]


def _transfer_request() -> OwnershipTransfer:
    return OwnershipTransfer(
        id=uuid7(),
        organization_id=uuid7(),
        organization_name="Acme",
        sender_id=uuid7(),
        sender_email="owner@example.com",
        recipient_id=uuid7(),
        recipient_email="member@example.com",
        status="pending",
        created_at=datetime.now(UTC),
        expires_at=datetime.now(UTC) + timedelta(days=7),
    )


@pytest.fixture
def transfer_notes(monkeypatch: pytest.MonkeyPatch) -> list[TransferRequestNotes]:
    notes: list[TransferRequestNotes] = []
    monkeypatch.setattr(EmailHandler, "transfer_request_notes", notes)
    return notes


async def _send_transfer_request(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    handler = EmailHandler()
    client = Mock()
    monkeypatch.setattr(handler, "_email_client", client)
    await handler.send_ownership_transfer_email(_transfer_request(), result=False)
    return contents(client.send.call_args.args[0].get())


async def test_transfer_request_without_notes_is_unchanged(
    monkeypatch: pytest.MonkeyPatch, transfer_notes: list[TransferRequestNotes]
) -> None:
    body = await _send_transfer_request(monkeypatch)

    assert (
        "the current owner becomes an admin.\n\nNothing changes until you accept."
        in body["text/plain"]
    )


async def test_transfer_request_shows_notes(
    monkeypatch: pytest.MonkeyPatch, transfer_notes: list[TransferRequestNotes]
) -> None:
    async def notes(request: OwnershipTransfer) -> list[str]:
        return [f"Prepare a card for {request.organization_name}.", "Have <b>it</b>."]

    transfer_notes.append(notes)

    body = await _send_transfer_request(monkeypatch)

    assert (
        "becomes an admin.\n\nPrepare a card for Acme.\n\nHave <b>it</b>.\n\n"
        "Nothing changes until you accept." in body["text/plain"]
    )
    assert "Prepare a card for Acme.</p>" in body["text/html"]
    assert "Have &lt;b&gt;it&lt;/b&gt;." in body["text/html"]


async def test_failing_note_source_is_skipped(
    monkeypatch: pytest.MonkeyPatch, transfer_notes: list[TransferRequestNotes]
) -> None:
    async def broken(request: OwnershipTransfer) -> list[str]:
        raise RuntimeError("down")

    async def notes(request: OwnershipTransfer) -> list[str]:
        return ["Prepare a card."]

    transfer_notes.extend([broken, notes])

    body = await _send_transfer_request(monkeypatch)

    assert "Prepare a card." in body["text/plain"]


class TestEmailHandler:
    tracking_off = {
        "click_tracking": {"enable": False, "enable_text": False},
        "open_tracking": {"enable": False},
    }

    async def test_send_turns_off_click_and_open_tracking(
        self,
        email_case: EmailCase,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        method_name, args, _, _ = email_case
        handler = EmailHandler()
        client = Mock()
        monkeypatch.setattr(handler, "_email_client", client)

        await getattr(handler, method_name)(*args)

        message = client.send.call_args.args[0].get()
        assert message["tracking_settings"] == self.tracking_off

    @pytest.mark.parametrize("result", [False, True], ids=["request", "result"])
    async def test_ownership_transfer_emails_turn_off_click_and_open_tracking(
        self,
        result: bool,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        handler = EmailHandler()
        client = Mock()
        monkeypatch.setattr(handler, "_email_client", client)

        await handler.send_ownership_transfer_email(_transfer_request(), result=result)

        message = client.send.call_args.args[0].get()
        assert message["tracking_settings"] == self.tracking_off
