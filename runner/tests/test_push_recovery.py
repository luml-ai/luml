import asyncio
import os
import shutil
import threading
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx2
import pytest

import test_runner
from luml_runner_protocol import (
    COMMAND_STOP_HEADER,
    Control,
    Ended,
    Probe,
    Resume,
    Run,
    Start,
    Workspace,
)
from luml_session_runner import runner, workspaces
from test_runner import COMMAND, REPO, START, Agent

agent = test_runner.agent
gated_training = test_runner.gated_training
logs = test_runner.logs


@pytest.mark.parametrize("command", [True, False])
@pytest.mark.parametrize("restart", [True, False])
async def test_git_outage_after_completed_work_retries_only_the_push(
    agent: Agent,
    monkeypatch: pytest.MonkeyPatch,
    command: bool,
    restart: bool,
) -> None:
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    count = 0
    original = workspaces.git
    action: Start | Run = START
    if command:
        agent.queue.harness.name = "codex"
        action = COMMAND.model_copy(
            update={"command": "echo training >> times; echo metric 19"}
        )

    def push(
        directory: Path,
        *args: str,
        remote: dict[str, str] | None = None,
        stop: threading.Event | None = None,
    ) -> None:
        nonlocal count
        if args[0] == "push":
            count += 1
            if count <= 4:
                raise workspaces.GitError(
                    "push", "fatal: unable to access repository: returned error: 503"
                )
        original(directory, *args, remote=remote, stop=stop)

    monkeypatch.setattr(workspaces, "git", push)
    monkeypatch.setattr(workspaces, "time", SimpleNamespace(sleep=lambda _: None))
    monkeypatch.setattr(runner, "REPORT_RETRY_SECONDS", 60 if restart else 0)
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        work = tasks.create_task(agent.send(action, run))
        if not command:
            await agent.next("started")
        saved: Ended | None = None
        if restart:
            while not work.done() and (
                count < 3 or not (folder / "outgoing.json").exists()
            ):
                await asyncio.sleep(0.01)
            assert not work.done()
            saved = Ended.model_validate_json((folder / "outgoing.json").read_bytes())
            assert saved.status == "succeeded"
            work.cancel()
            with pytest.raises(asyncio.CancelledError):
                await work
            tasks.create_task(agent.send(Probe(session_id=run), run))
        event = await agent.next("ended")
        assert event["status"] == "succeeded"
        assert event["report"] == (
            {"metric": 19} if command else {"account": "Training complete"}
        )
        if saved:
            assert event["event_id"] == str(saved.event_id)
    assert count == 5
    await agent.send(Probe(session_id=run), run)
    assert agent.events.empty()
    if command:
        assert (agent.registry.path(REPO.key) / "times").read_text() == "training\n"


@pytest.mark.parametrize("permanent", [False, True])
async def test_stop_and_permanent_refusal_do_not_wait_for_more_pushes(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, permanent: bool
) -> None:
    run = uuid4()
    waiting = asyncio.Event()
    pushes = 0
    original = workspaces.git
    loop = asyncio.get_running_loop()

    def refuse(
        directory: Path,
        *args: str,
        remote: dict[str, str] | None = None,
        stop: threading.Event | None = None,
    ) -> None:
        nonlocal pushes
        if args[0] != "push":
            original(directory, *args, remote=remote, stop=stop)
            return
        pushes += 1
        if permanent:
            raise workspaces.GitError("push", "fatal: authentication failed")
        if pushes == 3:
            loop.call_soon_threadsafe(waiting.set)
        raise workspaces.GitError("push", "returned error: 503")

    monkeypatch.setattr(workspaces, "git", refuse)
    monkeypatch.setattr(workspaces, "time", SimpleNamespace(sleep=lambda _: None))
    monkeypatch.setattr(runner, "REPORT_RETRY_SECONDS", 600)
    async with asyncio.timeout(8), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, run))
        await agent.next("started")
        if not permanent:
            await waiting.wait()
            await agent.send(Control(action="stop", session_id=run))
        result = await agent.next("ended")
        assert result["status"] == ("failed" if permanent else "stopped")
        if permanent:
            assert "needs a login" in str(result["reason"])
    assert pushes == (1 if permanent else 3)
    assert agent.registry.path(REPO.key).is_dir()


