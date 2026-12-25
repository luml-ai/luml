import asyncio
import signal
from pathlib import Path
from uuid import uuid4

import pytest

import test_runner
from luml_runner_protocol import Control, Probe, Resume
from luml_session_runner import files, local, runner
from luml_session_runner.files import read_inputs
from test_runner import START, Agent

agent = test_runner.agent
gated_training = test_runner.gated_training
logs = test_runner.logs


@pytest.mark.usefixtures("gated_training")
@pytest.mark.parametrize("restart", [False, True])
async def test_resume_consumed_before_signal_reply_is_not_replayed(
    agent: Agent, logs: list[str], monkeypatch: pytest.MonkeyPatch, restart: bool
) -> None:
    run = uuid4()
    resume_id = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    agent.scenarios({"steps": [{"delay": 7200}]})
    agent.queue.harness.secrets["DATA_KEY"] = "resume-private"
    resume = Resume(session_id=run, input="Continue with resume-private")
    consumed = asyncio.Event()
    send = local.LocalRuntime.send_signal

    async def lost_reply(runtime: local.LocalRuntime, action: signal.Signals) -> None:
        await send(runtime, action)
        if action == signal.SIGCONT and not consumed.is_set():
            assert (
                read_inputs(folder, terminal=False)
                == "Continue with [REDACTED:DATA_KEY]"
            )
            consumed.set()
            if restart:
                await asyncio.Future[None]()
            raise OSError("Lost resume reply")

    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        work = tasks.create_task(agent.send(START, run))
        await agent.next("started")
        while not (folder / "training").exists():
            await asyncio.sleep(0.01)
        await agent.send(Control(action="interrupt", session_id=run))
        await agent.next("interrupted")
        monkeypatch.setattr(local.LocalRuntime, "send_signal", lost_reply)
        delivery = tasks.create_task(agent.send(resume, resume_id))
        await consumed.wait()
        if restart:
            delivery.cancel()
            work.cancel()
            for task in (delivery, work):
                with pytest.raises(asyncio.CancelledError):
                    await task
            tasks.create_task(agent.send(Probe(session_id=run), run))
        else:
            await delivery
        assert (await agent.next("resumed"))["message_id"] == str(resume_id)
        await agent.send(resume, resume_id)
        (folder / "complete").touch()
        assert (await agent.next("ended"))["status"] == "succeeded"
    assert logs[-1].count("Continue with [REDACTED:DATA_KEY]") == 1
    assert "resume-private" not in logs[-1]


@pytest.mark.usefixtures("gated_training")
@pytest.mark.parametrize("failure", [OSError, ValueError])
async def test_resume_retries_unavailable_runtime_without_ending_work(
    agent: Agent,
    logs: list[str],
    monkeypatch: pytest.MonkeyPatch,
    failure: type[Exception],
) -> None:
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    agent.scenarios({"steps": [{"delay": 7200}]})
    attempts = 0
    send = local.LocalRuntime.send_signal

    async def outage(runtime: local.LocalRuntime, action: signal.Signals) -> None:
        nonlocal attempts
        if action == signal.SIGCONT:
            attempts += 1
            if attempts <= 2:
                raise failure("Runtime unavailable")
        await send(runtime, action)

    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, run))
        await agent.next("started")
        while not (folder / "training").exists():
            await asyncio.sleep(0.01)
        await agent.send(Control(action="interrupt", session_id=run))
        await agent.next("interrupted")
        monkeypatch.setattr(local.LocalRuntime, "send_signal", outage)
        await agent.send(Resume(session_id=run, input="resume the same job"))
        await agent.next("resumed")
        assert attempts == 3
        assert local.LocalRuntime(folder).running()
        (folder / "complete").touch()
        assert (await agent.next("ended"))["status"] == "succeeded"
    assert logs[-1].count("resume the same job") == 1


@pytest.mark.usefixtures("gated_training")
@pytest.mark.parametrize("failure", [OSError, ValueError])
async def test_recovering_a_pause_retries_the_runtime_without_killing_the_job(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, failure: type[Exception]
) -> None:
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    agent.scenarios({"steps": [{"delay": 7200}]})
    attempts = 0
    restored = asyncio.Event()
    send = local.LocalRuntime.send_signal

    async def unavailable(runtime: local.LocalRuntime, action: signal.Signals) -> None:
        nonlocal attempts
        if action == signal.SIGSTOP:
            attempts += 1
            if attempts == 1:
                raise failure("Lost runtime reply")
        await send(runtime, action)
        if action == signal.SIGSTOP:
            restored.set()

    async with asyncio.timeout(7), asyncio.TaskGroup() as tasks:
        work = tasks.create_task(agent.send(START, run))
        await agent.next("started")
        while not (folder / "training").exists():
            await asyncio.sleep(0.01)
        await agent.send(Control(action="interrupt", session_id=run))
        await agent.next("interrupted")
        work.cancel()
        with pytest.raises(asyncio.CancelledError):
            await work
        monkeypatch.setattr(local.LocalRuntime, "send_signal", unavailable)
        recovered = tasks.create_task(agent.send(Probe(session_id=run), run))
        await asyncio.wait(
            [recovered, tasks.create_task(restored.wait())],
            return_when=asyncio.FIRST_COMPLETED,
        )
        assert not recovered.done()
        assert attempts == 2
        assert local.LocalRuntime(folder).running()
        await agent.send(Resume(session_id=run, input="continue"))
        await agent.next("resumed")
        (folder / "complete").touch()
        assert (await agent.next("ended"))["status"] == "succeeded"


