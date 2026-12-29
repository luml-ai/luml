import asyncio
from unittest.mock import AsyncMock
from uuid import uuid4
from zipfile import ZipFile

import pytest
from luml_prisma.harness import MockHarness
from luml_prisma.memory import pack_folder
from luml_prisma.messages import Message

import test_runner
from luml_runner_protocol import Control, Ended, Probe, Resume
from luml_session_runner import local, runner
from test_runner import COMMAND, START, Agent

agent = test_runner.agent
gated_training = test_runner.gated_training


@pytest.mark.usefixtures("gated_training")
@pytest.mark.parametrize("kind", ["command", "parked", "restarted"])
async def test_snapshot_can_finish_while_no_container_uses_memory(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    monkeypatch.setenv("LUML_RUNNER_WAIT_SECONDS", "0")
    queue = agent.queue
    memory = queue.harness.memory
    memory.mkdir()
    (memory / "note").write_text("remember this")
    run = uuid4()
    key = agent.registry.agent_id, run
    folder = agent.registry.root / "sessions" / run.hex
    command = kind == "command"
    action = COMMAND if command else START
    steps: list[dict[str, object]] = [{"delay": 7200}]
    if not command:
        steps.insert(
            0, {"delay": 0, "ask": {"kind": "question", "text": "Which split?"}}
        )
    agent.scenarios({"steps": steps})
    delivery = Message(
        run, "commands" if command else "sessions", None, action.model_dump(mode="json")
    )
    rows = [delivery]
    monkeypatch.setattr(queue, "fetch_messages", AsyncMock(return_value=rows))
    monkeypatch.setattr(queue, "confirm", AsyncMock())
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        if kind == "restarted":
            original = asyncio.create_task(agent.send(START, run))
            await agent.next("started")
            await agent.next("question")
            while runner.active[key].state.phase != "parked":
                await asyncio.sleep(0.01)
            original.cancel()
            with pytest.raises(asyncio.CancelledError):
                await original
            rows[:] = [
                Message(
                    run, "sessions", None, Probe(session_id=run).model_dump(mode="json")
                )
            ]
        await queue.poll(tasks)
        if kind == "parked":
            await agent.next("started")
            await agent.next("question")
        while key not in runner.active or (
            not (folder / "training").exists()
            if command
            else runner.active[key].state.phase != "parked"
        ):
            await asyncio.sleep(0.01)
        assert not command or local.LocalRuntime(folder).running()
        assert queue.harness.work._active
        assert not queue.harness.work.memory._active
        archive = memory.parent / "backup"
        async with queue.harness.work.memory.updating():
            pack_folder(memory, archive)
            with ZipFile(archive) as snapshot:
                assert snapshot.read("note") == b"remember this"
            if not command:
                resume = tasks.create_task(
                    agent.send(Resume(session_id=run, input="June"))
                )
                await asyncio.sleep(0)
                assert not resume.done()
                assert not local.LocalRuntime(folder).running()
        if not command:
            await agent.next("resumed")
            while not (folder / "training").exists():
                await asyncio.sleep(0.01)
            assert queue.harness.work.memory._active
        (folder / "complete").touch()
        assert (await agent.next("ended"))["status"] == "succeeded"
    assert not queue.harness.work._active
    assert not queue.harness.work.memory._active


@pytest.mark.usefixtures("gated_training")
@pytest.mark.parametrize("finalized", [False, True])
async def test_running_container_is_protected_before_redelivered_snapshot(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, finalized: bool
) -> None:
    agent.scenarios({"steps": [{"delay": 7200}]})
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    queue = agent.queue
    snapshot_started = asyncio.Event()
    transferred = asyncio.Event()
    running: list[bool] = []

    async def snapshot(harness: MockHarness, delivery: Message) -> None:
        snapshot_started.set()
        async with harness.work.memory.updating():
            running.append(local.LocalRuntime(folder).running())
            transferred.set()

    queue.handlers["memory backup"] = snapshot
    rows = [
        Message(uuid4(), "memory backup", "memory", {}),
        Message(run, "sessions", None, Probe(session_id=run).model_dump(mode="json")),
    ]
    monkeypatch.setattr(queue, "fetch_messages", AsyncMock(return_value=rows))
    monkeypatch.setattr(queue, "confirm", AsyncMock())
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        original = asyncio.create_task(agent.send(START, run))
        await agent.next("started")
        while not (folder / "training").exists():
            await asyncio.sleep(0.01)
        original.cancel()
        with pytest.raises(asyncio.CancelledError):
            await original
        if finalized:
            (folder / "outgoing.json").write_text(
                Ended(status="succeeded").model_dump_json()
            )
        await queue.poll(tasks)
        await snapshot_started.wait()
        if not finalized:
            assert not transferred.is_set()
            rows.append(
                Message(
                    uuid4(),
                    "sessions",
                    None,
                    Control(action="stop", session_id=run).model_dump(mode="json"),
                )
            )
            await queue.poll(tasks)
        assert (await agent.next("ended"))["status"] == (
            "succeeded" if finalized else "stopped"
        )
        await transferred.wait()
    assert running == [False]


@pytest.mark.parametrize("parked", [False, True])
async def test_stop_while_waiting_for_memory_never_starts_the_worker(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, parked: bool
) -> None:
    monkeypatch.setenv("LUML_RUNNER_WAIT_SECONDS", "0")
    run = uuid4()
    key = agent.registry.agent_id, run
    queue = agent.queue
    rows = [Message(run, "sessions", None, START.model_dump(mode="json"))]
    monkeypatch.setattr(queue, "fetch_messages", AsyncMock(return_value=rows))
    monkeypatch.setattr(queue, "confirm", AsyncMock())
    agent.scenarios(
        {"steps": [{"delay": 0, "ask": {"kind": "question", "text": "Which split?"}}]}
    )
    async with asyncio.timeout(4), asyncio.TaskGroup() as tasks:
        if parked:
            await queue.poll(tasks)
            await agent.next("started")
            await agent.next("question")
            while runner.active[key].state.phase != "parked":
                await asyncio.sleep(0.01)
            rows.append(
                Message(
                    uuid4(),
                    "sessions",
                    str(run),
                    Resume(session_id=run, input="June").model_dump(mode="json"),
                )
            )
        async with queue.harness.work.memory.updating():
            await queue.poll(tasks)
            while key not in runner.active or (
                parked and not runner.active[key].state.answer
            ):
                await asyncio.sleep(0)
            rows.append(
                Message(
                    uuid4(),
                    "sessions",
                    str(run),
                    Control(action="stop", session_id=run).model_dump(mode="json"),
                )
            )
            await queue.poll(tasks)
            assert (await agent.next("ended"))["status"] == "stopped"
            await runner.active[key].closed.wait()
    assert not queue.harness.work.memory._active
    assert agent.events.empty()