@pytest.mark.parametrize("restart", [False, True])
async def test_parking_retries_temporary_push_failure_without_losing_the_answer(
    agent: Agent,
    monkeypatch: pytest.MonkeyPatch,
    restart: bool,
) -> None:
    monkeypatch.setenv("LUML_RUNNER_WAIT_SECONDS", "0")
    run = uuid4()
    key = agent.registry.agent_id, run
    agent.scenarios(
        {"steps": [{"delay": 0, "ask": {"kind": "question", "text": "Which month?"}}]}
    )
    original = workspaces.git
    tries = 0

    def push(
        directory: Path,
        *args: str,
        remote: dict[str, str] | None = None,
        stop: threading.Event | None = None,
    ) -> None:
        nonlocal tries
        if args[0] == "push":
            tries += 1
            if tries <= 3:
                raise workspaces.GitError("push", "fatal: connection reset")
        original(directory, *args, remote=remote, stop=stop)

    monkeypatch.setattr(workspaces, "git", push)
    monkeypatch.setattr(workspaces, "time", SimpleNamespace(sleep=lambda _: None))
    monkeypatch.setattr(runner, "REPORT_RETRY_SECONDS", 60 if restart else 0.1)
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        work = tasks.create_task(agent.send(START, run))
        await agent.next("started")
        await agent.next("question")
        while tries < 3:
            await asyncio.sleep(0.01)
        assert not work.done()
        if restart:
            work.cancel()
            with pytest.raises(asyncio.CancelledError):
                await work
            tasks.create_task(agent.send(Probe(session_id=run), run))
            while (
                key not in runner.active
                or runner.active[key].state.phase == "preparing"
            ):
                await asyncio.sleep(0.01)
        await agent.send(Resume(session_id=run, input="January"))
        await agent.next("resumed")
        assert (await agent.next("ended"))["status"] == "succeeded"
    assert tries == 5
    assert agent.events.empty()


@pytest.mark.usefixtures("gated_training")
async def test_stopping_heartbeat_leaves_the_active_measurement_running(
    agent: Agent, logs: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    run = uuid4()
    key = agent.registry.agent_id, run
    folder = agent.registry.root / "sessions" / run.hex
    agent.scenarios({"steps": [{"delay": 7200}], "report": {"metric": 0.95}})
    action = COMMAND.model_copy(update={"context": {"prisma": {"type": "tree_search"}}})
    post = httpx2.AsyncClient.post

    async def stopping(
        client: httpx2.AsyncClient, url: str, *, json: test_runner.Event
    ) -> httpx2.Response:
        if json["kind"] == "heartbeat":
            return httpx2.Response(
                204,
                headers={COMMAND_STOP_HEADER: "1"},
                request=client.build_request("POST", url),
            )
        return await post(client, url, json=json)

    monkeypatch.setattr(httpx2.AsyncClient, "post", stopping)
    async with asyncio.timeout(8), asyncio.TaskGroup() as tasks:
        work = tasks.create_task(agent.send(action, run))
        while not (folder / "training").exists():
            await asyncio.sleep(0.01)
        session = runner.active[key]
        await session.heartbeat()
        assert session.state.phase == "running"
        assert not work.done()
        (folder / "complete").touch()
        assert (await agent.next("ended"))["status"] == "stopped"
    assert "Training finished" in logs[-1]
    assert "Pushed to" in logs[-1]


@pytest.mark.parametrize("stage", ["clone", "fork", "parking", "publish", "stop"])
async def test_stop_finishes_while_workspace_operation_is_unresponsive(
    agent: Agent, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    run = uuid4()
    blocked = tmp_path / "blocked"
    release = tmp_path / "release"
    operation = "clone" if stage == "clone" else "push"
    binary = shutil.which("git", path=os.defpath)
    assert binary
    wrapper = tmp_path / "git"
    condition = "true" if stage == "fork" else f'[ "$3" = "{operation}" ]'
    wrapper.write_text(
        "#!/bin/sh\n"
        f"if {condition}; then\n"
        f'  echo "$$" >> "{blocked}"\n'
        f'  while [ ! -e "{release}" ]; do sleep 0.05; done\n'
        "fi\n"
        f'exec "{binary}" "$@"\n'
    )
    wrapper.chmod(0o700)
    if stage == "fork":
        agent.registry.checkout(REPO, {})
        child = Workspace(key="child", parent=REPO.key)
        action = START.model_copy(update={"workspaces": [child]})
        monkeypatch.setattr(workspaces, "sys", SimpleNamespace(executable=str(wrapper)))
    else:
        action = START
        monkeypatch.setattr(os, "defpath", f"{tmp_path}:{os.defpath}")
    monkeypatch.setattr(workspaces, "STOP_GRACE_SECONDS", 0)
    if stage == "parking":
        monkeypatch.setenv("LUML_RUNNER_WAIT_SECONDS", "0")
        agent.scenarios(
            {"steps": [{"delay": 0, "ask": {"kind": "question", "text": "Which?"}}]}
        )
    elif stage == "stop":
        agent.scenarios({"steps": [{"delay": 7200}]})

    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        work = tasks.create_task(agent.send(action, run))
        try:
            if stage not in ("clone", "fork"):
                await agent.next("started")
            if stage == "parking":
                await agent.next("question")
            if stage == "stop":
                await agent.send(Control(action="stop", session_id=run))
            while not blocked.exists() and not work.done():
                await asyncio.sleep(0.01)
            assert blocked.exists()
            if stage != "stop":
                tasks.create_task(agent.send(Control(action="stop", session_id=run)))
            async with asyncio.timeout(4):
                assert (await agent.next("ended"))["status"] == "stopped"
                await work
            if stage == "fork":
                assert not agent.registry.path("child").exists()
            assert len(blocked.read_text().splitlines()) == 1
            with pytest.raises(ProcessLookupError):
                os.kill(int(blocked.read_text()), 0)
        finally:
            release.touch()
    assert agent.events.empty()
