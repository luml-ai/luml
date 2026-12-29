from unittest.mock import AsyncMock
from uuid import UUID

import httpx2
import pytest

from luml_runner_protocol import (
    STARTUP_STEER_HEADER,
    Asked,
    Ended,
    Heartbeat,
    Receipt,
    Report,
    Started,
)
from luml_session_runner import runner


@pytest.mark.parametrize(
    ("event", "first"),
    [
        (
            Started(branches={"repo": "prisma/a"}),
            httpx2.Response(200, text="gateway login"),
        ),
        (
            Started(branches={}),
            httpx2.Response(204, headers={STARTUP_STEER_HEADER: "invalid"}),
        ),
        (Heartbeat(), httpx2.Response(202)),
        (
            Asked(kind="question", text="Which epoch?"),
            httpx2.Response(200, text="gateway"),
        ),
        (
            Asked(kind="choice", text="Choose", options=["a", "b"]),
            httpx2.Response(200, json={"refusal": "unexpected"}),
        ),
        (Receipt(kind="read", message_id=UUID(int=2)), httpx2.Response(200)),
        (Receipt(kind="interrupted", message_id=UUID(int=2)), httpx2.Response(200)),
        (Receipt(kind="resumed", message_id=UUID(int=2)), httpx2.Response(200)),
        (Ended(status="stopped"), httpx2.Response(200, json={"refusal": "unexpected"})),
        (
            Ended(status="succeeded", report={"metric": 5}),
            httpx2.Response(202, json={"refusal": "unexpected"}),
        ),
    ],
)
async def test_report_retries_same_event_after_unexpected_success_response(
    monkeypatch: pytest.MonkeyPatch,
    event: Report,
    first: httpx2.Response,
) -> None:
    sent: list[bytes] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        sent.append(request.content)
        return first if len(sent) == 1 else httpx2.Response(204)

    monkeypatch.setattr(runner.asyncio, "sleep", AsyncMock())
    async with httpx2.AsyncClient(
        base_url="https://platform.example", transport=httpx2.MockTransport(respond)
    ) as client:
        response = await runner.report(client, UUID(int=1), event)

    assert response.status_code == 204
    assert sent == [sent[0], sent[0]]
