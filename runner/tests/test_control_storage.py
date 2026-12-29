import asyncio
import signal
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx2
import pytest
from luml_prisma.messages import Message

import test_runner
from luml_runner_protocol import STARTUP_STEER_HEADER, Control, Steer
from luml_session_runner import runner
from luml_session_runner.files import read_inputs
from test_runner import START, Agent, Event

agent = test_runner.agent
logs = test_runner.logs


def fail_writes(
    monkeypatch: pytest.MonkeyPatch, target: Path, *, permanent: bool
) -> list[Path]:
    publish = runner.publish
    failed: list[Path] = []

    def store(path: Path, text: str, *, durable: bool = False) -> None:
        if path == target and (permanent or not failed):
            failed.append(path)
            raise OSError("Temporary storage outage")
        publish(path, text, durable=durable)

    monkeypatch.setattr(runner, "publish", store)
    return failed


@pytest.mark.parametrize("permanent", [False, True])
async def test_startup_steer_storage_failure_cannot_strand_a_session(
    agent: Agent, logs: list[str], monkeypatch: pytest.MonkeyPatch, permanent: bool
) -> None:
    run, steer = uuid4(), uuid4()
    queue = agent.queue
    start = Message(run, "sessions", None, START.model_dump(mode="json"))
    rows = [start]
    post = httpx2.AsyncClient.post
    replies: dict[UUID, str] = {}
    confirmed = asyncio.Event()

    async def started(
        client: httpx2.AsyncClient, url: str, *, json: Event
    ) -> httpx2.Response:
        response = await post(client, url, json=json)
        if json["kind"] == "started":
            response.headers[STARTUP_STEER_HEADER] = str(steer)
        return response

    async def confirm(message_id: UUID, outcome: dict[str, str]) -> None:
        replies[message_id] = outcome["status"]
        if message_id == steer:
            confirmed.set()

    monkeypatch.setattr(httpx2.AsyncClient, "post", started)
    monkeypatch.setattr(queue, "fetch_messages", AsyncMock(return_value=rows))
    monkeypatch.setattr(queue, "confirm", confirm)
    folder = agent.registry.root / "sessions" / run.hex
    path = folder / "inputs" / f"{steer}.txt"
    failed = fail_writes(monkeypatch, path, permanent=permanent)
    async with asyncio.timeout(6), asyncio.TaskGroup() as tasks:
        await queue.poll(tasks)
        await agent.next("started")
        direction = Steer(session_id=run, text="Use the held-out split")
        rows.append(
            Message(steer, "sessions", str(run), direction.model_dump(mode="json"))
        )
        await queue.poll(tasks)
        await confirmed.wait()
        assert failed
        assert replies[steer] == ("failed" if permanent else "done")
        if not permanent:
            assert (await agent.next("read"))["message_id"] == str(steer)
        ended = await agent.next("ended")
        if permanent:
            assert ended["status"] == "failed"
            assert "direction" in str(ended["reason"])
        else:
            assert ended["status"] == "succeeded"
    assert replies[run] == "done"
    assert logs[-1].count(direction.text) == (0 if permanent else 1)
    assert agent.events.empty()


@pytest.mark.parametrize("permanent", [False, True])
async def test_interrupt_receipt_write_failure_never_leaves_a_silent_pause(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, permanent: bool
) -> None:
    run, interrupt = uuid4(), uuid4()
    agent.scenarios({"steps": [{"delay": 7200}]})
    async with asyncio.timeout(6), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, run))
        await agent.next("started")
        session = runner.active[agent.registry.agent_id, run]
        send = AsyncMock(wraps=session.runtime.send_signal)
        monkeypatch.setattr(session.runtime, "send_signal", send)
        receipt = session.folder / "receipts" / f"0-{interrupt}.json"
        failed = fail_writes(monkeypatch, receipt, permanent=permanent)
        action = Control(action="interrupt", session_id=run)
        if permanent:
            with pytest.raises(OSError, match="storage outage"):
                await agent.send(action, interrupt)
            assert not session.state.interrupted
            while session.state.undo_interrupt:
                await asyncio.sleep(0.01)
            assert [call.args[0] for call in send.await_args_list] == [
                signal.SIGSTOP,
                signal.SIGCONT,
            ]
        else:
            await agent.send(action, interrupt)
            assert (await agent.next("interrupted"))["message_id"] == str(interrupt)
            send.assert_awaited_once_with(signal.SIGSTOP)
        assert failed
        saved = runner.State.model_validate_json(
            (session.folder / "state.json").read_bytes()
        )
        assert saved.interrupted is not permanent
        await agent.send(Control(action="stop", session_id=run))
        assert (await agent.next("ended"))["status"] == "stopped"
    assert agent.events.empty()


async def test_consumed_steer_is_not_rewritten_after_a_lost_sync_reply(
    agent: Agent, logs: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    run, steer = uuid4(), uuid4()
    agent.scenarios({"steps": [{"delay": 7200}]})
    direction = Steer(session_id=run, text="Use the held-out split")
    folder = agent.registry.root / "sessions" / run.hex
    target = folder / "inputs" / f"{steer}.txt"
    publish = runner.publish
    delivered: list[str] = []

    def store(path: Path, text: str, *, durable: bool = False) -> None:
        publish(path, text, durable=durable)
        if path == target:
            delivered.append(read_inputs(folder, terminal=False))
            raise OSError("Lost sync reply")

    monkeypatch.setattr(runner, "publish", store)
    async with asyncio.timeout(6), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, run))
        await agent.next("started")
        await agent.send(direction, steer)
        await agent.send(direction, steer)
        assert (await agent.next("read"))["message_id"] == str(steer)
        await agent.send(Control(action="stop", session_id=run))
        assert (await agent.next("ended"))["status"] == "stopped"
    assert delivered == [direction.text]
    assert logs[-1].count(direction.text) == 1
    assert agent.events.empty()
