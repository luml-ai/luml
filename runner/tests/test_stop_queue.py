import asyncio
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import pytest
from luml_prisma.messages import Message

import test_runner
from luml_runner_protocol import Control, Resume, Steer
from luml_session_runner import runner, workspaces
from test_runner import START, Agent

agent = test_runner.agent


@pytest.mark.parametrize("blocked", ["parking", "receipt", "confirmation"])
async def test_stop_preempts_a_blocked_control_on_the_same_key(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, blocked: str
) -> None:
    monkeypatch.setenv(
        "LUML_RUNNER_WAIT_SECONDS", "0" if blocked == "parking" else "600"
    )
    run = uuid4()
    key = agent.registry.agent_id, run
    control = uuid4()
    agent.scenarios(
        {
            "steps": [
                {"delay": 0, "ask": {"kind": "question", "text": "Which month?"}},
                {"delay": 0, "silent": True},
            ]
        }
    )
    queue = agent.queue
    rows = [Message(run, "sessions", None, START.model_dump(mode="json"))]
    waiting = asyncio.Event()
    release = asyncio.Event()
    launched = 0
    launch = runner.Session.launch
    receipt = runner.Session.send_receipts

    def start(session: runner.Session) -> None:
        nonlocal launched
        launched += 1
        launch(session)

    async def offline(session: runner.Session) -> None:
        waiting.set()
        raise workspaces.PushUnavailableError("Git host unavailable")

    async def stalled_receipt(session: runner.Session) -> None:
        if blocked == "receipt" and session.state.resume_id == control:
            waiting.set()
            await release.wait()
        await receipt(session)

    async def confirm(message_id: UUID, outcome: dict[str, str]) -> None:
        if message_id == control and blocked == "confirmation":
            waiting.set()
            await release.wait()

    monkeypatch.setattr(queue, "fetch_messages", AsyncMock(return_value=rows))
    monkeypatch.setattr(queue, "confirm", confirm)
    monkeypatch.setattr(runner.Session, "launch", start)
    monkeypatch.setattr(runner.Session, "send_receipts", stalled_receipt)
    if blocked == "parking":
        monkeypatch.setattr(runner.Session, "push", offline)
        monkeypatch.setattr(runner, "REPORT_RETRY_SECONDS", 600)
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        await queue.poll(tasks)
        await agent.next("started")
        await agent.next("question")
        delivery = (
            Steer(session_id=run, text="Remember this")
            if blocked == "confirmation"
            else Resume(session_id=run, input="June")
        )
        rows.append(
            Message(control, "sessions", str(run), delivery.model_dump(mode="json"))
        )
        await queue.poll(tasks)
        await waiting.wait()
        session = runner.active[key]
        if blocked == "parking":
            while session.state.answer is None:
                await asyncio.sleep(0)
        rows.append(
            Message(
                uuid4(),
                "sessions",
                str(run),
                Control(action="stop", session_id=run).model_dump(mode="json"),
            )
        )
        try:
            await queue.poll(tasks)
            assert (await agent.next("ended"))["status"] == "stopped"
            await session.closed.wait()
            assert not session.runtime.running()
            assert not session.folder.exists()
        finally:
            release.set()
    assert launched == 1
    assert agent.events.empty()