@pytest.mark.usefixtures("gated_training")
async def test_multiple_resumes_reach_the_worker_in_order_before_a_turn(
    agent: Agent, logs: list[str]
) -> None:
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    agent.scenarios({"steps": [{"delay": 7200}]})
    agent.queue.harness.secrets["DATA_KEY"] = "resume-private"
    async with asyncio.timeout(8), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, run))
        await agent.next("started")
        while not (folder / "training").exists():
            await asyncio.sleep(0.01)
        for text in ("first resume-private", "second", "third"):
            await agent.send(Control(action="interrupt", session_id=run))
            await agent.next("interrupted")
            await agent.send(Resume(session_id=run, input=text))
            await agent.next("resumed")
        (folder / "complete").touch()
        assert (await agent.next("ended"))["status"] == "succeeded"
    assert logs[-1].count("first [REDACTED:DATA_KEY]\nsecond\nthird\n") == 1
    assert "resume-private" not in logs[-1]


def test_reading_a_resume_does_not_remove_a_newer_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    resume = tmp_path / "resume"
    resume.write_text("first")
    emit = files.emit

    def advance(folder: Path, text: str, *, terminal: bool) -> None:
        if text == "first":
            files.publish(resume, "second")
        emit(folder, text, terminal=terminal)

    monkeypatch.setattr(files, "emit", advance)
    assert read_inputs(tmp_path, terminal=False) == "first"
    assert read_inputs(tmp_path, terminal=False) == "second"
    assert read_inputs(tmp_path, terminal=False) == ""
    assert (tmp_path / "events").read_text() == "first\nsecond\n"


@pytest.mark.parametrize("outcome", ["lost", "error", "report"])
async def test_exited_replacement_is_not_relaunched_after_lost_resume_reply(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    monkeypatch.setenv("LUML_RUNNER_WAIT_SECONDS", "0")
    run, resume_id = uuid4(), uuid4()
    key = agent.registry.agent_id, run
    answer = Resume(session_id=run, input="February")
    counter = agent.registry.path(START.workspaces[0].key) / "attempts"
    launched = asyncio.Event()
    agent.scenarios(
        {"steps": [{"delay": 0, "ask": {"kind": "question", "text": "Which month?"}}]}
    )
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        work = tasks.create_task(agent.send(START, run))
        await agent.next("started")
        await agent.next("question")
        session = runner.active[key]
        while session.state.phase != "parked":
            await asyncio.sleep(0.01)
        launch = session.launch_once

        async def lose_reply() -> None:
            await launch()
            launched.set()
            await asyncio.Future[None]()

        monkeypatch.setattr(session, "launch_once", lose_reply)
        script = "echo run >> attempts; "
        if outcome == "report":
            script += (
                """printf '{"account":"trained"}' > "$1/report.json"; """
                """printf '%s' "$2" > "$1/turn" """
            )
        else:
            script += "exit 9"
        launches: list[Path] = []

        def command(folder: Path) -> list[str]:
            launches.append(folder)
            return ["/bin/sh", "-c", script, "worker", str(folder), str(run)]

        monkeypatch.setattr(runner, "command", command)
        delivery = tasks.create_task(agent.send(answer, resume_id))
        await launched.wait()
        while session.runtime.running():
            await asyncio.sleep(0.01)
        assert counter.read_text() == "run\n"
        status = session.folder / "exit"
        assert status.read_text() == ("0" if outcome == "report" else "9")
        if outcome == "lost":
            status.unlink()
        delivery.cancel()
        work.cancel()
        for task in (delivery, work):
            with pytest.raises(asyncio.CancelledError):
                await task
        tasks.create_task(agent.send(Probe(session_id=run), run))
        assert (await agent.next("resumed"))["message_id"] == str(resume_id)
        ended = await agent.next("ended")
        assert launches == [session.folder]
        assert counter.read_text() == "run\n"
        if outcome == "report":
            assert ended["status"] == "succeeded"
            assert ended["report"] == {"account": "trained"}
        else:
            assert ended["status"] == "failed"
            assert ended["reason"] == (
                "Process exited with status 9"
                if outcome == "error"
                else "Session process was lost"
            )
    assert agent.events.empty()
