import asyncio
import base64
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import termios
import threading
import time
import tracemalloc
from collections.abc import AsyncIterator
from functools import partial
from importlib import reload
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid4

import httpx2
import psutil
import pytest
from luml.artifacts.skill import pack_skill
from luml_prisma.client import Identity, WorkAccess
from luml_prisma.harness import MockHarness
from luml_prisma.messages import Message, MessageQueue
from pydantic import ValidationError
from websockets.asyncio.server import ServerConnection, serve

from claude_api import Reply, messages
from luml_runner_protocol import (
    SESSION_LOST,
    Asked,
    Attach,
    Control,
    Ended,
    GitIdentity,
    ImageUpdate,
    LogUpload,
    Probe,
    Release,
    ReportForm,
    ReportRefused,
    Resume,
    Run,
    SessionTexts,
    Start,
    Steer,
    Workspace,
    sessions,
)
from luml_session_runner import (
    local,
    runner,
    skills as skills_module,
    workspaces,
)
from luml_session_runner.access import Access
from luml_session_runner.redaction import Redactor
from luml_session_runner.scripted import MEASUREMENT_BLOCK, Scenario, measurement
from luml_session_runner.terminal import FRAME_SIZE
from luml_session_runner.workspaces import GitError

REPO = Workspace(key="src", repository="https://example.com/model", branch="main")
START = Start(
    prompt="Train",
    workspaces=[REPO],
    harness="scripted",
    work_id=uuid4(),
    report_schema=ReportForm(examples=[{"account": "Training complete"}]),
    context={
        "prisma": {"task": "a", "type": "tree_search", "unit": 2, "kind": "attempt"}
    },
)
COMMAND = Run(
    command="do not execute",
    workspace=REPO,
    report_schema=ReportForm(examples=[{"metric": 0.95}]),
)
IDENTITY = GitIdentity(name="Orbie Trainer", email="orbie@agents.example.com")
IDENTITY_ENVIRONMENT = {
    "GIT_AUTHOR_NAME": IDENTITY.name,
    "GIT_AUTHOR_EMAIL": IDENTITY.email,
    "GIT_COMMITTER_NAME": IDENTITY.name,
    "GIT_COMMITTER_EMAIL": IDENTITY.email,
}
type Action = Attach | Start | Run | Steer | Control | Resume | Probe | Release
type Event = dict[str, object]


class Agent:
    def __init__(self, path: Path, queue: MessageQueue) -> None:
        self.path = path
        self.queue = queue
        self.events: asyncio.Queue[Event] = asyncio.Queue()

    def scenarios(self, *rules: dict[str, object]) -> None:
        self.path.write_text(json.dumps(rules))

    @property
    def registry(self) -> runner.WorkspaceRegistry:
        return runner.agent(self.queue.harness)[1]

    async def send(self, action: Action, message_id: UUID | None = None) -> None:
        name = "commands" if isinstance(action, Run) else "sessions"
        message = Message(
            message_id or uuid4(), name, None, action.model_dump(mode="json")
        )
        await self.queue.handlers[name](self.queue.harness, message)

    async def next(self, kind: str) -> Event:
        event = await self.events.get()
        assert event["kind"] == kind
        return event

    async def sweep(self) -> None:
        sweep = runner.Sweep()
        await sweep(self.queue.harness, [])
        if sweep.log_worker is not None:
            await sweep.log_worker
        if sweep.image_worker is not None:
            await sweep.image_worker


@pytest.fixture
async def agent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[Agent]:
    remote = tmp_path / "model.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", remote], check=True)
    subprocess.run(
        ["git", "fast-import", "--quiet"],
        cwd=remote,
        check=True,
        input=b"commit refs/heads/main\n"
        b"committer Test <test@example.com> 1000000000 +0000\n"
        b"data 4\nseed\nM 100644 inline model.py\ndata 7\nseed=1\n\n",
    )
    (tmp_path / "repositories.json").write_text(
        json.dumps({REPO.repository: str(remote)})
    )
    path = tmp_path / "scenarios.json"
    monkeypatch.setenv("LUML_MOCK_SCENARIOS", str(path))
    identity = Identity("http://localhost", "pair_test", uuid4())
    identity.save(tmp_path / "identity.json")
    harness = MockHarness("scripted", {}, tmp_path / "memory")
    harness.open_work = AsyncMock(
        return_value=WorkAccess("http://localhost", "work_test", uuid4(), uuid4())
    )

    async def report(
        client: httpx2.AsyncClient, url: str, *, json: Event
    ) -> httpx2.Response:
        request = client.build_request("POST", url)
        assert request.headers["authorization"] == "Bearer pair_test"
        assert request.url.path.startswith("/v1/pe/runner/")
        agent.events.put_nowait(json)
        return httpx2.Response(204, request=request)

    monkeypatch.setattr(httpx2.AsyncClient, "post", report)
    monkeypatch.setattr(
        httpx2.AsyncClient,
        "put",
        AsyncMock(
            return_value=httpx2.Response(
                204, request=httpx2.Request("PUT", "http://localhost")
            )
        ),
    )
    agent = Agent(path, MessageQueue(httpx2.AsyncClient(), harness, 1))
    agent.scenarios({"steps": []})
    yield agent
    await agent.sweep()
    await agent.queue.client.aclose()


def unstamped(log: bytes) -> str:
    return re.sub(r"\[runner \d\d:\d\d:\d\d\]", "[runner]", log.decode())


def harness_output(log: bytes) -> bytes:
    return b"".join(
        line
        for line in log.splitlines(keepends=True)
        if not line.startswith(b"[runner ")
    )


def harness_text(log: str) -> str:
    return harness_output(log.encode()).decode()


async def test_entry_points_workspaces_commands_and_release(agent: Agent) -> None:
    await agent.send(START)
    first = await agent.next("started")
    assert isinstance(first["branches"], dict)
    assert set(first["branches"]) == {"src"}
    assert (await agent.next("ended"))["report"] == {"account": "Training complete"}
    await agent.send(COMMAND)
    assert (await agent.next("ended"))["report"] == {"metric": 0.95}
    child = Workspace(key="child", parent="src")
    await agent.send(START.model_copy(update={"workspaces": [REPO, child]}))
    other = await agent.next("started")
    branches = other["branches"]
    assert isinstance(branches, dict)
    assert {"src": branches["src"]} == first["branches"]
    assert branches["child"] != branches["src"]
    await agent.next("ended")
    await agent.send(Release(keys=["src", "child"]))
    await agent.send(COMMAND.model_copy(update={"workspace": child}))
    assert (await agent.next("ended"))["status"] == "failed"
    assert not (agent.path.parent / "src").exists()


async def test_parent_survives_runner_restart_until_release(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    await agent.send(START)
    await agent.next("started")
    await agent.next("ended")
    reload(runner)
    child = Workspace(key="child", parent=REPO.key)
    with monkeypatch.context() as other_agent:
        identity = Identity("http://localhost", "pair_test", uuid4())
        other_agent.setattr(Identity, "load", lambda path: identity)
        await agent.send(COMMAND.model_copy(update={"workspace": child}))
        assert (await agent.next("ended"))["reason"] == "Parent workspace not found"
        await agent.send(Release(keys=[REPO.key]))
    await agent.send(START.model_copy(update={"workspaces": [child]}))
    await agent.next("started")
    assert (await agent.next("ended"))["status"] == "succeeded"
    await agent.send(Release(keys=[REPO.key, child.key]))
    reload(runner)
    await agent.send(COMMAND.model_copy(update={"workspace": child}))
    assert (await agent.next("ended"))["status"] == "failed"


@pytest.mark.parametrize("options", [[], ["A", "B"]])
async def test_only_matching_session_waits_and_reads_at_next_step(
    agent: Agent, options: list[str]
) -> None:
    kind = "choice" if options else "question"
    agent.scenarios(
        {
            "match": {"task": "a", "unit": 2},
            "steps": [
                {
                    "delay": 0,
                    "ask": {"kind": kind, "text": "Which?", "options": options},
                },
                {"delay": 0, "output": "Continuing"},
            ],
        },
        {"steps": []},
    )
    session_id = uuid4()
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, session_id))
        await agent.next("started")
        question = await agent.next(kind)
        assert question["options"] == options
        steer_id = uuid4()
        await agent.send(Steer(session_id=session_id, text="Measure"), steer_id)
        await agent.send(START.model_copy(update={"context": {"unknown": {"unit": 2}}}))
        await agent.next("started")
        assert (await agent.next("ended"))["status"] == "succeeded"
        await agent.send(Resume(session_id=session_id, input="A"))
        await agent.next("resumed")
        assert (await agent.next("read"))["message_id"] == str(steer_id)
        await agent.next("ended")
    with pytest.raises(ValueError, match="not running"):
        await agent.send(Control(session_id=session_id, action="stop"))


async def test_silence_interrupt_resume_stop(agent: Agent) -> None:
    agent.scenarios({"steps": [{"delay": 0, "silent": True}]})
    session_id = uuid4()
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, session_id))
        await agent.next("started")
        await agent.send(Control(action="interrupt", session_id=session_id))
        await agent.next("interrupted")
        await agent.send(Resume(session_id=session_id, input="continue"))
        await agent.next("resumed")
        await agent.send(Control(action="stop", session_id=session_id))
        assert (await agent.next("ended"))["status"] == "stopped"


@pytest.mark.parametrize("action", [START, COMMAND])
async def test_long_runs_send_heartbeats(
    agent: Agent, action: Start | Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "HEARTBEAT_SECONDS", 0.001)
    agent.scenarios({"steps": [{"delay": 3600}]})
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        task = tasks.create_task(agent.send(action))
        if isinstance(action, Start):
            await agent.next("started")
        await agent.next("heartbeat")
        await agent.next("heartbeat")
        task.cancel()


async def test_stop_does_not_wait_for_a_stalled_heartbeat(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent.scenarios({"steps": [{"delay": 7200}]})
    run = uuid4()
    runtime = runner.LocalRuntime(agent.registry.root / "sessions" / run.hex)
    post = httpx2.AsyncClient.post
    stalled = asyncio.Event()

    async def stall_heartbeat(
        client: httpx2.AsyncClient, url: str, *, json: Event
    ) -> httpx2.Response:
        if json["kind"] == "heartbeat":
            stalled.set()
            await asyncio.Event().wait()
        return await post(client, url, json=json)

    monkeypatch.setattr(httpx2.AsyncClient, "post", stall_heartbeat)
    monkeypatch.setattr(runner, "HEARTBEAT_SECONDS", 0.001)
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, run))
        await agent.next("started")
        await stalled.wait()
        assert runtime.running()
        await agent.send(Control(action="stop", session_id=run))
        assert not runtime.running()
        assert (await agent.next("ended"))["status"] == "stopped"


@pytest.mark.parametrize("kind", ["started", "question", "ended"])
async def test_stop_during_report_retry(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    run = uuid4()
    runtime = runner.LocalRuntime(agent.registry.root / "sessions" / run.hex)
    if kind == "question":
        agent.scenarios(
            {"steps": [{"delay": 0, "ask": {"kind": "question", "text": "Next?"}}]}
        )
    post = httpx2.AsyncClient.post
    retrying = asyncio.Event()
    release = asyncio.Event()
    attempts: list[Event] = []

    async def stall_retry(
        client: httpx2.AsyncClient, url: str, *, json: Event
    ) -> httpx2.Response:
        if json["kind"] == kind and json.get("status") != "stopped":
            attempts.append(json)
            if len(attempts) == 1:
                raise httpx2.ReadError("Lost reply")
            retrying.set()
            await release.wait()
            request = client.build_request("POST", url)
            if kind == "ended":
                return httpx2.Response(200, json={"refusal": "Fix it"}, request=request)
            return httpx2.Response(204, request=request)
        return await post(client, url, json=json)

    monkeypatch.setattr(httpx2.AsyncClient, "post", stall_retry)
    async with asyncio.timeout(8), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, run))
        if kind != "started":
            await agent.next("started")
        await retrying.wait()
        assert runtime.running()
        await agent.send(Control(action="stop", session_id=run))
        assert not runtime.running()
        release.set()
        assert (await agent.next("ended"))["status"] == "stopped"
    assert len(attempts) == 2
    assert attempts[0] == attempts[1]
    assert agent.events.empty()


@pytest.mark.parametrize("kind", ["question", "ended"])
async def test_interrupt_during_report_delivery(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    run = uuid4()
    runtime = runner.LocalRuntime(agent.registry.root / "sessions" / run.hex)
    if kind == "question":
        agent.scenarios(
            {"steps": [{"delay": 0, "ask": {"kind": "question", "text": "Next?"}}]}
        )
    post = httpx2.AsyncClient.post
    stalled = asyncio.Event()
    release = asyncio.Event()

    async def hold_reply(
        client: httpx2.AsyncClient, url: str, *, json: Event
    ) -> httpx2.Response:
        if json["kind"] == "question":
            await post(client, url, json=json)
            await asyncio.Event().wait()
        if json["kind"] == kind:
            stalled.set()
            await release.wait()
        return await post(client, url, json=json)

    monkeypatch.setattr(httpx2.AsyncClient, "post", hold_reply)
    async with asyncio.timeout(8), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, run))
        await agent.next("started")
        if kind == "question":
            await agent.next("question")
        else:
            await stalled.wait()
        pid = int(runtime.marker.read_text().split()[-1])
        await agent.send(Control(action="interrupt", session_id=run))
        await agent.next("interrupted")
        while psutil.Process(pid).status() != psutil.STATUS_STOPPED:
            await asyncio.sleep(0.01)
        release.set()
        if kind == "question":
            await agent.send(Resume(session_id=run, input="Continue"))
            await agent.next("resumed")
            await agent.send(Resume(session_id=run, input="June"))
            await agent.next("resumed")
        assert (await agent.next("ended"))["status"] == "succeeded"
    assert agent.events.empty()


async def test_failure_and_unreadable_report(agent: Agent) -> None:
    agent.scenarios({"steps": [{"delay": 0, "fail": "Training failed"}]})
    await agent.send(COMMAND)
    failure = await agent.next("ended")
    assert failure["status"] == "failed"
    assert failure["reason"] == "Training failed"
    agent.scenarios({"steps": [], "report": {"proposals": "invalid"}})
    await agent.send(START)
    await agent.next("started")
    assert (await agent.next("ended"))["report"] == {"proposals": "invalid"}
    agent.scenarios({"steps": [{"delay": -1}]})
    await agent.send(COMMAND)
    assert (await agent.next("ended"))["reason"] == "Invalid mock scenario file"


async def test_records_only_with_work_token(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    work = WorkAccess("http://localhost", "work_test", uuid4(), uuid4())
    opener = AsyncMock(return_value=work)
    agent.queue.harness.open_work = opener
    upload = AsyncMock(return_value="artifact")
    monkeypatch.setattr(runner, "record", upload)
    await agent.send(COMMAND)
    await agent.next("ended")
    opener.assert_not_called()
    collection_id = uuid4()
    agent.scenarios(
        {
            "steps": [],
            "report": {"account": "Training complete", "artifacts": ["prior"]},
        }
    )
    recording = START.model_copy(
        update={"record_experiment": True, "collection_id": collection_id}
    )
    run_id = uuid4()
    await agent.send(recording, run_id)
    opener.assert_awaited_once_with(START.work_id)
    upload.assert_awaited_once_with(work, run_id, str(collection_id))
    await agent.next("started")
    assert (await agent.next("ended"))["report"] == {
        "account": "Training complete",
        "artifacts": ["prior", "artifact"],
    }
    upload.side_effect = ValueError("private details")
    await agent.send(recording)
    await agent.next("started")
    result = await agent.next("ended")
    assert result["status"] == "failed"
    assert result["reason"] == "Experiment upload failed"


@pytest.mark.parametrize("bad_reports", [2, 4])
async def test_scripted_reports_follow_refusals_without_repeating_work(
    agent: Agent, bad_reports: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent.scenarios({"steps": [], "bad_reports": bad_reports})
    upload = AsyncMock(return_value="experiment")
    monkeypatch.setattr(runner, "record", upload)
    reports: list[Event] = []

    async def respond(
        client: httpx2.AsyncClient, url: str, *, json: Event
    ) -> httpx2.Response:
        request = client.build_request("POST", url)
        if json["kind"] == "ended":
            reports.append(json)
            if len(reports) < 3:
                return httpx2.Response(
                    200, json={"refusal": "Expected an account"}, request=request
                )
        return httpx2.Response(204, request=request)

    monkeypatch.setattr(httpx2.AsyncClient, "post", respond)
    await agent.send(
        START.model_copy(update={"record_experiment": True, "collection_id": uuid4()})
    )
    expected = {"account": "Training complete", "artifacts": ["experiment"]}
    assert [r["report"] for r in reports] == [
        None,
        None,
        expected if bad_reports == 2 else None,
    ]
    assert len({str(r["event_id"]) for r in reports}) == 3
    upload.assert_awaited_once()


async def test_recording_start_without_collection_reports_failure(agent: Agent) -> None:
    opener = AsyncMock()
    agent.queue.harness.open_work = opener
    await agent.send(START.model_copy(update={"record_experiment": True}))
    result = await agent.next("ended")
    assert result["status"] == "failed"
    assert result["reason"] == "Recording requires a collection"
    opener.assert_not_awaited()


def test_invalid_origins_choices_and_command_work_are_rejected() -> None:
    with pytest.raises(ValidationError):
        Workspace(key="a", parent="a")
    with pytest.raises(ValidationError):
        Workspace(key="a", parent="b", branch="main")
    with pytest.raises(ValidationError):
        Asked(kind="choice", text="Choose", options=["A", "A"])
    command = Run.model_validate({**COMMAND.model_dump(), "work_id": uuid4()})
    assert "work_id" not in command.model_dump()


async def test_default_script_and_reports_without_context(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LUML_MOCK_SCENARIOS")
    assert runner.script(START).steps
    monkeypatch.setattr(runner, "script", lambda _: Scenario(steps=[]))
    for example in [
        {"account": "Done"},
        {"proposals": ["A", "B"]},
        {"goal": "Test", "steps": [{"name": "Measure", "description": "Evaluate"}]},
    ]:
        await agent.send(
            START.model_copy(
                update={"context": {}, "report_schema": ReportForm(examples=[example])}
            )
        )
        await agent.next("started")
        assert (await agent.next("ended"))["report"] == example


async def test_lost_reply_is_retried_with_same_event_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts: list[bytes] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        attempts.append(request.content)
        if len(attempts) == 1:
            raise httpx2.ReadError("Connection lost")
        return httpx2.Response(204)

    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    async with httpx2.AsyncClient(
        base_url="http://localhost", transport=httpx2.MockTransport(respond)
    ) as client:
        await runner.report(client, uuid4(), Asked(kind="question", text="Next?"))
    assert len(attempts) == 2
    assert attempts[0] == attempts[1]


async def test_viewers_share_a_terminal_separate_from_the_log(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent.scenarios(
        {
            "steps": [
                {
                    "delay": 0,
                    "output": "Measuring",
                    "ask": {"kind": "question", "text": "OK?"},
                },
                {"delay": 0, "output": "Complete"},
            ]
        }
    )
    run = uuid4()
    uploads: list[bytes] = []
    destinations: list[str] = []
    confirmed = 0
    requested = 0
    transfer = 3

    async def put(
        client: httpx2.AsyncClient,
        target: str,
        *,
        content: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx2.Response:
        nonlocal confirmed, requested, transfer
        request = client.build_request("PUT", target)
        if content is None:
            assert request.headers["authorization"] == "Bearer pair_test"
            if target == f"{run}/log/{transfer}":
                assert len(uploads) == 2 * (transfer - 3)
                confirmed = requested
                return httpx2.Response(204, request=request)
            assert target.startswith(f"{run}/log?size=")
            requested = int(target.removeprefix(f"{run}/log?size="))
            transfer += 1
            return httpx2.Response(
                200,
                request=request,
                json={
                    "url": "https://bucket.example/chunk",
                    "index_url": "https://bucket.example/index",
                    "azure": False,
                    "offset": confirmed,
                    "number": transfer,
                },
            )
        assert headers == {}
        assert "Authorization" not in request.headers
        uploads.append(content)
        destinations.append(target)
        return httpx2.Response(200, request=request)

    monkeypatch.setattr(httpx2.AsyncClient, "put", put)
    viewers: asyncio.Queue[ServerConnection] = asyncio.Queue()

    async def accept(socket: ServerConnection) -> None:
        viewers.put_nowait(socket)
        await socket.wait_closed()

    async with (
        asyncio.timeout(5),
        serve(accept, "127.0.0.1", 0) as server,
        asyncio.TaskGroup() as tasks,
    ):
        port = next(iter(server.sockets)).getsockname()[1]
        identity = Identity(f"http://127.0.0.1:{port}", "pair_test", uuid4())
        monkeypatch.setattr(Identity, "load", lambda path: identity)
        tasks.create_task(agent.send(START, run))
        await agent.next("started")
        await agent.next("question")
        opened: list[ServerConnection] = []
        for _ in range(2):
            connection_id = uuid4()
            tasks.create_task(
                agent.send(Attach(session_id=run, connection_id=connection_id))
            )
            viewer = await viewers.get()
            assert viewer.request
            assert (
                viewer.request.path == f"/v1/pe/runner/{run}/terminal/{connection_id}"
            )
            assert viewer.request.headers["Authorization"] == "Bearer pair_test"
            transcript = ""
            while "OK?\r\n" not in transcript:
                transcript += str(await viewer.recv())
            assert transcript == "Train\r\nMeasuring\r\nOK?\r\n"
            opened.append(viewer)
        await opened[0].send("r100,30")
        await opened[0].send("zunknown")
        await opened[0].send("dtyped ✓\r")
        for viewer in opened:
            assert await viewer.recv() == "typed ✓\r\n"
        await opened[0].close()
        await agent.send(Steer(session_id=run, text="Check"))
        await agent.send(Resume(session_id=run, input="Yes"))
        await agent.next("resumed")
        await agent.next("read")
        assert (
            "".join([str(line) async for line in opened[1]])
            == "Yes\r\nCheck\r\nComplete\r\n"
        )
        assert (await agent.next("ended"))["log_key"] is None
    assert destinations == [
        "https://bucket.example/index",
        "https://bucket.example/chunk",
    ] * (len(uploads) // 2)
    assert uploads[::2] == [b""] * (len(uploads) // 2)
    assert (
        harness_output(b"".join(uploads[1::2]))
        == b"Train\nMeasuring\nOK?\nYes\nCheck\nComplete\n"
    )


@pytest.mark.parametrize("status", [201, 503])
async def test_failed_session_log_and_bucket_outage(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    agent.scenarios({"steps": [{"delay": 0, "fail": "Training failed"}]})
    url = "https://bucket.example/upload"
    request = httpx2.Request("PUT", url)
    transfer = httpx2.Response(
        200,
        request=request,
        json={"number": 2, "index_url": None, "url": url, "azure": True, "offset": 0},
    )
    success = httpx2.Response(204, request=request)
    # The first answer confirms the upload made right after the start.
    put = AsyncMock(
        side_effect=[
            success,
            transfer,
            httpx2.Response(status, request=request),
            success,
        ]
        if status == 201
        else [
            success,
            transfer,
            httpx2.Response(status, request=request),
            transfer,
            success,
            success,
        ]
    )
    monkeypatch.setattr(httpx2.AsyncClient, "put", put)
    run = uuid4()
    await agent.send(START, run)
    await agent.next("started")
    result = await agent.next("ended")
    assert result["reason"] == "Training failed"
    folder = agent.registry.root / "sessions" / run.hex
    assert folder.exists() == (status == 503)
    [content] = [
        call.kwargs["content"] for call in put.await_args_list if call.args == (url,)
    ]
    assert put.await_args_list[0].args[0].startswith(f"{run}/log?size=")
    assert put.await_args_list[2].kwargs["headers"] == {"x-ms-blob-type": "BlockBlob"}
    target = f"https://example.com/model (branch {runner.branch('src')})"
    assert unstamped(content).splitlines()[-8:] == [
        "Train",
        "Training failed",
        f"[runner] Pushing to {target}",
        f"[runner] Pushed to {target}",
        "[runner] Failed: Training failed",
        "[runner] Terminal tail:",
        "Train",
        "Training failed",
    ]
    if status == 503:
        assert put.await_count == 3
        await agent.sweep()
        assert not folder.exists()
        assert put.await_args_list[4] == put.await_args_list[2]
    put.assert_awaited_with(f"{run}/log/2")
    put.reset_mock()
    await agent.send(COMMAND)
    assert (await agent.next("ended"))["log_key"] is None
    put.assert_not_awaited()


async def test_unreachable_platform_keeps_the_log_through_report_confirmation(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    put = AsyncMock(side_effect=httpx2.ReadError("offline"))
    post = httpx2.AsyncClient.post

    async def receive(
        client: httpx2.AsyncClient, url: str, *, json: Event
    ) -> httpx2.Response:
        if json["kind"] == "ended":
            size = (folder / "log").stat().st_size
            assert url == f"{run}/reports?pending_log={size}"
        return await post(client, url, json=json)

    monkeypatch.setattr(httpx2.AsyncClient, "put", put)
    monkeypatch.setattr(httpx2.AsyncClient, "post", receive)
    await agent.send(START, run)
    await agent.next("started")
    assert (await agent.next("ended"))["status"] == "succeeded"
    log = (folder / "log").read_bytes()
    assert harness_output(log) == b"Train\n"
    await agent.sweep()
    assert put.await_count == 3
    assert folder.exists()
    put.assert_awaited_with(f"{run}/log?size={len(log)}")


@pytest.mark.parametrize("action", [START, COMMAND, Probe(session_id=uuid4())])
async def test_sweep_rechecks_logs_after_dispatch_even_when_the_queue_empties(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, action: Start | Run | Probe
) -> None:
    monkeypatch.setenv("LUML_RUNNER_LOG_SECONDS", "20")
    harness = agent.queue.harness
    sweep = runner.Sweep()
    sweep.client_setup = harness.setup
    assert await sweep(harness, []) is None
    kind = "commands" if isinstance(action, Run) else "sessions"
    delivery = Message(uuid4(), kind, None, action.model_dump(mode="json"))
    assert await sweep(harness, [delivery]) == pytest.approx(20, abs=1)
    assert await sweep(harness, []) == pytest.approx(20, abs=1)
    sweep.retry_logs = 0
    assert await sweep(harness, []) is None


async def test_sweep_asks_for_a_poll_when_a_log_upload_is_due_again(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUML_RUNNER_LOG_SECONDS", "20")
    run = uuid4()
    uploaded = httpx2.AsyncClient.put
    monkeypatch.setattr(
        httpx2.AsyncClient, "put", AsyncMock(side_effect=httpx2.ReadError("offline"))
    )
    await agent.send(START, run)
    await agent.next("started")
    await agent.next("ended")
    sweep = runner.Sweep()
    assert await sweep(agent.queue.harness, []) == pytest.approx(20, abs=1)
    assert sweep.log_worker
    await sweep.log_worker
    monkeypatch.setattr(httpx2.AsyncClient, "put", uploaded)
    sweep.retry_logs = 0
    await sweep(agent.queue.harness, [])
    assert sweep.log_worker
    await sweep.log_worker
    sweep.retry_logs = 0
    assert await sweep(agent.queue.harness, []) is None


async def test_probe_preserves_live_session_and_unknown_controls_agree(
    agent: Agent,
) -> None:
    session_id = uuid4()
    agent.scenarios({"steps": [{"delay": 0, "silent": True}]})
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, session_id))
        await agent.next("started")
        await agent.send(Probe(session_id=session_id))
        await agent.send(Control(action="stop", session_id=session_id))
        assert (await agent.next("ended"))["status"] == "stopped"
    for action in [
        Probe(session_id=session_id),
        Steer(session_id=session_id, text="Continue"),
        Resume(session_id=session_id, input="Yes"),
        Control(action="interrupt", session_id=session_id),
        Control(action="stop", session_id=session_id),
        Attach(session_id=session_id, connection_id=uuid4()),
    ]:
        with pytest.raises(ValueError, match=f"^{SESSION_LOST}$"):
            await agent.send(action)


async def test_forgotten_session_restarts_in_same_workspace(agent: Agent) -> None:
    agent.scenarios({"steps": [], "forget": True})
    session_id = uuid4()
    async with asyncio.timeout(5):
        original = asyncio.create_task(agent.send(START, session_id))
        first = await agent.next("started")
        with pytest.raises(ValueError, match=SESSION_LOST):
            await agent.send(Probe(session_id=session_id))
        with pytest.raises(RuntimeError, match=SESSION_LOST):
            await original
        await agent.send(
            START.model_copy(update={"context": {"prisma": {"interrupted": True}}})
        )
        assert (await agent.next("started"))["branches"] == first["branches"]
        assert (await agent.next("ended"))["status"] == "succeeded"


@pytest.mark.parametrize("existing", [False, True])
async def test_baseline_configuration_is_inherited_by_descendants(
    agent: Agent, *, existing: bool
) -> None:
    discovered = {
        "run_command": "python train.py",
        "metric": "val_accuracy",
        "higher_is_better": True,
    }
    source = {
        "run_command": "make evaluate",
        "metric": "val_loss",
        "higher_is_better": False,
    }
    overrides = {
        "run_command": None,
        "metric": "task_loss" if existing else None,
        "higher_is_better": None,
    }
    other = Workspace(key="library", repository=REPO.repository, branch="main")
    agent.scenarios(
        {"steps": [], **({"repository_config": source} if existing else {})}
    )
    baseline = START.model_copy(
        update={
            "workspaces": [REPO, other],
            "report_schema": ReportForm(
                examples=[{"account": "Prepared", **discovered}]
            ),
            "context": {"prisma": {"measurement": overrides}},
        }
    )
    await agent.send(baseline)
    await agent.next("started")
    expected = {**source, "metric": "task_loss"} if existing else discovered
    assert (await agent.next("ended"))["report"] == {"account": "Prepared", **expected}

    identity = Identity.load(agent.path.parent / "identity.json")
    assert identity is not None
    assert identity.agent_id is not None
    registry = runner.WorkspaceRegistry(agent.path.parent, identity.agent_id)
    first = (registry.path(REPO.key) / ".prisma.json").read_bytes()
    assert json.loads(first) == (source if existing else discovered)
    assert not (registry.path(other.key) / ".prisma.json").exists()

    agent.scenarios({"steps": []})
    child = Workspace(key="child", parent=REPO.key)
    grandchild = Workspace(key="grandchild", parent=child.key)
    for workspace in [child, grandchild]:
        await agent.send(START.model_copy(update={"workspaces": [workspace]}))
        await agent.next("started")
        assert (await agent.next("ended"))["status"] == "succeeded"
        assert (registry.path(workspace.key) / ".prisma.json").read_bytes() == first

    await agent.send(Release(keys=[REPO.key, child.key]))
    assert not (registry.path(REPO.key) / ".prisma.json").exists()
    assert not (registry.path(child.key) / ".prisma.json").exists()
    assert (registry.path(grandchild.key) / ".prisma.json").read_bytes() == first


async def test_manual_baseline_and_scripted_invalid_report(agent: Agent) -> None:
    settings = {"run_command": "make test", "metric": "loss", "higher_is_better": False}
    baseline = START.model_copy(
        update={"context": {"prisma": {"measurement": settings}}}
    )
    await agent.send(baseline)
    await agent.next("started")
    assert (await agent.next("ended"))["report"] == {"account": "Training complete"}

    agent.scenarios({"steps": [], "report": {"account": "Failed to measure"}})
    await agent.send(
        baseline.model_copy(
            update={
                "report_schema": ReportForm(
                    examples=[{"account": "Prepared", **settings}]
                )
            }
        )
    )
    await agent.next("started")
    assert (await agent.next("ended"))["report"] == {"account": "Failed to measure"}


@pytest.mark.parametrize("width", [1, 8, 200])
async def test_fork_uses_requested_width_and_preserves_scripted_proposals(
    agent: Agent, width: int
) -> None:
    fork = START.model_copy(
        update={
            "context": {"prisma": {"kind": "fork", "branches": width}},
            "report_schema": ReportForm(examples=[{"proposals": ["A", "B"]}]),
        }
    )
    await agent.send(fork)
    await agent.next("started")
    report = (await agent.next("ended"))["report"]
    assert isinstance(report, dict)
    proposals = report["proposals"]
    assert len(proposals) == len(set(proposals)) == width
    assert proposals[:2] == ["A", "B"][:width]
    agent.scenarios({"steps": [], "report": {"proposals": ["Scripted"]}})
    await agent.send(fork)
    await agent.next("started")
    assert (await agent.next("ended"))["report"] == {"proposals": ["Scripted"]}


async def test_tree_command_can_attach_and_upload_its_transcript(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = uuid4()
    entered = asyncio.Event()
    resumed = asyncio.Event()

    start = runner.Session.start

    async def wait(session: runner.Session) -> None:
        await start(session)
        entered.set()
        await resumed.wait()

    uploaded: list[str] = []

    async def upload(
        client: httpx2.AsyncClient, run_id: UUID, path: Path, size: int
    ) -> bool:
        assert run_id == run
        uploaded.extend(path.read_text().splitlines())
        return True

    attach = AsyncMock()
    monkeypatch.setattr(runner.Session, "start", wait)
    monkeypatch.setattr(runner.Terminal, "attach", attach)
    monkeypatch.setattr(runner, "upload_log", upload)
    agent.scenarios({"steps": [{"output": "Measuring", "delay": 0}]})
    command = COMMAND.model_copy(
        update={"context": {"prisma": {"type": "tree_search"}}}
    )
    connection = uuid4()
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(command, run))
        await entered.wait()
        await agent.send(Attach(session_id=run, connection_id=connection))
        attach.assert_awaited_once()
        assert attach.await_args is not None
        assert attach.await_args.args[1:] == (run, connection)
        with pytest.raises(ValueError, match=SESSION_LOST):
            await agent.send(Control(session_id=run, action="stop"))
        resumed.set()
        assert (await agent.next("ended"))["status"] == "succeeded"
    assert [line for line in uploaded if not line.startswith("[runner ")] == [
        "do not execute",
        "Measuring",
        "metric 0.95",
    ]
    with pytest.raises(ValueError, match=SESSION_LOST):
        await agent.send(Attach(session_id=run, connection_id=connection))


TEXTS = SessionTexts(
    instructions="\nCheckouts:\n$workspaces\nReport to $report using $schema",
    missing_report="Please submit $report",
    refused_report="Try again because $reason",
    steer="Direction: $text",
    continuation="$prompt\nEarlier question: $question_text\nAnswer: $answer",
)
CLAUDE = START.model_copy(update={"harness": "claude", "texts": TEXTS})


@pytest.fixture
def logs(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    sent: list[str] = []

    async def upload(
        client: httpx2.AsyncClient, run_id: UUID, path: Path, size: int
    ) -> bool:
        sent.append(path.read_text())
        return True

    monkeypatch.setattr(runner, "upload_log", upload)
    return sent


@pytest.fixture
def gated_training(monkeypatch: pytest.MonkeyPatch) -> None:
    program = """
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from luml_session_runner import scripted

folder = Path(sys.argv[1])

def delay(seconds: float) -> None:
    if seconds == 7200:
        (folder / "training").touch()
        scripted.wait_for(folder / "complete")
        scripted.emit(folder, "Training finished")
    else:
        time.sleep(seconds)

scripted.time = SimpleNamespace(sleep=delay)
scripted.play(folder)
"""
    monkeypatch.setattr(
        runner,
        "command",
        lambda folder: [sys.executable, "-P", "-c", program, str(folder)],
    )


@pytest.mark.usefixtures("gated_training")
async def test_stop_does_not_wait_for_an_earlier_sessions_log_retry(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    earlier = uuid4()
    run = uuid4()
    sessions = agent.registry.root / "sessions"
    runtime = runner.LocalRuntime(sessions / run.hex)
    stalled = asyncio.Event()
    release = asyncio.Event()
    attempts: list[bytes] = []
    retrying = False

    async def upload(
        client: httpx2.AsyncClient, run_id: UUID, path: Path, size: int
    ) -> bool:
        if run_id == earlier:
            attempts.append(path.read_bytes())
            if not retrying:
                return False
            stalled.set()
            await release.wait()
        return True

    monkeypatch.setattr(runner, "upload_log", upload)
    await agent.send(START, earlier)
    await agent.next("started")
    await agent.next("ended")
    retrying = True

    agent.scenarios({"steps": [{"delay": 7200}]})
    stop = Control(action="stop", session_id=run)
    messages = [
        Message(run, "sessions", None, Probe(session_id=run).model_dump(mode="json")),
        Message(uuid4(), "sessions", str(run), stop.model_dump(mode="json")),
    ]
    monkeypatch.setattr(agent.queue, "fetch_messages", AsyncMock(return_value=messages))
    monkeypatch.setattr(agent.queue, "confirm", AsyncMock())
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, run))
        await agent.next("started")
        while not (runtime.folder / "training").exists():
            await asyncio.sleep(0.01)
        try:
            await agent.queue.poll(tasks)
            await stalled.wait()
            assert (await agent.next("ended"))["status"] == "stopped"
            assert not runtime.running()
            log = (sessions / earlier.hex / "log").read_bytes()
            assert harness_output(log) == b"Train\n"
        finally:
            release.set()
        while (sessions / earlier.hex).exists():
            await asyncio.sleep(0.01)
    assert attempts[1:] == [log, log]
    assert log.startswith(attempts[0])


@pytest.mark.usefixtures("gated_training")
@pytest.mark.parametrize("command", [False, True])
async def test_periodic_upload_survives_lost_confirmation_and_restart(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, command: bool
) -> None:
    monkeypatch.delenv("LUML_RUNNER_LOG_SECONDS", raising=False)
    assert runner.log_interval() == 300
    monkeypatch.setenv("LUML_RUNNER_LOG_SECONDS", "0.05")
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    agent.scenarios({"steps": [{"delay": 7200, "output": "metric 0.75"}]})
    action = (
        COMMAND.model_copy(
            update={"context": {"prisma": {"type": "tree_search", "metric": "metric"}}}
        )
        if command
        else START.model_copy(update={"prompt": "Train ✓"})
    )
    chunks: list[bytes] = []
    confirmed = asyncio.Event()
    bucket = "https://bucket.example/chunk"

    async def put(
        client: httpx2.AsyncClient,
        target: str,
        *,
        content: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx2.Response:
        request = client.build_request("PUT", target)
        if target == bucket:
            assert content
            chunks.append(content)
        elif target.startswith(f"{run}/log?size="):
            size = int(request.url.params["size"])
            offset = sum(map(len, chunks))
            if size > offset:
                return httpx2.Response(
                    200,
                    request=request,
                    json={
                        "url": bucket,
                        "index_url": None,
                        "offset": offset,
                        "number": len(chunks),
                        "azure": False,
                    },
                )
        elif target == f"{run}/log/0":
            confirmed.set()
            await asyncio.Event().wait()
        else:
            assert target == f"{run}/log/{len(chunks) - 1}"
        return httpx2.Response(204, request=request)

    monkeypatch.setattr(httpx2.AsyncClient, "put", put)
    async with asyncio.timeout(10):
        first = asyncio.create_task(agent.send(action, run))
        if not command:
            await agent.next("started")
        await confirmed.wait()
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        # The runner's own lines can make up the whole first upload.
        assert len(chunks) == 1
        assert agent.events.empty()
        monkeypatch.setenv("LUML_RUNNER_LOG_SECONDS", "300")
        (folder / "complete").touch()
        await agent.send(action if command else Probe(session_id=run), run)
        assert (await agent.next("ended"))["status"] == "succeeded"
    assert (
        harness_output(b"".join(chunks))
        == (b"do not execute\n" if command else "Train ✓\n".encode())
        + b"Training finished\nmetric 0.75\n"
    )
    assert not folder.exists()


@pytest.mark.usefixtures("gated_training")
async def test_first_log_upload_does_not_wait_for_the_interval(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUML_RUNNER_LOG_SECONDS", "300")
    run = uuid4()
    agent.scenarios({"steps": [{"delay": 7200, "output": "metric 0.75"}]})
    uploaded = asyncio.Event()
    bucket = "https://bucket.example/chunk"

    async def put(
        client: httpx2.AsyncClient,
        target: str,
        *,
        content: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx2.Response:
        request = client.build_request("PUT", target)
        if target == bucket:
            assert content
            uploaded.set()
        elif target.startswith(f"{run}/log?size=") and not uploaded.is_set():
            return httpx2.Response(
                200,
                request=request,
                json={
                    "url": bucket,
                    "index_url": None,
                    "offset": 0,
                    "number": 0,
                    "azure": False,
                },
            )
        return httpx2.Response(204, request=request)

    monkeypatch.setattr(httpx2.AsyncClient, "put", put)
    async with asyncio.timeout(10):
        session = asyncio.create_task(agent.send(START, run))
        await uploaded.wait()
        session.cancel()
        with pytest.raises(asyncio.CancelledError):
            await session


@pytest.mark.usefixtures("gated_training")
async def test_failed_first_log_upload_waits_for_the_interval(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUML_RUNNER_LOG_SECONDS", "300")
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    agent.scenarios({"steps": [{"delay": 7200}]})
    put = AsyncMock(side_effect=httpx2.ConnectError("offline"))
    monkeypatch.setattr(httpx2.AsyncClient, "put", put)
    async with asyncio.timeout(10):
        session = asyncio.create_task(agent.send(START, run))
        await agent.next("started")
        while not (folder / "training").exists() or not put.await_count:
            await asyncio.sleep(0.01)
        await asyncio.sleep(0.2)
        assert put.await_count == 1
        assert not session.done()
        state = runner.State.model_validate_json((folder / "state.json").read_text())
        assert state.next_log == pytest.approx(time.time() + 300, abs=10)
        assert state.log_offset == 0
        assert state.pending_log > 0
        session.cancel()
        with pytest.raises(asyncio.CancelledError):
            await session


@pytest.mark.parametrize("value", ["0", "-1", "inf", "nan", "invalid"])
def test_log_interval_must_be_positive_and_finite(
    value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUML_RUNNER_LOG_SECONDS", value)
    with pytest.raises(ValueError, match="Invalid log upload interval"):
        runner.log_interval()


@pytest.mark.usefixtures("gated_training")
async def test_stop_does_not_wait_for_a_stalled_read_receipt(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent.scenarios({"steps": [{"delay": 7200}, {"delay": 3600}]})
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    runtime = runner.LocalRuntime(folder)
    post = httpx2.AsyncClient.post
    stalled = asyncio.Event()

    async def hold_read(
        client: httpx2.AsyncClient, url: str, *, json: Event
    ) -> httpx2.Response:
        if json["kind"] == "read":
            stalled.set()
            await asyncio.Event().wait()
        return await post(client, url, json=json)

    monkeypatch.setattr(httpx2.AsyncClient, "post", hold_read)
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, run))
        await agent.next("started")
        while not (folder / "training").exists():
            await asyncio.sleep(0.01)
        await agent.send(Steer(session_id=run, text="Use holdout"))
        (folder / "complete").touch()
        await stalled.wait()
        assert runtime.running()
        await agent.send(Control(action="stop", session_id=run))
        assert not runtime.running()
        assert (await agent.next("ended"))["status"] == "stopped"


@pytest.mark.usefixtures("gated_training")
async def test_steer_is_read_between_training_and_the_next_step(
    agent: Agent, logs: list[str]
) -> None:
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    steer_id = uuid4()
    agent.scenarios(
        {
            "steps": [
                {"delay": 7200},
                {"delay": 0, "ask": {"kind": "question", "text": "Next?"}},
            ]
        }
    )
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, run))
        await agent.next("started")
        while not (folder / "training").exists():
            await asyncio.sleep(0.01)
        await agent.send(Steer(session_id=run, text="Use holdout"), steer_id)
        assert "Use holdout" not in (folder / "log").read_text()
        assert agent.events.empty()
        (folder / "complete").touch()
        assert (await agent.next("read"))["message_id"] == str(steer_id)
        await agent.next("question")
        await agent.send(Resume(session_id=run, input="Continue"))
        await agent.next("resumed")
        assert (await agent.next("ended"))["status"] == "succeeded"
    assert "Training finished\nUse holdout\nNext?" in logs[-1]
    assert logs[-1].count("Use holdout") == 1
    assert agent.events.empty()


@pytest.mark.usefixtures("gated_training")
@pytest.mark.parametrize("report_ready", [False, True])
async def test_reconnect_steer_is_read_before_submitting_the_report(
    agent: Agent, logs: list[str], report_ready: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    steer_id = uuid4()
    rule: dict[str, object] = {"steps": [{"delay": 7200}]}
    if report_ready:
        rule["report"] = {"account": "Training complete"}
    agent.scenarios(rule)
    async with asyncio.timeout(10):
        first = asyncio.create_task(
            agent.send(START.model_copy(update={"texts": TEXTS}), run)
        )
        await agent.next("started")
        while not (folder / "training").exists():
            await asyncio.sleep(0.01)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        (folder / "complete").touch()
        while not (folder / "turn").exists():
            await asyncio.sleep(0.01)
        probe = Probe(session_id=run).model_dump(mode="json")
        steer = Steer(session_id=run, text="Use holdout").model_dump(mode="json")
        probe_id = uuid4()
        messages = [
            Message(run, "sessions", None, probe),
            Message(probe_id, "sessions", str(run), probe),
            Message(steer_id, "sessions", str(run), steer),
        ]

        async def confirm(message_id: UUID, outcome: dict[str, str]) -> None:
            assert outcome == {"status": "done"}
            if message_id == probe_id and report_ready:
                # The steer shares the probe's queue key and must wait for its reply.
                await agent.next("heartbeat")
                monkeypatch.setattr(runner, "HEARTBEAT_SECONDS", 30)

        if report_ready:
            monkeypatch.setattr(runner, "HEARTBEAT_SECONDS", 0)
        monkeypatch.setattr(
            agent.queue, "fetch_messages", AsyncMock(return_value=messages)
        )
        monkeypatch.setattr(agent.queue, "confirm", confirm)
        async with asyncio.TaskGroup() as tasks:
            await agent.queue.poll(tasks)
        assert (await agent.next("read"))["message_id"] == str(steer_id)
        assert (await agent.next("ended"))["status"] == "succeeded"
    assert logs[-1].count("Direction: Use holdout") == 1
    assert agent.events.empty()


async def test_platform_controls_each_prompt_and_missing_report_reminder(
    agent: Agent, logs: list[str]
) -> None:
    for label in ("Submit", "Hand in"):
        texts = TEXTS.model_copy(update={"instructions": f"\n{label} $report"})
        run = uuid4()
        await agent.send(
            START.model_copy(
                update={"prompt": "Leave $price unchanged", "texts": texts}
            ),
            run,
        )
        await agent.next("started")
        assert (await agent.next("ended"))["status"] == "succeeded"
        report = agent.registry.root / "sessions" / run.hex / "report.json"
        assert (
            harness_text(logs[-1])
            == f"Leave $price unchanged\n{label} {report}\nPlease submit {report}\n"
        )
        assert not report.parent.exists()

    for field in SessionTexts.model_fields:
        invalid = TEXTS.model_copy(update={field: "Unknown $unrecognized"})
        await agent.send(START.model_copy(update={"texts": invalid}))
        assert (await agent.next("ended"))[
            "reason"
        ] == "Unknown prompt placeholder: unrecognized"


async def test_git_checkouts_fork_the_whole_tree_and_keep_remote_branches(
    agent: Agent, logs: list[str]
) -> None:
    directory = agent.path.parent
    library = Workspace(
        key="../../library", repository="https://other.example/lib", branch="main"
    )
    second = (directory / "model.git").copy(directory / "library.git")
    (directory / "repositories.json").write_text(
        json.dumps(
            {
                REPO.repository: str(directory / "model.git"),
                library.repository: str(second),
            }
        )
    )
    await agent.send(
        START.model_copy(update={"workspaces": [REPO, library], "texts": TEXTS})
    )
    branches = (await agent.next("started"))["branches"]
    assert isinstance(branches, dict)
    assert (await agent.next("ended"))["status"] == "succeeded"
    assert len(set(branches.values())) == 2

    tree = agent.registry.path(REPO.key)
    for workspace in (REPO, library):
        checkout = agent.registry.path(workspace.key)
        assert checkout.parent == tree.parent
        name = branches[workspace.key]
        assert name.startswith("prisma/")
        assert len(name) == 19
        int(name[7:], 16)
        assert f"{checkout}: {workspace.repository}" in logs[-1]
        assert (
            checkout / ".git" / "HEAD"
        ).read_text().strip() == f"ref: refs/heads/{name}"
        assert (checkout / "model.py").read_text() == "seed=1\n"
    (tree / "model.py").write_text("uncommitted")
    (tree / ".venv").mkdir()
    (tree / ".venv" / "installed").write_text("yes")
    (tree / "data").symlink_to("model.py")
    child = Workspace(key="fork", parent=REPO.key)
    await agent.send(START.model_copy(update={"workspaces": [child]}))
    await agent.next("started")
    assert (await agent.next("ended"))["status"] == "succeeded"
    fork = agent.registry.path(child.key)
    assert (fork / ".venv" / "installed").read_text() == "yes"
    assert (fork / "data").is_symlink()
    assert (fork / "data").read_text() == "uncommitted"
    (fork / "model.py").write_text("fork only")
    assert (tree / "model.py").read_text() == "uncommitted"
    await agent.send(Release(keys=[REPO.key, library.key]))
    assert not tree.exists()
    assert fork.is_dir()
    for workspace, remote in [(REPO, directory / "model.git"), (library, second)]:
        assert (
            subprocess.check_output(
                ["git", "show", f"{branches[workspace.key]}:model.py"], cwd=remote
            )
            == b"seed=1\n"
        )


async def test_checkout_and_push_errors_keep_existing_work(agent: Agent) -> None:
    for link, branch, reason in [
        ("file:///tmp/private", "main", "Invalid repository link"),
        (
            REPO.repository,
            "not-present",
            "Could not clone https://example.com/model: it has no branch not-present.",
        ),
    ]:
        invalid = Workspace(key="bad", repository=link, branch=branch)
        await agent.send(START.model_copy(update={"workspaces": [invalid]}))
        assert str((await agent.next("ended"))["reason"]).startswith(reason)
        assert not agent.registry.path("bad").exists()
    await agent.send(START)
    await agent.next("started")
    await agent.next("ended")
    kept = agent.registry.path(REPO.key) / "data"
    kept.write_text("keep")
    (agent.path.parent / "model.git").rename(agent.path.parent / "moved.git")
    await agent.send(START)
    await agent.next("started")
    ended = await agent.next("ended")
    assert str(ended["reason"]).startswith("Git push failed: fatal: ")
    assert kept.read_text() == "keep"


async def test_failed_clone_uploads_runner_lines_after_a_retry_without_secrets(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent.queue.harness.secrets = {"GITHUB_TOKEN": "tok-private"}
    said = "fatal: unable to access 'https://bot:tok-private@example.com/model/': 502"

    def fail(
        directory: Path,
        *args: str,
        remote: object = None,
        stop: threading.Event | None = None,
    ) -> None:
        raise GitError(args[0], f"Cloning into 'tree'...\n{said}\n")

    uploads: list[bytes] = []

    async def upload(
        client: httpx2.AsyncClient, run_id: UUID, path: Path, size: int
    ) -> bool:
        uploads.append(path.read_bytes()[:size])
        return len(uploads) > 1

    monkeypatch.setattr(workspaces, "git", fail)
    monkeypatch.setattr(runner, "upload_log", upload)
    run = uuid4()
    await agent.send(START, run)
    result = await agent.next("ended")
    redacted = said.replace("tok-private", "[REDACTED:GITHUB_TOKEN]")
    assert result["reason"] == f"Git clone failed: {redacted}"
    assert len(uploads) == 1
    await agent.sweep()
    assert uploads[1] == uploads[0]
    assert not (agent.registry.root / "sessions" / run.hex).exists()
    assert unstamped(uploads[0]) == (
        "[runner] Checked the free space and the harness scripted\n"
        "[runner] Skills: none\n"
        "[runner] Secrets: GITHUB_TOKEN\n"
        "[runner] Login variable: none\n"
        "[runner] Cloning https://example.com/model (branch main)\n"
        "[runner] git: Cloning into 'tree'...\n"
        f"[runner] git: {redacted}\n"
        f"[runner] Failed: Git clone failed: {redacted}\n"
    )


async def test_session_log_shows_the_runner_steps_around_the_harness(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    uploads: list[bytes] = []

    async def upload(
        client: httpx2.AsyncClient, run_id: UUID, path: Path, size: int
    ) -> bool:
        uploads.append(path.read_bytes()[:size])
        return True

    monkeypatch.setattr(runner, "upload_log", upload)
    await agent.send(START)
    await agent.next("started")
    await agent.next("ended")
    target = f"https://example.com/model (branch {runner.branch(REPO.key)})"
    lines = unstamped(uploads[-1]).splitlines()
    assert lines[4:] == [
        "[runner] Cloning https://example.com/model (branch main)",
        "[runner] Started a local process",
        "Train",
        f"[runner] Pushing to {target}",
        f"[runner] Pushed to {target}",
    ]
    await agent.send(START)
    await agent.next("started")
    await agent.next("ended")
    assert "[runner] Using the kept checkout of https://example.com/model" in (
        unstamped(uploads[-1]).splitlines()
    )


async def test_low_disk_refuses_new_work_and_preserves_a_running_session(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    running = uuid4()
    agent.scenarios({"steps": [{"delay": 3600}]})
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, running))
        await agent.next("started")
        kept = agent.registry.path(REPO.key) / "data"
        kept.write_text("keep")
        monkeypatch.setenv("LUML_RUNNER_MIN_FREE_BYTES", str(2**62))
        await agent.send(START)
        result = await agent.next("ended")
        assert result["status"] == "failed"
        assert "free space" in str(result["reason"])
        await agent.send(Probe(session_id=running))
        await agent.send(Steer(session_id=running, text="later"))
        await agent.send(Control(session_id=running, action="stop"))
        assert (await agent.next("ended"))["status"] == "stopped"
        assert kept.read_text() == "keep"


@pytest.mark.parametrize("when", ["waiting", "parking", "parked"])
async def test_answer_goes_to_exactly_one_process(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, when: str, logs: list[str]
) -> None:
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    runtime = runner.LocalRuntime(folder)
    if when != "waiting":
        monkeypatch.setenv("LUML_RUNNER_WAIT_SECONDS", "0")
    stop = runner.LocalRuntime.stop
    parking = asyncio.Event()
    proceed = asyncio.Event()

    async def blocked_stop(local: runner.LocalRuntime) -> None:
        if not parking.is_set():
            parking.set()
            await proceed.wait()
        await stop(local)

    monkeypatch.setattr(runner.LocalRuntime, "stop", blocked_stop)
    agent.scenarios(
        {
            "steps": [
                {
                    "delay": 0,
                    "output": "Started once",
                    "ask": {"kind": "question", "text": "Which month?"},
                },
                {"delay": 0, "ask": {"kind": "question", "text": "Again?"}},
            ]
        }
    )
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START.model_copy(update={"texts": TEXTS}), run))
        await agent.next("started")
        await agent.next("question")
        initial = runtime.marker.read_text()
        assert initial
        kept = agent.registry.path(REPO.key) / "data"
        kept.write_text("downloaded")
        home = folder / "home" / "history"
        home.write_text("conversation")
        if when != "waiting":
            await parking.wait()
        if when == "parked":
            proceed.set()
            while runtime.marker.exists():
                await asyncio.sleep(0.01)
            await agent.send(Probe(session_id=run))
        answer_id = uuid4()
        answer = Resume(session_id=run, input="February")
        delivered = tasks.create_task(agent.send(answer, answer_id))
        await asyncio.sleep(0)
        if when == "parking":
            assert not delivered.done()
        proceed.set()
        await delivered
        await agent.send(answer, answer_id)
        assert (await agent.next("resumed"))["message_id"] == str(answer_id)
        assert (await agent.next("question"))["text"] == "Again?"
        if when == "waiting":
            assert runtime.marker.read_text() == initial
        assert home.read_text() == "conversation"
        assert kept.read_text() == "downloaded"
        await agent.send(Control(session_id=run, action="stop"))
        assert (await agent.next("ended"))["status"] == "stopped"
    assert not folder.exists()
    assert not runtime.marker.exists()
    if when != "waiting":
        assert any("Which month?" in log and "February" not in log for log in logs)
    assert logs[-1].count("February") == 1
    assert logs[-1].count("Started once") == 1
    assert ("Earlier question: Which month?\nAnswer: February" in logs[-1]) == (
        when != "waiting"
    )


@pytest.mark.parametrize("recovery", ["retry", "redelivery", "unavailable"])
async def test_late_answer_after_a_failed_replacement_launch(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, logs: list[str], recovery: str
) -> None:
    run = uuid4()
    answer_id = uuid4()
    answer = Resume(session_id=run, input="February")
    monkeypatch.setenv("LUML_RUNNER_WAIT_SECONDS", "0")
    agent.scenarios(
        {"steps": [{"delay": 0, "ask": {"kind": "question", "text": "Which month?"}}]}
    )
    start = runner.LocalRuntime.start
    failed = False

    def launch(local: runner.LocalRuntime, cwd: Path, command: list[str]) -> None:
        nonlocal failed
        if not failed or recovery != "retry":
            failed = True
            raise OSError("Cannot launch replacement")
        start(local, cwd, command)

    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, run))
        await agent.next("started")
        await agent.next("question")
        monkeypatch.setattr(runner.LocalRuntime, "start", launch)
        if recovery != "retry":
            with pytest.raises(OSError, match="Cannot launch replacement"):
                await agent.send(answer, answer_id)
            if recovery == "unavailable":
                result = await agent.next("ended")
                assert result["status"] == "failed"
                assert "Cannot launch replacement" in str(result["reason"])
                return
            monkeypatch.setattr(runner.LocalRuntime, "start", start)
        await agent.send(answer, answer_id)
        assert failed
        assert (await agent.next("resumed"))["message_id"] == str(answer_id)
        assert (await agent.next("ended"))["status"] == "succeeded"
    assert logs[-1].count("February") == 1
    assert agent.events.empty()


async def test_resume_confirmation_waits_for_receipt_even_on_redelivery(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, logs: list[str]
) -> None:
    run = uuid4()
    answer_id = uuid4()
    answer = Resume(session_id=run, input="February")
    agent.scenarios(
        {"steps": [{"delay": 0, "ask": {"kind": "question", "text": "Which month?"}}]}
    )
    post = httpx2.AsyncClient.post
    accept = asyncio.Event()

    async def hold_receipt(
        client: httpx2.AsyncClient, url: str, *, json: Event
    ) -> httpx2.Response:
        response = await post(client, url, json=json)
        if json["kind"] == "resumed":
            await accept.wait()
        return response

    monkeypatch.setattr(httpx2.AsyncClient, "post", hold_receipt)
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, run))
        await agent.next("started")
        await agent.next("question")
        first = tasks.create_task(agent.send(answer, answer_id))
        receipt = await agent.next("resumed")
        assert receipt["message_id"] == str(answer_id)
        assert not first.done()
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        retry = tasks.create_task(agent.send(answer, answer_id))
        assert await agent.next("resumed") == receipt
        assert not retry.done()
        accept.set()
        await retry
        assert (await agent.next("ended"))["status"] == "succeeded"
    assert logs[-1].count("February") == 1
    assert agent.events.empty()


@pytest.mark.parametrize("probe", [True, False])
@pytest.mark.parametrize("cancelled", [False, True])
async def test_queue_restart_preserves_steer_answer_and_report_or_cleans_up(
    agent: Agent,
    monkeypatch: pytest.MonkeyPatch,
    probe: bool,
    cancelled: bool,
    logs: list[str],
) -> None:
    run = uuid4()
    agent.scenarios(
        {
            "steps": [
                {"delay": 0, "ask": {"kind": "question", "text": "Which?"}},
                {"delay": 0, "output": "Continuing"},
            ]
        }
    )
    folder = agent.registry.root / "sessions" / run.hex
    runtime = runner.LocalRuntime(folder)
    async with asyncio.timeout(10):
        first = asyncio.create_task(
            agent.send(START.model_copy(update={"texts": TEXTS}), run)
        )
        await agent.next("started")
        await agent.next("question")
        steer_id = uuid4()
        await agent.send(Steer(session_id=run, text="Measure"), steer_id)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        assert runtime.running()
        assert not agent.events.qsize()
        agent.scenarios({"steps": [{"delay": 0, "fail": "Must not rerun"}]})
        actions: list[Action] = [
            Probe(session_id=run) if probe else Control(action="stop", session_id=run)
        ]
        if cancelled:
            actions.extend(
                [Control(action="stop", session_id=run), Release(keys=[REPO.key])]
            )
        else:
            if probe:
                actions.append(Probe(session_id=run))
            actions.append(Resume(session_id=run, input="June"))
        messages = [
            Message(
                run if i == 0 else uuid4(),
                "sessions",
                None,
                action.model_dump(mode="json"),
            )
            for i, action in enumerate(actions)
        ]
        queue = MessageQueue(agent.queue.client, agent.queue.harness, 1)
        monkeypatch.setattr(queue, "fetch_messages", AsyncMock(return_value=messages))
        confirm = AsyncMock()
        monkeypatch.setattr(queue, "confirm", confirm)
        async with asyncio.TaskGroup() as tasks:
            await queue.poll(tasks)
        if not cancelled:
            await agent.next("resumed")
            assert (await agent.next("read"))["message_id"] == str(steer_id)
            assert logs[-1].count("Direction: Measure") == 1
            assert logs[-1].count("June") == 1
        assert (await agent.next("ended"))["status"] == (
            "stopped" if cancelled else "succeeded"
        )
        for msg in messages:
            confirm.assert_any_await(msg.id, {"status": "done"})
        assert agent.events.empty()
        assert not folder.exists()
        assert not runtime.running()
        assert agent.registry.path(REPO.key).exists() != cancelled


@pytest.mark.parametrize("phase", ["running", "parked"])
async def test_client_update_keeps_unfinished_session_and_pending_log(
    agent: Agent, logs: list[str], monkeypatch: pytest.MonkeyPatch, phase: str
) -> None:
    run = uuid4()
    collection = uuid4()
    start = START.model_copy(
        update={"record_experiment": True, "collection_id": collection}
    )
    work = WorkAccess("http://localhost", "work_updated", uuid4(), uuid4())
    opener = AsyncMock(return_value=work)
    agent.queue.harness.open_work = opener
    agent.queue.harness.secrets = {"API_TOKEN": "private-key"}
    upload = AsyncMock(return_value="experiment")
    monkeypatch.setattr(runner, "record", upload)
    registry = agent.registry
    registry.checkout(REPO, {})
    folder = registry.root / "sessions" / run.hex
    for name in ("home", "inputs", "receipts"):
        (folder / name).mkdir(parents=True)
    question = Asked(kind="question", text="Which month?")
    confirmed = "Train ✓\n"
    pending = confirmed + "Training started with private-key\n"
    (folder / "log").write_text(pending + "Which month?\n")
    (folder / "terminal.out").touch()
    (folder / "message.json").write_text(start.model_dump_json())
    (folder / "prompt").write_text(start.prompt)
    (folder / "home" / "step").write_text("1")
    steps = [
        {"delay": 0, "ask": question.model_dump(mode="json")},
        {"delay": 0, "output": "Replacement work_updated"},
    ]
    (folder / "scenario.json").write_text(json.dumps({"steps": steps}))
    state = {
        "phase": phase,
        "log_offset": len(confirmed.encode()),
        "pending_log": len(pending.encode()),
        "question": question.model_dump(mode="json") if phase == "parked" else None,
    }
    (folder / "state.json").write_text(json.dumps(state))
    probe = Probe(session_id=run)
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        if phase == "running":
            program = """
import signal
import sys
from pathlib import Path
from uuid import uuid4
from luml_session_runner.files import publish
from luml_session_runner.scripted import wait_for

folder = Path(sys.argv[1])
answer = wait_for(folder / (sys.argv[2] + ".answer"))
with (folder / "log").open("a") as log:
    log.write(answer + "\\nOriginal process finished\\n")
publish(folder / "report.json", '{"account": "Training complete"}')
publish(folder / "turn", str(uuid4()))
signal.pause()
"""
            runner.LocalRuntime(folder).start(
                registry.path(REPO.key),
                [sys.executable, "-c", program, str(folder), str(question.event_id)],
            )
            (folder / "question.json").write_text(question.model_dump_json())
            first = tasks.create_task(agent.send(probe, run))
            await agent.next("question")
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
        tasks.create_task(agent.send(probe, run))
        await asyncio.sleep(0)
        await agent.send(Resume(session_id=run, input="February"))
        await agent.next("resumed")
        result = await agent.next("ended")
    assert result["status"] == "succeeded"
    assert result["report"] == {
        "account": "Training complete",
        "artifacts": ["experiment"],
    }
    opener.assert_awaited_once_with(start.work_id)
    upload.assert_awaited_once_with(work, run, str(collection))
    assert all("private-key" not in log for log in logs)
    log = harness_text(logs[-1])
    assert log.startswith(
        confirmed + "Training started with [REDACTED:API_TOKEN]\nWhich month?\n"
    )
    assert log.count("Training started") == log.count("February") == 1
    if phase == "running":
        assert log.endswith("February\nOriginal process finished\n")
    else:
        assert log.endswith("February\nReplacement [REDACTED:LUML_API_KEY]\n")
    assert not folder.exists()


async def test_restart_replays_final_report_with_same_event_and_artifact(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = uuid4()
    upload = AsyncMock(return_value="experiment")
    monkeypatch.setattr(runner, "record", upload)
    response = httpx2.AsyncClient.post
    first = True

    async def disconnect(
        client: httpx2.AsyncClient, url: str, *, json: Event
    ) -> httpx2.Response:
        nonlocal first
        result = await response(client, url, json=json)
        if json["kind"] == "ended" and first:
            first = False
            await asyncio.Event().wait()
        return result

    monkeypatch.setattr(httpx2.AsyncClient, "post", disconnect)
    recording = START.model_copy(
        update={"record_experiment": True, "collection_id": uuid4()}
    )
    async with asyncio.timeout(10):
        task = asyncio.create_task(agent.send(recording, run))
        await agent.next("started")
        event = await agent.next("ended")
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await agent.send(Probe(session_id=run), run)
    assert await agent.next("ended") == event
    upload.assert_awaited_once()


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        ("loss.x 4\nepoch 2 loss.x: -1.5e-2 done\nOther 1\nloss.x invalid", -0.015),
        ("loss.x 0.1\nloss.x 1e500", None),
        ("loss.x 0.1\nloss.x NaN", None),
        ("loss.x 0.1\nloss.x: -Infinity", None),
        ("loss.x 1.0\rloss.x = +inf\rloss.x .375", 0.375),
        ("lossax 7\nloss.x nan\nloss.x 1e500", None),
    ],
)
async def test_command_measures_last_named_number(
    agent: Agent, output: str, expected: float | None
) -> None:
    agent.scenarios({"steps": [{"delay": 0, "output": output}]})
    await agent.send(
        COMMAND.model_copy(update={"context": {"prisma": {"metric": "loss.x"}}})
    )
    event = await agent.next("ended")
    if expected is None:
        assert event["reason"] == "No measurement for loss.x"
    else:
        assert event["report"] == {"metric": expected}


async def test_measurement_skips_the_multiline_scripted_command(agent: Agent) -> None:
    agent.scenarios({"steps": [{"delay": 0, "output": "No score"}]})
    await agent.send(
        COMMAND.model_copy(
            update={
                "command": "train\nloss.x 99",
                "context": {"prisma": {"metric": "loss.x"}},
            }
        )
    )
    event = await agent.next("ended")
    assert event["reason"] == "No measurement for loss.x"


def test_measurement_carries_partial_numbers_and_ignores_midword_matches() -> None:
    for split in range(1, 21):
        colored = " \x1b[31mmetric=-1.25e2\x1b[m"
        output = "x" * (MEASUREMENT_BLOCK - split) + colored
        assert measurement(StringIO(output), "metric") == -125
    ignored = "x" * (3 * MEASUREMENT_BLOCK) + "metric 8"
    assert measurement(StringIO("metric 2\n" + ignored), "metric") == 2


def test_measurement_cannot_fall_back_to_an_earlier_score_on_long_lines() -> None:
    spacing = " " * (3 * MEASUREMENT_BLOCK)
    for separator in (spacing, spacing + ":" + spacing, "=" + spacing):
        output = "metric 2\nmetric" + separator + "0.95"
        assert measurement(StringIO(output), "metric") == 0.95
    overflow = "metric 2\nmetric " + "9" * (3 * MEASUREMENT_BLOCK)
    with pytest.raises(ValueError, match="No measurement for metric"):
        measurement(StringIO(overflow), "metric")
    assert measurement(StringIO(overflow + "\nmetric 0.75"), "metric") == 0.75


async def test_single_line_progress_keeps_measurement_memory_bounded(
    agent: Agent,
) -> None:
    agent.queue.harness.name = "claude"
    session = runner.Session(
        agent.queue.harness, agent.registry, agent.queue.client, uuid4(), COMMAND
    )
    session.folder.mkdir(parents=True)
    (session.folder / "exit").write_text("0")
    with session.events.open("wb") as file:
        file.write(b"metric 2\n")
        file.write(b"x" * (8 * 1024**2 - 5))
        file.write(b" \x1b[32mmetric=-1.25e2\x1b[m")
    tracemalloc.start()
    try:
        assert session.exited().report == {"metric": -125}
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 4 * 1024**2


async def test_measurement_reads_large_output_incrementally(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent.queue.harness.name = "claude"
    session = runner.Session(
        agent.queue.harness, agent.registry, agent.queue.client, uuid4(), COMMAND
    )
    session.folder.mkdir(parents=True)
    (session.folder / "exit").write_text("0")
    session.events.write_bytes(
        b"metric 5\r\n"
        + b"progress\r" * 100_000
        + b"\xff metric 8\r\n[runner 01:02:03] metric 9\n"
    )
    read = runner.read_session_file

    def small_files_only(path: Path, *, errors: str = "strict") -> str:
        assert path != session.events, "the entire terminal output was loaded at once"
        return read(path, errors=errors)

    monkeypatch.setattr(runner, "read_session_file", small_files_only)
    assert session.exited().report == {"metric": 8}


@pytest.mark.parametrize("release", [False, True])
async def test_cleanup_removes_read_only_trees_without_following_links(
    agent: Agent, release: bool
) -> None:
    if release:
        agent.registry.checkout(REPO, {})
        folder = agent.registry.path(REPO.key)
    else:
        folder = agent.registry.root / "sessions" / uuid4().hex
        folder.mkdir(parents=True)
        (folder / "message.json").write_text(START.model_dump_json())
    kept = agent.path.parent / "memory"
    kept.mkdir()
    (kept / "notes").write_text("shared")
    kept.chmod(0o750)
    cache = folder / "home" / "cache"
    cache.mkdir(parents=True)
    (cache / "data").write_text("downloaded")
    (cache / "memory").symlink_to(kept)
    cache.chmod(0o500)
    cache.parent.chmod(0o500)

    if release:
        await agent.send(Release(keys=[REPO.key]))
        assert not folder.with_suffix(".origin").exists()
    else:
        await agent.sweep()
    assert not folder.exists()
    assert (kept / "notes").read_text() == "shared"
    assert kept.stat().st_mode & 0o777 == 0o750


async def test_failed_sweep_keeps_session_owned_for_retry(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = agent.registry.root / "sessions" / uuid4().hex
    folder.mkdir(parents=True)
    marker = folder / "message.json"
    marker.write_text(START.model_dump_json())
    (folder / "home").mkdir()
    (folder / "home/busy").touch()
    unlink = os.unlink

    def fail_busy(path: str | os.PathLike[str], *, dir_fd: int | None = None) -> None:
        if Path(path).name == "busy":
            raise PermissionError(13, "busy")
        unlink(path, dir_fd=dir_fd)

    with monkeypatch.context() as blocked:
        blocked.setattr(os, "unlink", fail_busy)
        with pytest.raises(PermissionError, match="busy"):
            await agent.sweep()
    assert marker.read_text() == START.model_dump_json()
    await agent.sweep()
    assert not folder.exists()


@pytest.mark.parametrize("orphaned", [True, False])
async def test_sweep_removes_only_unowned_processes_and_sessions(
    agent: Agent, orphaned: bool
) -> None:
    run = uuid4()
    agent.scenarios(
        {"steps": [{"delay": 0, "ask": {"kind": "question", "text": "Which?"}}]}
    )
    first = asyncio.create_task(agent.send(START, run))
    async with asyncio.timeout(10):
        await agent.next("started")
        await agent.next("question")
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        folder = agent.registry.root / "sessions" / run.hex
        runtime = runner.LocalRuntime(folder)
        unmarked = folder.parent / uuid4().hex
        unmarked.mkdir()
        other = runtime.marker.parent / unmarked.name
        other.write_text("unrelated")
        assert runtime.running()
        snapshot = [
            Message(
                run, "sessions", None, Probe(session_id=run).model_dump(mode="json")
            )
        ]
        sweep = runner.Sweep()
        await sweep(agent.queue.harness, snapshot)
        assert runtime.running()
        if orphaned:
            folder.rename(agent.path.parent / "moved")
        else:
            snapshot.clear()
        await sweep(agent.queue.harness, snapshot)
        assert runtime.running()
        sweep.next = 0
        await sweep(agent.queue.harness, snapshot)
        assert not runtime.running()
        assert not runtime.marker.exists()
        if sweep.log_worker:
            await sweep.log_worker
        assert not (agent.registry.root / "access" / run.hex).exists()
        assert not folder.exists()
        assert agent.registry.path(REPO.key).exists()
        assert unmarked.is_dir()
        assert other.read_text() == "unrelated"


async def test_redelivered_command_after_a_confirmed_report_is_not_replayed(
    agent: Agent,
) -> None:
    run = uuid4()
    await agent.send(COMMAND, run)
    assert (await agent.next("ended"))["status"] == "succeeded"
    agent.scenarios({"steps": [{"delay": 0, "fail": "Reran"}]})
    await agent.send(COMMAND, run)
    assert agent.events.empty()


async def test_refusal_reaches_the_process_in_the_platforms_words(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, logs: list[str]
) -> None:
    async def refuse_first(
        client: httpx2.AsyncClient, url: str, *, json: Event
    ) -> httpx2.Response:
        request = client.build_request("POST", url)
        agent.events.put_nowait(json)
        if json["kind"] == "ended" and json["report"] is None:
            return httpx2.Response(
                200, json={"refusal": "an account is required"}, request=request
            )
        return httpx2.Response(204, request=request)

    monkeypatch.setattr(httpx2.AsyncClient, "post", refuse_first)
    agent.scenarios({"steps": [], "bad_reports": 1})
    await agent.send(START.model_copy(update={"texts": TEXTS}))
    await agent.next("started")
    assert (await agent.next("ended"))["report"] is None
    assert (await agent.next("ended"))["report"] == {"account": "Training complete"}
    assert "Try again because an account is required" in logs[-1]


async def test_empty_poll_stops_work_the_board_has_withdrawn(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = uuid4()
    agent.scenarios({"steps": [{"delay": 3600}]})
    empty = httpx2.Response(
        204, request=httpx2.Request("POST", "http://localhost/poll")
    )
    monkeypatch.setattr(agent.queue.client, "post", AsyncMock(return_value=empty))
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, run))
        await agent.next("started")
        await agent.queue.poll(tasks)
        for handler in agent.queue.poll_handlers:
            if isinstance(handler, runner.Sweep) and handler.log_worker:
                await handler.log_worker
    assert not (agent.registry.root / "sessions" / run.hex).exists()
    assert not (agent.registry.root / "processes" / run.hex).exists()
    assert agent.registry.path(REPO.key).is_dir()


async def test_command_exit_status_wins_over_output_in_its_own_terminal(
    agent: Agent, logs: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUML_PRISMA_PAIRING_KEY", "pair_test")
    program = """
import os
import sys
from pathlib import Path
assert os.isatty(0) and os.isatty(1)
assert "LUML_PRISMA_PAIRING_KEY" not in os.environ
assert Path.home() == Path(sys.argv[1]) / "home"
assert Path("model.py").exists()
print("metric 0.9", flush=True)
sys.exit(23)
"""
    monkeypatch.setattr(
        runner,
        "command",
        lambda folder: [sys.executable, "-P", "-c", program, str(folder)],
    )
    command = COMMAND.model_copy(
        update={"context": {"prisma": {"type": "tree_search"}}}
    )
    await agent.send(command)
    event = await agent.next("ended")
    assert event["status"] == "failed"
    assert event["reason"] == "Process exited with status 23"
    assert "Terminal tail:\nmetric 0.9" in logs[-1]


async def test_parallel_sessions_share_live_agent_memory(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    program = """
import sys
from pathlib import Path
from luml_session_runner import scripted

folder = Path(sys.argv[1])
memory = Path(scripted.wait_for(folder / "prompt").splitlines()[-1])
if sys.argv[2] == "reader":
    (memory / "ready").touch()
    assert scripted.wait_for(memory / "note") == "from writer"
else:
    scripted.wait_for(memory / "ready")
    scripted.publish(memory / "note", "from writer")
scripted.play(folder)
"""
    reader = uuid4()
    monkeypatch.setattr(
        runner,
        "command",
        lambda folder: [
            sys.executable,
            "-P",
            "-c",
            program,
            str(folder),
            "reader" if folder.name == reader.hex else "writer",
        ],
    )
    texts = TEXTS.model_copy(update={"instructions": "\n$memory"})
    start = START.model_copy(update={"texts": texts})
    other = REPO.model_copy(update={"key": "other"})
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(start, reader))
        await agent.next("started")
        tasks.create_task(agent.send(start.model_copy(update={"workspaces": [other]})))
        await agent.next("started")
        for _ in range(2):
            assert (await agent.next("ended"))["status"] == "succeeded"
    assert (agent.queue.harness.memory / "note").read_text() == "from writer"


async def attached_output(
    agent: Agent, run: UUID, until: str, monkeypatch: pytest.MonkeyPatch
) -> str:
    transcript = ""

    async def accept(socket: ServerConnection) -> None:
        nonlocal transcript
        async for message in socket:
            transcript += str(message)
            if until in transcript:
                return

    async with serve(accept, "127.0.0.1", 0) as server:
        port = next(iter(server.sockets)).getsockname()[1]
        identity = Identity(
            f"http://127.0.0.1:{port}", "pair_test", agent.registry.agent_id
        )
        monkeypatch.setattr(Identity, "load", lambda path: identity)
        await agent.send(Attach(session_id=run, connection_id=uuid4()))
    return transcript


@pytest.mark.parametrize("command", [False, True])
async def test_child_gets_only_its_credentials_and_environment_output_is_filtered(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, logs: list[str], command: bool
) -> None:
    harness = agent.queue.harness
    access = WorkAccess("https://platform.example", "work_private", uuid4(), uuid4())
    opener = AsyncMock(return_value=access)
    harness.open_work = opener
    harness.secrets = {"API_TOKEN": "private-✓", "GITHUB_TOKEN": "private-✓-long"}
    monkeypatch.setenv("LUML_PRISMA_PAIRING_KEY", "pair_test")
    monkeypatch.setenv("UNRELATED", "client-only")
    collection = uuid4()
    expected = harness.secrets | IDENTITY_ENVIRONMENT
    if not command:
        expected.update(
            LUML_BASE_URL=access.platform_url,
            LUML_API_KEY=access.token,
            LUML_ORGANIZATION_ID=str(access.organization_id),
            LUML_ORBIT_ID=str(access.orbit_id),
            LUML_COLLECTION_ID=str(collection),
        )
    expected_hashes = {
        key: hashlib.sha256(value.encode()).hexdigest()
        for key, value in expected.items()
    }
    program = """
import hashlib
import json
import os
import sys
from pathlib import Path
from luml_session_runner import scripted

folder = Path(sys.argv[1])
required = json.loads(sys.argv[2])
for key, digest in required.items():
    assert hashlib.sha256(os.environ[key].encode()).hexdigest() == digest
assert "LUML_PRISMA_PAIRING_KEY" not in os.environ
assert "UNRELATED" not in os.environ
listing = "\\n".join(f"{k}={v}" for k, v in os.environ.items())
step = {"delay": 0, "output": listing}
if "LUML_API_KEY" in required:
    print(listing, flush=True)
    step["ask"] = {"kind": "question", "text": "Continue?"}
else:
    assert "LUML_API_KEY" not in os.environ
scripted.publish(folder / "scenario.json", json.dumps({"steps": [step]}))
scripted.play(folder)
"""
    monkeypatch.setattr(
        runner,
        "command",
        lambda folder: [
            sys.executable,
            "-P",
            "-c",
            program,
            str(folder),
            json.dumps(expected_hashes),
        ],
    )
    outputs: list[str] = []
    secrets = harness.secrets.copy()
    if command:
        await agent.send(
            COMMAND.model_copy(
                update={
                    "context": {"prisma": {"type": "tree_search"}},
                    "git_identity": IDENTITY,
                }
            )
        )
        opener.assert_not_awaited()
    else:
        secrets["LUML_API_KEY"] = access.token
        run = uuid4()
        start = START.model_copy(
            update={"collection_id": collection, "git_identity": IDENTITY}
        )
        async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
            tasks.create_task(agent.send(start, run))
            await agent.next("started")
            await agent.next("question")
            folder = agent.registry.root / "sessions" / run.hex
            outputs.append((folder / "events").read_text())
            terminal = await attached_output(agent, run, "Continue?\r\n", monkeypatch)
            # Check the raw terminal print separately from the scripted result.
            outputs.extend(terminal.split(start.prompt + "\r\n"))
            await agent.send(Resume(session_id=run, input="Yes"))
            await agent.next("resumed")
        opener.assert_awaited_once_with(START.work_id)
    assert (await agent.next("ended"))["status"] == "succeeded"
    outputs.append(logs[-1])
    for output in outputs:
        assert "pair_test" not in output
        for name, value in secrets.items():
            assert value not in output
            assert f"{name}=[REDACTED:{name}]" in output.splitlines()


async def test_redaction_survives_restart_and_secret_rotation(
    agent: Agent, logs: list[str]
) -> None:
    harness = agent.queue.harness
    harness.secrets = {"PRIVATE": 'before"rotation'}
    opener = AsyncMock(
        return_value=WorkAccess("http://localhost", "work_before", uuid4(), uuid4())
    )
    harness.open_work = opener
    secret = 'before"rotation work_before'
    hidden = "[REDACTED:PRIVATE] [REDACTED:LUML_API_KEY]"
    agent.scenarios(
        {
            "steps": [
                {
                    "delay": 0,
                    "output": secret,
                    "ask": {"kind": "choice", "text": secret, "options": [secret, "B"]},
                }
            ],
            "report": {"account": [{secret: secret}, None, 7]},
        }
    )
    run = uuid4()
    async with asyncio.timeout(10):
        first = asyncio.create_task(agent.send(START, run))
        await agent.next("started")
        asked = await agent.next("choice")
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        folder = agent.registry.root / "sessions" / run.hex
        events = harness_text((folder / "events").read_text())
        assert events.splitlines()[1] == hidden
        access = agent.registry.root / "access" / run.hex
        assert access.stat().st_mode & 0o077 == 0
        assert "pair_test" not in access.read_text()
        harness.secrets = {"PRIVATE": "after-rotation"}
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(agent.send(Probe(session_id=run), run))
            await asyncio.sleep(0)
            await agent.send(Resume(session_id=run, input="B"))
            await agent.next("resumed")
            result = await agent.next("ended")
    assert asked["text"] == hidden
    assert asked["options"] == [hidden, "B"]
    assert result["report"] == {"account": [{hidden: hidden}, None, 7]}
    assert hidden in logs[-1]
    assert "before" not in logs[-1]
    opener.assert_awaited_once_with(START.work_id)
    assert not access.exists()


@pytest.mark.parametrize(
    ("secret", "printed"),
    [
        ("a.b+c", "a.b+c"),
        ("first\r\nprivate", "first\r\nprivate"),
        ("first\r\nprivate", "first\nprivate"),
    ],
)
async def test_failure_and_its_terminal_tail_are_filtered(
    agent: Agent, logs: list[str], secret: str, printed: str
) -> None:
    agent.queue.harness.secrets = {"KEY": secret}
    reason = f"Step failed\r\nbad {printed} and work_test"
    agent.scenarios({"steps": [{"delay": 0, "fail": reason}]})
    await agent.send(START)
    await agent.next("started")
    hidden = "bad [REDACTED:KEY] and [REDACTED:LUML_API_KEY]"
    assert (await agent.next("ended"))["reason"] == "Step failed\r\n" + hidden
    assert "Terminal tail:" in logs[-1]
    assert logs[-1].count(hidden) == 3
    assert "private" not in logs[-1]


# Each check mark adds three bytes. The two terminal line endings and "bad" add seven.
@pytest.mark.parametrize(("repeats", "crosses_cutoff"), [(2731, False), (2726, True)])
async def test_failed_command_discards_terminal_overlap_before_multibyte_output(
    agent: Agent, logs: list[str], repeats: int, crosses_cutoff: bool
) -> None:
    secret = "password-private-suffix"
    agent.queue.harness.secrets = {"KEY": secret}
    output = secret + "✓" * repeats
    agent.scenarios({"steps": [{"delay": 0, "output": output, "fail": "bad"}]})
    await agent.send(
        COMMAND.model_copy(update={"context": {"prisma": {"type": "tree_search"}}})
    )
    assert (await agent.next("ended"))["reason"] == "bad"
    tail = logs[-1].split("Terminal tail:\n")[1]
    assert "suffix" not in logs[-1]
    assert tail.startswith("[REDACTED:KEY]") == crosses_cutoff
    assert tail.endswith("✓\nbad\n")


async def test_work_access_failure_does_not_start_or_echo_details(agent: Agent) -> None:
    agent.queue.harness.open_work = AsyncMock(side_effect=ValueError("private details"))
    await agent.send(START)
    result = await agent.next("ended")
    assert result["status"] == "failed"
    assert result["reason"] == "Could not open session work"


def test_runner_declares_access_capabilities() -> None:
    config = Path(__file__).parents[1] / "capabilities.json"
    declared = json.loads(config.read_text())
    for name in ("skills", "memory", "secrets"):
        assert declared[name]["version"] == 1


@pytest.mark.parametrize(
    "problem", [None, "missing", "corrupt", "duplicate", "interrupted", "temporary"]
)
async def test_selected_orbit_skills_are_checked_and_read_only(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, problem: str | None
) -> None:
    source = agent.path.parent / "source"
    source.mkdir()
    (source / "SKILL.md").write_text(
        "---\nname: review\ndescription: Check work\n---\n"
    )
    tool = source / "tool"
    tool.write_text("run")
    tool.chmod(0o700)
    archive = agent.path.parent / "skill.luml"
    pack_skill(source, archive)
    content = archive.read_bytes()
    access = WorkAccess("http://localhost", "work_selected", uuid4(), uuid4())
    open_work = AsyncMock(return_value=access)
    agent.queue.harness.open_work = open_work
    ids = [uuid4(), uuid4()] if problem in ("duplicate", "interrupted") else [uuid4()]
    collection = uuid4()
    base = f"/v1/organizations/{access.organization_id}/orbits/{access.orbit_id}"
    url = "https://bucket.example/selected"
    downloads: list[str] = []

    failures = [f"{base}/artifacts", "/selected"] if problem == "temporary" else []

    def serve_skill(request: httpx2.Request) -> httpx2.Response:
        if failures and request.url.path == failures[0]:
            failures.pop(0)
            return httpx2.Response(503)
        if str(request.url) == url:
            assert "authorization" not in request.headers
            if downloads and problem == "interrupted":
                raise asyncio.CancelledError
            downloads.append(url)
            data = content if problem != "corrupt" else content[:-1] + b"!"
            return httpx2.Response(200, stream=httpx2.ByteStream(data))
        assert request.headers["authorization"] == "Bearer work_selected"
        if request.url.path == f"{base}/artifacts":
            assert request.url.params["types"] == "skill"
            if "cursor" not in request.url.params:
                return httpx2.Response(
                    200, json={"items": [{"id": str(uuid4())}], "cursor": "next"}
                )
            assert request.url.params["cursor"] == "next"
            rows = [
                {
                    "id": str(skill_id),
                    "collection_id": str(collection),
                    "type": "skill",
                    "status": "uploaded",
                    "name": "Display label",
                    "size": len(content),
                    "file_hash": hashlib.sha256(content).hexdigest(),
                }
                for skill_id in ids
                if problem != "missing"
            ]
            return httpx2.Response(200, json={"items": rows, "cursor": None})
        assert request.url.path in {
            f"{base}/collections/{collection}/artifacts/{key}/download-url"
            for key in ids
        }
        return httpx2.Response(200, json={"url": url})

    monkeypatch.setattr(runner, "PREPARE_RETRY_SECONDS", 0.001)
    monkeypatch.setattr(
        httpx2,
        "AsyncClient",
        partial(httpx2.AsyncClient, transport=httpx2.MockTransport(serve_skill)),
    )
    texts = TEXTS.model_copy(update={"instructions": "\n$skills"})
    start = START.model_copy(update={"skill_ids": ids, "texts": texts})
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    if problem == "interrupted":
        # A killed client cannot run the temporary directory's cleanup.
        monkeypatch.setattr(
            "luml_session_runner.skills.TemporaryDirectory",
            partial(TemporaryDirectory, delete=False),
        )
        with pytest.raises(asyncio.CancelledError):
            await agent.send(start, run)
        assert any(folder.rglob("SKILL.md"))
        assert not (folder / "skills").exists()
        await agent.sweep()
        assert not folder.exists()
        return
    if problem and problem != "temporary":
        await agent.send(start, run)
        result = await agent.next("ended")
        assert result["status"] == "failed"
        assert result["reason"] == "Could not prepare session skills"
        assert not folder.exists()
        return
    agent.scenarios(
        {"steps": [{"delay": 0, "ask": {"kind": "question", "text": "OK?"}}]}
    )
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(start, run))
        await agent.next("started")
        await agent.next("question")
        skills = Path((folder / "prompt").read_text().splitlines()[-1])
        assert [p.name for p in skills.iterdir()] == ["review"]
        assert (skills / "review" / "SKILL.md").read_text() == (
            source / "SKILL.md"
        ).read_text()
        assert (skills / "review" / "tool").stat().st_mode & 0o100
        for path in [skills, *skills.rglob("*")]:
            assert not path.stat().st_mode & 0o222
        await agent.send(Resume(session_id=run, input="Yes"))
        await agent.next("resumed")
        assert (await agent.next("ended"))["status"] == "succeeded"
    open_work.assert_awaited_once_with(start.work_id)
    assert not failures
    assert downloads == [url]
    assert not skills.exists()


def test_texts_of_a_newer_platform_are_ignored() -> None:
    sent = TEXTS.model_dump() | {"later": "Not known yet"}
    assert SessionTexts.model_validate(sent) == TEXTS


async def test_messages_of_a_newer_platform_are_accepted(agent: Agent) -> None:
    later = {"later": "Not known yet"}
    command = COMMAND.model_dump(mode="json") | later
    command["workspace"] |= later
    agent.scenarios({"steps": []})
    await agent.queue.handlers["commands"](
        agent.queue.harness, Message(uuid4(), "commands", None, command)
    )
    assert (await agent.next("ended"))["status"] == "succeeded"
    start = START.model_dump(mode="json") | later
    start["texts"] = TEXTS.model_dump() | later
    assert sessions.validate_python(start) == START.model_copy(update={"texts": TEXTS})
    run = uuid4()
    for message in (
        Steer(session_id=run, text="Go"),
        Resume(session_id=run, input="Yes"),
        Control(session_id=run, action="stop"),
        Probe(session_id=run),
        Attach(session_id=run, connection_id=uuid4()),
        Release(keys=["src"]),
    ):
        assert sessions.validate_python(message.model_dump() | later) == message
    update = {"image": "luml-session:0.2.0", "paired_at": "2026-12-18T00:00:00Z"}
    assert ImageUpdate.model_validate(update | later).image == update["image"]
    upload = {"offset": 0, "number": 0, "url": "u", "index_url": None, "azure": False}
    LogUpload.model_validate(upload | later)
    assert ReportRefused.model_validate({"refusal": "No"} | later).refusal == "No"
    with pytest.raises(ValidationError):
        Ended.model_validate({"status": "stopped"} | later)


def write_skill(folder: Path, text: str) -> Path:
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(text)
    return folder


DISCOVERY_SKILLS = {
    "inspect-schema": ("Check column types", "Inspect nullable columns."),
    "audit-split": ("Check temporal splits", "Verify disjoint date ranges."),
}


def with_discovery_skills(
    agent: Agent, start: Start, monkeypatch: pytest.MonkeyPatch, *, park: bool
) -> tuple[Start, str]:
    def install(root: Path, name: str) -> Path:
        description, body = DISCOVERY_SKILLS[name]
        return write_skill(
            root / name, f"---\nname: {name}\ndescription: {description}\n---\n{body}"
        )

    store = agent.path.parent / "store"
    agent.queue.harness.skills = {"inspect-schema": install(store, "inspect-schema")}

    async def download(
        work: WorkAccess, ids: list[UUID], temp: Path, skills: Path
    ) -> None:
        skills_module.make_read_only(install(skills, "audit-split"))

    monkeypatch.setattr(skills_module, "download_skills", download)
    assert start.texts
    instructions = start.texts.instructions + "\nInspect skills in $skills"
    texts = start.texts.model_copy(update={"instructions": instructions})
    message = start.model_copy(update={"skill_ids": [uuid4()], "texts": texts})
    return message, "inspect-schema" if park else "audit-split"


def assert_skill_discovery(
    folder: Path, selected: str, requests: list[str], systems: list[str] | None = None
) -> None:
    assert f"Inspect skills in {folder / 'skills'}" in requests[0]
    initial = requests[0] + (systems[0] if systems else "")
    for name, (description, body) in DISCOVERY_SKILLS.items():
        assert name in initial
        if systems is None:
            assert f"/{name}/SKILL.md" in initial
        else:
            assert description in initial
        assert body not in initial
        # The skill call immediately precedes the report tool call.
        assert (body in requests[-2]) == (name == selected)


@pytest.mark.parametrize("case", ["none", "agent", "clash", "older platform"])
async def test_agent_skills_are_copied_into_the_session(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    store = agent.path.parent / "store"
    if case != "none":
        agent.queue.harness.skills = {
            "review": write_skill(store / "review", "agent review"),
            "lint": write_skill(store / "lint", "agent lint"),
        }
    access = WorkAccess("http://localhost", "work_selected", uuid4(), uuid4())
    agent.queue.harness.open_work = AsyncMock(return_value=access)

    async def download(
        work: WorkAccess, ids: list[UUID], temp: Path, skills: Path
    ) -> None:
        skills_module.make_read_only(write_skill(skills / "review", "task review"))

    monkeypatch.setattr("luml_session_runner.skills.download_skills", download)
    ids = [uuid4()] if case == "clash" else []
    texts = TEXTS
    if case != "older platform":
        texts = TEXTS.model_copy(update={"skills": "Skills from the platform: $skills"})
    start = START.model_copy(update={"skill_ids": ids, "texts": texts})
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    agent.scenarios(
        {"steps": [{"delay": 0, "ask": {"kind": "question", "text": "OK?"}}]}
    )
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(start, run))
        await agent.next("started")
        await agent.next("question")
        skills = folder / "skills"
        prompt = (folder / "prompt").read_text()
        if case in ("none", "older platform"):
            assert "Skills from the platform" not in prompt
        else:
            assert prompt.endswith(f"\nSkills from the platform: {skills}")
        if case == "none":
            assert not any(skills.iterdir())
        else:
            assert sorted(p.name for p in skills.iterdir()) == ["lint", "review"]
            assert (skills / "review" / "SKILL.md").read_text() == (
                "task review" if case == "clash" else "agent review"
            )
            assert (skills / "lint" / "SKILL.md").read_text() == "agent lint"
            for path in [skills, *skills.rglob("*")]:
                assert not path.is_symlink()
                assert not path.stat().st_mode & 0o222
        await agent.send(Resume(session_id=run, input="Yes"))
        await agent.next("resumed")
        assert (await agent.next("ended"))["status"] == "succeeded"


async def test_continued_session_keeps_its_skills(tmp_path: Path) -> None:
    root = tmp_path / "skills"
    write_skill(root / "review", "first")
    root.chmod(0o700)
    access = WorkAccess("http://localhost", "work_selected", uuid4(), uuid4())
    later = {"lint": write_skill(tmp_path / "store" / "lint", "later")}
    await skills_module.install_skills(access, [], root, later)
    assert [p.name for p in root.iterdir()] == ["review"]
    assert not root.stat().st_mode & 0o222
    root.chmod(0o700)


def test_vanished_agent_skill_is_skipped(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    root = tmp_path / "skills"
    root.mkdir()
    skills_module.copy_agent_skill("gone", tmp_path / "store" / "gone", root)
    assert not any(root.iterdir())
    assert "Agent skill gone not copied" in caplog.text


def test_agent_skill_replaced_during_copy_is_copied_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "skills"
    root.mkdir()
    source = write_skill(tmp_path / "store" / "review", "new")
    copy = shutil.copytree
    calls: list[Path] = []

    def interrupted(src: Path, dst: Path) -> Path:
        calls.append(dst)
        if len(calls) == 1:
            dst.mkdir()
            raise FileNotFoundError(src)
        return copy(src, dst)

    monkeypatch.setattr(shutil, "copytree", interrupted)
    skills_module.copy_agent_skill("review", source, root)
    assert len(calls) == 2
    assert (root / "review" / "SKILL.md").read_text() == "new"


async def test_private_checkouts_and_pushes_use_only_their_hosts_credentials(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent.queue.harness.secrets = {
        "GITHUB_TOKEN": "gh-private",
        "GITLAB_TOKEN": "gl-private",
        "BITBUCKET_TOKEN": "bb-private",
        "OTHER": "session-only",
    }
    credentials = {
        "https://github.com/acme/main": "x-access-token:gh-private",
        "https://gitlab.com/group/lib": "oauth2:gl-private",
        "https://bitbucket.org/team/data": "x-token-auth:bb-private",
        "https://github.com.example/public": None,
        "http://gitlab.com/public": None,
        "https://bitbucket.org:8443/public": None,
    }
    workspaces = [
        Workspace(key=str(i), repository=url, branch="main")
        for i, url in enumerate(credentials)
    ]
    calls: list[tuple[str, str]] = []
    run = subprocess.run

    def serve_remote(
        args: list[str], *, cwd: Path, env: dict[str, str], **options: object
    ) -> None:
        assert all(
            value not in str(args) for value in agent.queue.harness.secrets.values()
        )
        assert "session-only" not in str(env)
        if "--" in args:
            index = args.index("--") + 1
            url = args[index]
            expected = credentials[url]
            calls.append((args[3], url))
            config = run(
                ["git", "config", "--get-urlmatch", "http.extraHeader", url],
                cwd=cwd,
                env=env,
                capture_output=True,
            )
            if expected:
                basic = base64.b64encode(expected.encode())
                assert config.stdout.strip() == b"Authorization: Basic " + basic
                assert basic.decode() not in str(args)
                assert not run(
                    [
                        "git",
                        "config",
                        "--get-urlmatch",
                        "http.extraHeader",
                        "https://other.example/repo",
                    ],
                    cwd=cwd,
                    env=env,
                    capture_output=True,
                ).stdout
            else:
                assert not config.stdout
            args[index] = (agent.path.parent / "model.git").as_uri()
            env["GIT_ALLOW_PROTOCOL"] = "file"
        else:
            assert "Authorization" not in str(env)
        run(args, cwd=cwd, env=env, check=True, capture_output=True)

    monkeypatch.setattr(
        "luml_session_runner.workspaces.run_workspace_command", serve_remote
    )
    await agent.send(START.model_copy(update={"workspaces": workspaces}))
    branches = (await agent.next("started"))["branches"]
    assert isinstance(branches, dict)
    assert set(branches) == {w.key for w in workspaces}
    assert (await agent.next("ended"))["status"] == "succeeded"
    assert calls == [
        (action, url) for action in ("clone", "push") for url in credentials
    ]
    for workspace in workspaces:
        assert agent.registry.repository(workspace.key) == workspace.repository
        config = agent.registry.path(workspace.key) / ".git" / "config"
        assert "Authorization" not in config.read_text()
    public = workspaces[0].model_copy(update={"key": "public"})
    assert public.repository
    credentials[public.repository] = None
    agent.queue.harness.secrets.clear()
    await agent.send(START.model_copy(update={"workspaces": [public]}))
    await agent.next("started")
    assert (await agent.next("ended"))["status"] == "succeeded"


async def test_secret_split_across_terminal_reads_and_log_uploads(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent.queue.harness.secrets = {"SHORT": "pass", "LONG": "pass✓word"}
    run = uuid4()
    agent.scenarios(
        {"steps": [{"delay": 0, "ask": {"kind": "question", "text": "OK?"}}]}
    )
    uploads: list[bytes] = []

    async def upload(
        client: httpx2.AsyncClient, run_id: UUID, path: Path, size: int
    ) -> bool:
        data = path.read_bytes()
        assert size == len(data)
        uploads.append(data)
        return len(uploads) != 2

    monkeypatch.setattr(runner, "upload_log", upload)
    viewer: asyncio.Future[ServerConnection] = (
        asyncio.get_running_loop().create_future()
    )

    async def accept(socket: ServerConnection) -> None:
        viewer.set_result(socket)
        await socket.wait_closed()

    async with (
        asyncio.timeout(10),
        serve(accept, "127.0.0.1", 0) as server,
        asyncio.TaskGroup() as tasks,
    ):
        port = next(iter(server.sockets)).getsockname()[1]
        identity = Identity(f"http://127.0.0.1:{port}", "pair_test", uuid4())
        monkeypatch.setattr(Identity, "load", lambda path: identity)
        tasks.create_task(agent.send(START, run))
        await agent.next("started")
        await agent.next("question")
        session = runner.active[agent.registry.agent_id, run]
        tasks.create_task(agent.send(Attach(session_id=run, connection_id=uuid4())))
        socket = await viewer
        transcript = ""
        while "OK?\r\n" not in transcript:
            transcript += str(await socket.recv())
        # Leave out the upload made right after the start.
        uploads.clear()
        with (
            (session.folder / "events").open("ab", buffering=0) as events,
            (session.folder / "terminal.out").open("ab", buffering=0) as terminal,
        ):
            for output in (events, terminal):
                output.write(b"output: pass\xe2")
            await session.flush_log()
            assert len(uploads) == 1
            assert harness_output(uploads[0]) == b"Train\nOK?\noutput: "
            assert await socket.recv() == "output: "
            for output in (events, terminal):
                output.write(b"\x9c\x93word work_test\n")
        expected = "[REDACTED:LONG] [REDACTED:LUML_API_KEY]\n"
        assert await socket.recv() == expected
        await socket.close()
        await agent.send(Control(action="stop", session_id=run))
        assert (await agent.next("ended"))["status"] == "stopped"
    assert harness_output(uploads[-1]) == harness_output(uploads[0] + expected.encode())
    assert uploads[-1].startswith(uploads[0] + expected.encode())
    assert not (agent.registry.root / "access" / run.hex).exists()
    agent.queue.harness.secrets.clear()
    await agent.sweep()
    assert len(uploads) == 3
    assert uploads[1] == uploads[2]


@pytest.mark.parametrize("name", ["HOME", "LUML_API_KEY", "LUML_PRISMA_PAIRING_KEY"])
async def test_reserved_secret_cannot_replace_session_configuration(
    agent: Agent, name: str
) -> None:
    agent.queue.harness.secrets = {name: "bad-override"}
    await agent.send(START)
    result = await agent.next("ended")
    assert result["status"] == "failed"
    assert "bad-override" not in str(result)
    if name != "HOME":
        assert result["reason"] == (
            f"The agent secret {name} has a name reserved for the client. "
            "Remove it from the agent's secrets."
        )


async def test_secret_cannot_replace_the_git_identity(agent: Agent) -> None:
    agent.queue.harness.secrets = {"GIT_AUTHOR_EMAIL": "bad-override"}
    await agent.send(START.model_copy(update={"git_identity": IDENTITY}))
    result = await agent.next("ended")
    assert result["status"] == "failed"
    assert "bad-override" not in str(result)
    assert result["reason"] == (
        "The agent secret GIT_AUTHOR_EMAIL has the name of the git identity the "
        "platform sets. Remove it from the agent's secrets."
    )
    await agent.send(START)
    await agent.next("started")
    assert (await agent.next("ended"))["status"] == "succeeded"


def test_git_commits_with_only_the_identity_environment(tmp_path: Path) -> None:
    env = Access(secrets={}).environment(None, IDENTITY) | {
        "PATH": os.defpath,
        "HOME": str(tmp_path),
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    git = partial(
        subprocess.run, cwd=tmp_path, env=env, check=True, capture_output=True
    )
    git(["git", "init", "--quiet"])
    git(["git", "commit", "--allow-empty", "--quiet", "--message", "Train"])
    log = git(["git", "log", "-1", "--format=%an|%ae|%cn|%ce"], text=True)
    assert log.stdout.strip() == "|".join(IDENTITY_ENVIRONMENT.values())


@pytest.mark.parametrize(
    ("limit", "unreported", "reason"),
    [
        (None, 10, "The agent ended 10 turns in a row without its final report"),
        (None, 9, None),
        ("1", 1, "The agent ended 1 turn in a row without its final report"),
        ("4", 3, None),
    ],
)
async def test_turns_without_a_report_fail_the_session_at_the_limit(
    agent: Agent,
    monkeypatch: pytest.MonkeyPatch,
    logs: list[str],
    limit: str | None,
    unreported: int,
    reason: str | None,
) -> None:
    if limit:
        monkeypatch.setenv("LUML_RUNNER_MISSING_REPORT_LIMIT", limit)
    agent.scenarios({"steps": [], "unreported_turns": [{"delay": 0}] * unreported})
    await agent.send(START.model_copy(update={"texts": TEXTS}))
    await agent.next("started")
    result = await agent.next("ended")
    if reason:
        assert (result["status"], result["reason"]) == ("failed", reason)
        transcript, error = re.split(r"\[runner \S+\] Failed: ", logs[-1], maxsplit=1)
        assert transcript.count("Please submit") == unreported - 1
        assert error.startswith(reason)
    else:
        assert result["status"] == "succeeded"
        assert logs[-1].count("Please submit") == unreported


async def test_answered_question_starts_the_missing_report_count_again(
    agent: Agent, logs: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUML_RUNNER_MISSING_REPORT_LIMIT", "3")
    turn = {"delay": 0}
    ask = {"delay": 0, "ask": {"kind": "question", "text": "Which split?"}}
    agent.scenarios({"steps": [], "unreported_turns": [turn, turn, ask, turn]})
    run = uuid4()
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START.model_copy(update={"texts": TEXTS}), run))
        await agent.next("started")
        await agent.next("question")
        await agent.send(Resume(session_id=run, input="Validation"))
        await agent.next("resumed")
        assert (await agent.next("ended"))["status"] == "succeeded"
    assert logs[-1].count("Please submit") == 4


async def test_second_question_while_one_is_open_is_ignored(agent: Agent) -> None:
    ask = {"delay": 0, "ask": {"kind": "question", "text": "Which split?"}}
    agent.scenarios({"steps": [], "unreported_turns": [ask]})
    run = uuid4()
    again = agent.registry.root / "sessions" / run.hex / "question.json"
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START.model_copy(update={"texts": TEXTS}), run))
        await agent.next("started")
        await agent.next("question")
        again.write_text(json.dumps({"kind": "question", "text": "Which split again?"}))
        while again.exists():
            await asyncio.sleep(0.01)
        session = runner.active[agent.registry.agent_id, run]
        assert session.state.question
        assert session.state.question.text == "Which split?"
        await agent.send(Resume(session_id=run, input="Validation"))
        # A second reported question would arrive here in place of the resume.
        await agent.next("resumed")
        assert (await agent.next("ended"))["status"] == "succeeded"


@pytest.mark.usefixtures("gated_training")
async def test_accepted_steer_starts_the_missing_report_count_again(
    agent: Agent, logs: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUML_RUNNER_MISSING_REPORT_LIMIT", "2")
    agent.scenarios({"steps": [], "unreported_turns": [{"delay": 0}, {"delay": 7200}]})
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START.model_copy(update={"texts": TEXTS}), run))
        await agent.next("started")
        while not (folder / "training").exists():
            await asyncio.sleep(0.01)
        await agent.send(Steer(session_id=run, text="Use holdout"))
        (folder / "complete").touch()
        await agent.next("read")
        assert (await agent.next("ended"))["status"] == "succeeded"
    assert logs[-1].count("Please submit") == 2


async def test_refused_report_starts_the_missing_report_count_again(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUML_RUNNER_MISSING_REPORT_LIMIT", "2")
    run = uuid4()
    counts: list[int] = []

    async def refuse_first(
        client: httpx2.AsyncClient, url: str, *, json: Event
    ) -> httpx2.Response:
        request = client.build_request("POST", url)
        agent.events.put_nowait(json)
        if json["kind"] == "ended":
            counts.append(runner.active[agent.registry.agent_id, run].missing_reports)
        if json["kind"] == "ended" and json["report"] is None:
            return httpx2.Response(200, json={"refusal": "incomplete"}, request=request)
        return httpx2.Response(204, request=request)

    monkeypatch.setattr(httpx2.AsyncClient, "post", refuse_first)
    agent.scenarios({"steps": [], "unreported_turns": [{"delay": 0}], "bad_reports": 2})
    await agent.send(START.model_copy(update={"texts": TEXTS}), run)
    await agent.next("started")
    assert (await agent.next("ended"))["report"] is None
    assert (await agent.next("ended"))["status"] == "succeeded"
    # One turn without a report, then a refused report: the next one starts at 0.
    assert counts == [1, 0]


@pytest.mark.parametrize(
    ("command", "error"),
    [
        ("cat model.py; echo $PRIVATE; echo score 3; echo score=-1.25", None),
        ("echo score 2; exit 23", "Process exited with status 23"),
        ("echo other 2", "No measurement for score"),
        ("echo score 0.8; echo score nan", "No measurement for score"),
    ],
)
async def test_claude_agent_executes_measurements_without_a_harness(
    agent: Agent, logs: list[str], command: str, error: str | None
) -> None:
    agent.queue.harness.name = "claude"
    agent.queue.harness.secrets = {"PRIVATE": "only-inside"}
    agent.path.unlink()
    await agent.send(
        COMMAND.model_copy(
            update={
                "command": command,
                "context": {"prisma": {"metric": "score", "type": "tree_search"}},
            }
        )
    )
    event = await agent.next("ended")
    if error:
        assert event["status"] == "failed"
        assert event["reason"] == error
    else:
        assert event["report"] == {"metric": -1.25}
        assert "seed=1" in logs[-1]
        assert "[REDACTED:PRIVATE]" in logs[-1]
        assert "only-inside" not in logs[-1]


async def test_claude_start_rejects_mismatches_and_missing_executable(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    await agent.send(CLAUDE)
    assert (await agent.next("ended"))["reason"] == "Unsupported harness"
    agent.queue.harness.name = "claude"
    await agent.send(START)
    assert (await agent.next("ended"))["reason"] == "Unsupported harness"
    await agent.send(CLAUDE.model_copy(update={"texts": None}))
    assert (await agent.next("ended"))["reason"] == "Missing session instructions"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "key-for-test")
    monkeypatch.setenv("PATH", "")
    await agent.send(CLAUDE)
    result = await agent.next("ended")
    assert result["status"] == "failed"
    assert result["reason"] == "Claude Code executable not found"


@pytest.fixture
def claude_executable(agent: Agent, monkeypatch: pytest.MonkeyPatch) -> Path:
    agent.queue.harness.name = "claude"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    binary = agent.path.parent / "claude"
    binary.touch(mode=0o700)
    monkeypatch.setenv("PATH", str(binary.parent))
    return binary


@pytest.mark.parametrize("park_again", [False, True])
async def test_claude_completes_question_batch_after_parking(
    agent: Agent,
    claude_executable: Path,
    monkeypatch: pytest.MonkeyPatch,
    park_again: bool,
) -> None:
    claude_executable.write_text(f"""#!{sys.executable}
import json
import sys
from pathlib import Path
from luml_session_runner.claude import Hook, handle_hook
from luml_session_runner.files import publish, wait_for_feedback
from luml_session_runner.redaction import Redactor

folder = Path.home().parent
if not Path("asked").exists():
    Path("asked").touch()
    event = Hook(hook_event_name="PreToolUse", tool_name="AskUserQuestion",
                 tool_input={{"questions": [
                     {{"question": "Which split?", "options": []}},
                     {{"question": "Which month?", "options": []}},
                     {{"question": "Which metric?",
                       "options": [{{"label": "loss"}}, {{"label": "accuracy"}}]}}
                 ]}})
    handle_hook(folder, event, Redactor({{}}))
publish(folder / "report.json", json.dumps({{"account": sys.argv[-1]}}))
wait_for_feedback(folder)
""")
    offset = 0
    clock = SimpleNamespace(time=lambda: time.time() + offset, monotonic=time.monotonic)
    monkeypatch.setattr(runner, "time", clock)
    run = uuid4()
    runtime = runner.LocalRuntime(agent.registry.root / "sessions" / run.hex)
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(CLAUDE, run))
        await agent.next("started")
        for index, (question, answer) in enumerate(
            [
                ("Which split?", "holdout"),
                ("Which month?", "June"),
                ("Which metric?", "loss"),
            ]
        ):
            asked = await agent.next("choice" if index == 2 else "question")
            assert asked["text"] == question
            if index == 2:
                assert asked["options"] == ["loss", "accuracy"]
            if index == 1 or (index == 2 and park_again):
                offset += 86400
                while runtime.running():
                    await asyncio.sleep(0.01)
            answer_id = uuid4()
            action = Resume(session_id=run, input=answer)
            await agent.send(action, answer_id)
            if index == 1:
                await agent.send(action, answer_id)
            assert (await agent.next("resumed"))["message_id"] == str(answer_id)
        report = (await agent.next("ended"))["report"]
    assert isinstance(report, dict)
    assert report["account"].endswith(
        "Earlier question: Which split?\nAnswer: holdout\n"
        "Earlier question: Which month?\nAnswer: June\n"
        "Earlier question: Which metric?\nAnswer: loss"
    )
    for answer in ("holdout", "June", "loss"):
        assert report["account"].count(answer) == 1
    assert agent.events.empty()


async def test_claude_controls_reach_detached_tools_after_client_restart(
    agent: Agent, claude_executable: Path
) -> None:
    claude_executable.write_text(f"""#!{sys.executable}
import os
import subprocess
import sys
from pathlib import Path
assert os.isatty(0) and os.isatty(1)
assert "--dangerously-skip-permissions" in sys.argv
assert "--print" not in sys.argv
assert os.environ["DISABLE_UPDATES"] == "1"
subprocess.run(
    ["sh", "-c", "sleep 3600 </dev/null >/dev/null 2>&1 & echo $! > worker"],
    start_new_session=True,
    check=True,
)
tool = subprocess.Popen(["sleep", "3600"], start_new_session=True)
Path("pid.tmp").write_text(str(tool.pid))
Path("pid.tmp").rename("pid")
tool.wait()
""")
    run = uuid4()
    pid = agent.registry.path(REPO.key) / "pid"
    async with asyncio.timeout(10):
        first = asyncio.create_task(agent.send(CLAUDE, run))
        await agent.next("started")
        while not pid.exists():
            await asyncio.sleep(0.01)
        tool = psutil.Process(int(pid.read_text()))
        worker = psutil.Process(int(pid.with_name("worker").read_text()))
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(agent.send(Probe(session_id=run), run))
            while (agent.registry.agent_id, run) not in runner.active:
                await asyncio.sleep(0)
            await agent.send(Control(action="interrupt", session_id=run))
            await agent.next("interrupted")
            while tool.status() != psutil.STATUS_STOPPED:
                await asyncio.sleep(0.01)
            await agent.send(Resume(session_id=run, input="Continue"))
            await agent.next("resumed")
            while tool.status() == psutil.STATUS_STOPPED:
                await asyncio.sleep(0.01)
            await agent.send(Control(action="stop", session_id=run))
            assert (await agent.next("ended"))["status"] == "stopped"
            try:
                assert not worker.is_running()
            finally:
                if worker.is_running():
                    worker.kill()
        assert not tool.is_running() or tool.status() == psutil.STATUS_ZOMBIE


async def test_claude_retries_missing_and_refused_reports_without_scripted_artifacts(
    agent: Agent,
    claude_executable: Path,
    monkeypatch: pytest.MonkeyPatch,
    logs: list[str],
) -> None:
    claude_executable.write_text(f"""#!{sys.executable}
import json
import subprocess
from pathlib import Path
home = Path.home()
settings = json.loads((home / ".claude/settings.json").read_text())
assert (home / ".claude/skills").samefile(home.parent / "skills")
memory = Path(settings["autoMemoryDirectory"])
(memory / "note").write_text("Shared")
stop = settings["hooks"]["Stop"][0]["hooks"][0]["command"]
report = home.parent / "report.json"
for content in ("{{", '{{"account": "first"}}', '{{"account": "fixed"}}'):
    report.write_text(content)
    subprocess.run(stop, shell=True, input=b'{{"hook_event_name":"Stop"}}', check=True)
""")
    post = httpx2.AsyncClient.post

    async def refuse_first(
        client: httpx2.AsyncClient, url: str, *, json: Event
    ) -> httpx2.Response:
        if json.get("report") == {"account": "first"}:
            return httpx2.Response(
                200,
                json={"refusal": "missing details"},
                request=client.build_request("POST", url),
            )
        return await post(client, url, json=json)

    monkeypatch.setattr(httpx2.AsyncClient, "post", refuse_first)
    record = AsyncMock()
    monkeypatch.setattr(runner, "record", record)
    message = CLAUDE.model_copy(
        update={"record_experiment": True, "collection_id": uuid4()}
    )
    async with asyncio.timeout(10):
        await agent.send(message)
    await agent.next("started")
    assert (await agent.next("ended"))["report"] == {"account": "fixed"}
    assert "Please submit" in logs[-1]
    assert "Try again because missing details" in logs[-1]
    assert (agent.queue.harness.memory / "note").read_text() == "Shared"
    record.assert_not_awaited()


@pytest.mark.parametrize(
    ("login", "secrets", "reason"),
    [
        (
            None,
            {"ANTHROPIC_BASE_URL": "http://localhost"},
            "No Claude Code login on the client's machine. Start the client with "
            "one of: ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN, CLAUDE_CODE_OAUTH_TOKEN",
        ),
        ("ANTHROPIC_API_KEY", {"CLAUDE_CONFIG_DIR": "other"}, "Claude Code settings"),
        (
            "ANTHROPIC_API_KEY",
            {"ANTHROPIC_API_KEY": "key"},
            "The agent secret ANTHROPIC_API_KEY has the name of the Claude Code "
            "login. Remove it from the agent's secrets.",
        ),
        (None, {"CLAUDE_CODE_OAUTH_TOKEN": "key"}, "the Claude Code login"),
    ],
)
@pytest.mark.usefixtures("claude_executable")
async def test_claude_rejects_invalid_launch_settings(
    agent: Agent,
    monkeypatch: pytest.MonkeyPatch,
    login: str | None,
    secrets: dict[str, str],
    reason: str,
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    if login:
        monkeypatch.setenv(login, "key")
    agent.queue.harness.secrets = secrets
    await agent.send(CLAUDE)
    event = await agent.next("ended")
    assert event["status"] == "failed"
    assert reason in str(event["reason"])


@pytest.mark.parametrize(
    ("name", "details", "expected"),
    [
        (
            "StopFailure",
            {"error_details": "Rejected test-key"},
            "Rejected [REDACTED:ANTHROPIC_API_KEY]",
        ),
        (
            "PostToolUse",
            {"tool_response": {"test-key": 1, "[REDACTED:ANTHROPIC_API_KEY]": 2}},
            "Claude Code hook failed",
        ),
    ],
)
async def test_claude_errors_end_the_session_without_exposing_credentials(
    agent: Agent,
    claude_executable: Path,
    logs: list[str],
    name: str,
    details: dict[str, object],
    expected: str,
) -> None:
    event = json.dumps({"hook_event_name": name, **details})
    claude_executable.write_text(f"""#!{sys.executable}
import json
import subprocess
from pathlib import Path
config = json.loads((Path.home() / ".claude/settings.json").read_text())
hook = config["hooks"]["{name}"][0]["hooks"][0]["command"]
subprocess.run(hook, shell=True, input={event.encode()!r}, check=True)
""")
    async with asyncio.timeout(10):
        await agent.send(CLAUDE)
    await agent.next("started")
    result = await agent.next("ended")
    assert result["status"] == "failed"
    assert result["reason"] == expected
    assert expected in logs[-1]
    assert "test-key" not in logs[-1]


@pytest.mark.claude
@pytest.mark.skipif(
    not shutil.which("claude") or not os.geteuid(),
    reason="Requires Claude Code running as a non-root user",
)
@pytest.mark.parametrize("park", [False, True])
async def test_claude_terminal_with_local_messages_api(
    agent: Agent, logs: list[str], monkeypatch: pytest.MonkeyPatch, park: bool
) -> None:
    agent.queue.harness.name = "claude"
    agent.path.unlink()
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    workspace = agent.registry.path(REPO.key)
    if park:
        monkeypatch.setenv("LUML_RUNNER_WAIT_SECONDS", "0")
    start, skill = with_discovery_skills(agent, CLAUDE, monkeypatch, park=park)
    requests: list[str] = []
    systems: list[str] = []
    question = {
        "question": "Which split?",
        "header": "Split",
        "multiSelect": False,
        "options": [
            {"label": "June", "description": "First split"},
            {"label": "July", "description": "Second split"},
        ],
    }
    replies: list[Reply] = [
        (
            "Bash",
            {
                "command": 'echo "note $PRIVATE" > notes.txt; touch running; '
                "while [ ! -f proceed ]; do sleep 0.02; done; env"
            },
        ),
        ("Bash", {"command": 'echo "$PRIVATE" >&2; exit 23'}),
        ("Read", {"file_path": str(workspace / "notes.txt")}),
        ("Bash", {"command": "grep note notes.txt"}),
        ("AskUserQuestion", {"questions": [question]}),
        "I have measured the split.",
        ("Skill", {"skill": skill}),
        (
            "Write",
            {
                "file_path": str(folder / "report.json"),
                "content": '{"account":"Measured"}',
            },
        ),
        "My report is ready.",
    ]
    async with (
        messages(replies, requests, systems=systems) as endpoint,
        asyncio.timeout(45),
        asyncio.TaskGroup() as tasks,
    ):
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-only-for-local-testing")
        agent.queue.harness.secrets = {
            "ANTHROPIC_BASE_URL": endpoint,
            "PRIVATE": "synthetic-hidden-value",
        }
        tasks.create_task(agent.send(start, run))
        await agent.next("started")
        while not (workspace / "running").exists():
            await asyncio.sleep(0.01)
        direction = uuid4()
        await agent.send(Steer(session_id=run, text="Use holdout"), direction)
        assert agent.events.empty()
        (workspace / "proceed").touch()
        assert (await agent.next("read"))["message_id"] == str(direction)
        asked = await agent.next("choice")
        assert asked["text"] == "Which split?"
        assert asked["options"] == ["June", "July"]
        assert (workspace / "notes.txt").read_text() == "note synthetic-hidden-value\n"
        assert "Claude Code" in (folder / "terminal.out").read_text()
        if park:
            while runner.LocalRuntime(folder).running():
                await asyncio.sleep(0.02)
        await agent.send(Resume(session_id=run, input="July"))
        await agent.next("resumed")
        assert (await agent.next("ended"))["report"] == {"account": "Measured"}
    assert not replies
    secrets = agent.queue.harness.secrets | {
        "ANTHROPIC_API_KEY": "sk-ant-only-for-local-testing",
        "LUML_API_KEY": "work_test",
    }
    for name, value in secrets.items():
        assert value not in "".join(requests)
        assert value not in logs[-1]
        assert f"{name}=[REDACTED:{name}]" in requests[1]
        assert logs[-1].count(f"{name}=[REDACTED:{name}]") == 1
    assert "Direction: Use holdout" in requests[1]
    assert "Exit code 23" in requests[2]
    for index in range(1, 5):
        assert requests[index].count("[REDACTED:PRIVATE]") >= index
    if park:
        assert "Answer: July" in requests[5]
    else:
        answer = json.loads(requests[5])[-1]["content"][0]
        assert answer["type"] == "tool_result"
        assert "July" in answer["content"]
    assert "notes.txt" in requests[5]
    assert "Please submit" in requests[6]
    assert_skill_discovery(folder, skill, requests, systems)
    assert "I have measured the split." in logs[-1]
    assert logs[-1].count("Checkouts:") == 1
    assert not folder.exists()


async def test_terminal_disconnect_releases_reader_with_full_queue() -> None:
    socket = AsyncMock()
    blocked = asyncio.Event()
    queued = asyncio.Event()
    readers: list[asyncio.Task[object]] = []

    async def send(frame: str) -> None:
        blocked.set()
        await asyncio.Event().wait()

    async def output() -> AsyncIterator[bytes]:
        reader = asyncio.current_task()
        assert reader is not None
        readers.append(reader)
        yield b"first"
        await blocked.wait()
        for index in range(17):
            if index == 16:
                queued.set()
            yield b"x" * FRAME_SIZE

    socket.send.side_effect = send
    terminal = runner.Terminal(Mock(), Redactor({}))
    async with asyncio.timeout(5):
        stream = asyncio.create_task(terminal.stream(socket, output()))
        await queued.wait()
        stream.cancel()
        with pytest.raises(asyncio.CancelledError):
            await stream
        await asyncio.sleep(0)
        try:
            assert readers[0].done()
        finally:
            readers[0].cancel()
            await asyncio.gather(*readers, return_exceptions=True)
    socket.close.assert_awaited_once()


async def test_terminal_stream_joins_waiting_chunks_without_waiting_for_more() -> None:
    socket = AsyncMock()
    first_sent = asyncio.Event()
    more = asyncio.Event()
    socket.send.side_effect = lambda text: first_sent.set()

    async def output() -> AsyncIterator[bytes | str]:
        yield b"one "
        yield "two "
        yield b"\xe2\x9c"
        await more.wait()
        yield b"\x93 x" + "✓ x".encode() * 39999

    terminal = runner.Terminal(Mock(), Redactor({}))
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        tasks.create_task(terminal.stream(socket, output()))
        await first_sent.wait()
        assert [call.args[0] for call in socket.send.await_args_list] == ["one two "]
        more.set()
    frames = [call.args[0] for call in socket.send.await_args_list]
    assert "".join(frames) == "one two " + "✓ x" * 40000
    assert all(len(frame.encode()) <= FRAME_SIZE for frame in frames)
    socket.close.assert_awaited_once()


@pytest.mark.parametrize("outer", [None, (33, 99)])
def test_supervisor_passes_its_terminal_size_to_the_harness(
    tmp_path: Path, outer: tuple[int, int] | None
) -> None:
    os.mkfifo(tmp_path / "terminal.in")
    # The loop ends on its own: the harness is in its own session.
    script = (
        "trap 'stty size; exit' WINCH; stty size; "
        "for i in $(seq 1000); do sleep 0.01; done"
        if outer
        else "stty size"
    )
    master, slave = os.openpty()
    if outer:
        termios.tcsetwinsize(slave, outer)
    supervisor = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import sys; from pathlib import Path; "
            "from luml_session_runner.local import supervise; "
            "supervise(Path(sys.argv[1]), sys.argv[2:])",
            str(tmp_path),
            "sh",
            "-c",
            script,
        ],
        stdin=slave if outer else subprocess.DEVNULL,
        start_new_session=True,
    )
    os.close(slave)
    output = tmp_path / "terminal.out"

    def lines() -> list[str]:
        return output.read_text().split() if output.exists() else []

    try:
        deadline = time.monotonic() + 10
        while len(lines()) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert lines()[:2] == [str(n) for n in (outer or local.DEFAULT_SIZE)]
        if outer:
            termios.tcsetwinsize(master, (20, 70))
            supervisor.send_signal(signal.SIGWINCH)
            assert supervisor.wait(10) == 0
            assert lines()[2:] == ["20", "70"]
    finally:
        supervisor.kill()
        supervisor.wait()
        os.close(master)


@pytest.mark.parametrize("command", [False, True])
async def test_accepted_result_survives_a_failed_final_state_write(
    agent: Agent,
    monkeypatch: pytest.MonkeyPatch,
    command: bool,
) -> None:
    run = uuid4()
    write = runner.publish
    failed = False

    def fail_once(path: Path, text: str, *, durable: bool = False) -> None:
        nonlocal failed
        if (
            not failed
            and path.name == "state.json"
            and json.loads(text)["phase"] == "finished"
        ):
            failed = True
            raise OSError("No space for the final state")
        write(path, text, durable=durable)

    monkeypatch.setattr(runner, "publish", fail_once)
    message = COMMAND if command else START
    await agent.send(message, run)
    assert failed
    if not command:
        await agent.next("started")
    assert (await agent.next("ended"))["status"] == "succeeded"
    await agent.send(message, run)
    assert agent.events.empty()


@pytest.mark.parametrize(
    "failure", ["artifact", "outgoing.json", "timeout", "truncated"]
)
async def test_transient_failure_preserves_completed_work(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    upload = AsyncMock(return_value="experiment")
    monkeypatch.setattr(runner, "record", upload)
    write = runner.publish
    failed = False
    reports: list[Event] = []

    def fail_once(path: Path, text: str, *, durable: bool = False) -> None:
        nonlocal failed
        if not failed and path.name == failure:
            failed = True
            raise OSError("Temporary write failure")
        write(path, text, durable=durable)

    async def respond(
        client: httpx2.AsyncClient, url: str, *, json: Event
    ) -> httpx2.Response:
        nonlocal failed
        request = client.build_request("POST", url)
        if json["kind"] == "ended":
            reports.append(json)
            if not failed:
                failed = True
                status = 408 if failure == "timeout" else 200
                return httpx2.Response(status, content=b"{", request=request)
        return httpx2.Response(204, request=request)

    monkeypatch.setattr(runner, "publish", fail_once)
    monkeypatch.setattr(httpx2.AsyncClient, "post", respond)
    async with asyncio.timeout(10):
        await agent.send(
            START.model_copy(
                update={"record_experiment": True, "collection_id": uuid4()}
            )
        )
    assert failed
    upload.assert_awaited_once()
    assert len(reports) == (2 if failure in ("timeout", "truncated") else 1)
    assert reports[-1] == reports[0]
    assert reports[-1]["status"] == "succeeded"
    assert reports[-1]["report"] == {
        "account": "Training complete",
        "artifacts": ["experiment"],
    }


@pytest.mark.parametrize("dispatched", [False, True])
async def test_lost_command_during_launch_is_not_executed_twice(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, dispatched: bool
) -> None:
    run = uuid4()
    counter = tmp_path / "counter"
    command = COMMAND.model_copy(update={"command": 'echo ran >> "$COUNTER"'})
    agent.queue.harness.name = "codex"
    agent.queue.harness.secrets["COUNTER"] = str(counter)

    attempts = 0

    def launch(runtime: local.LocalRuntime, cwd: Path, args: list[str]) -> None:
        nonlocal attempts
        attempts += 1
        if dispatched:
            subprocess.run(args, cwd=cwd, env=runtime.environment, check=True)
        raise asyncio.CancelledError

    monkeypatch.setattr(local.LocalRuntime, "start", launch)
    with pytest.raises(asyncio.CancelledError):
        await agent.send(command, run)
    await agent.send(Probe(session_id=run), run)
    assert attempts == 1
    if dispatched:
        assert counter.read_text() == "ran\n"
    else:
        assert not counter.exists()
    event = await agent.next("ended")
    assert event["status"] == "failed"
    assert event["reason"] == "Session process was lost"
    assert event["report"] == {"failure": "runner"}


async def test_heartbeat_after_accepted_result_cannot_interrupt_replay(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = uuid4()
    accepted = asyncio.Event()
    reports: list[Event] = []
    monkeypatch.setattr(runner, "HEARTBEAT_SECONDS", 0)

    async def respond(
        client: httpx2.AsyncClient, url: str, *, json: Event
    ) -> httpx2.Response:
        request = client.build_request("POST", url)
        if json["kind"] == "heartbeat":
            await accepted.wait()
            return httpx2.Response(
                409, json={"detail": "Run already ended"}, request=request
            )
        if json["kind"] == "ended":
            reports.append(json)
            if len(reports) == 1:
                accepted.set()
                raise httpx2.ReadError("Dropped result response")
        return httpx2.Response(204, request=request)

    monkeypatch.setattr(httpx2.AsyncClient, "post", respond)
    async with asyncio.timeout(10):
        await agent.send(COMMAND, run)
    assert len(reports) == 2
    assert reports[0] == reports[1]
    assert (agent.registry.root / "finished" / run.hex).exists()
    assert not (agent.registry.root / "sessions" / run.hex).exists()


@pytest.mark.parametrize("kind", ["heartbeat", "ended"])
@pytest.mark.parametrize("code", [302, 401, 403, 404])
async def test_ingress_failure_retries_the_same_report(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, kind: str, code: int
) -> None:
    run = uuid4()
    post = httpx2.AsyncClient.post
    attempts: list[Event] = []
    if kind == "heartbeat":
        agent.scenarios({"steps": [{"delay": 3600}]})
        monkeypatch.setattr(runner, "HEARTBEAT_SECONDS", 0)

    async def route(
        client: httpx2.AsyncClient, url: str, *, json: Event
    ) -> httpx2.Response:
        if json["kind"] == kind:
            attempts.append(json)
            if len(attempts) == 1:
                return httpx2.Response(
                    code, text="no route", request=client.build_request("POST", url)
                )
        return await post(client, url, json=json)

    monkeypatch.setattr(httpx2.AsyncClient, "post", route)
    async with asyncio.timeout(8), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START if kind == "heartbeat" else COMMAND, run))
        if kind == "heartbeat":
            await agent.next("started")
            await agent.next("heartbeat")
            monkeypatch.setattr(runner, "HEARTBEAT_SECONDS", 30)
            assert runner.LocalRuntime(
                agent.registry.root / "sessions" / run.hex
            ).running()
            await agent.send(Control(action="stop", session_id=run))
        assert (await agent.next("ended"))["status"] == (
            "stopped" if kind == "heartbeat" else "succeeded"
        )
    assert attempts[0] == attempts[1]


@pytest.mark.parametrize(
    ("code", "detail"),
    [
        (401, "Not authenticated"),
        (403, "This endpoint requires agent authentication."),
        (404, "Run not found"),
        (410, "This session is being replaced"),
    ],
)
async def test_terminal_heartbeat_failure_stops_process_before_confirmation(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, code: int, detail: str
) -> None:
    run = uuid4()
    runtime = runner.LocalRuntime(agent.registry.root / "sessions" / run.hex)
    agent.scenarios({"steps": [{"delay": 3600}]})
    monkeypatch.setattr(runner, "HEARTBEAT_SECONDS", 0)

    async def reject(
        client: httpx2.AsyncClient, url: str, *, json: Event
    ) -> httpx2.Response:
        assert json["kind"] == "heartbeat"
        assert runtime.running()
        return httpx2.Response(
            code, json={"detail": detail}, request=client.build_request("POST", url)
        )

    async def confirm(message_id: UUID, outcome: dict[str, str]) -> None:
        assert message_id == run
        assert outcome["status"] == "failed"
        assert not runtime.running()

    monkeypatch.setattr(httpx2.AsyncClient, "post", reject)
    monkeypatch.setattr(agent.queue, "confirm", confirm)
    agent.queue.processing.add(run)
    message = Message(run, "commands", None, COMMAND.model_dump(mode="json"))
    try:
        async with asyncio.timeout(5):
            await agent.queue.handle_and_confirm(message)
        assert run not in agent.queue.processing
    finally:
        await runtime.stop()


async def test_failed_interrupt_keeps_monitoring_the_live_session(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = uuid4()
    agent.scenarios({"steps": [{"delay": 3600}]})
    monkeypatch.setattr(runner, "HEARTBEAT_SECONDS", 0)
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, run))
        await agent.next("started")
        session = runner.active[agent.registry.agent_id, run]
        with monkeypatch.context() as patch:
            patch.setattr(
                session.runtime,
                "send_signal",
                AsyncMock(side_effect=OSError("offline")),
            )
            with pytest.raises(OSError, match="offline"):
                await agent.send(Control(action="interrupt", session_id=run))
        assert not session.state.interrupted
        saved = runner.State.model_validate_json(
            (session.folder / "state.json").read_bytes()
        )
        assert not saved.interrupted
        await agent.next("heartbeat")
        await agent.send(Control(action="stop", session_id=run))


async def test_large_log_is_filtered_incrementally_before_confirmation(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = agent.queue.harness
    key = "test-boundary-value"
    harness.secrets = {"PRIVATE": key}
    session = runner.Session(
        harness, agent.registry, agent.queue.client, uuid4(), START
    )
    session.folder.mkdir(parents=True)
    data = (b"x" * (256 * 1024 - 7) + key.encode() + b"\n") * 12 + b"test-bound"
    session.events.write_bytes(data)
    blocks: list[int] = []
    redact = Redactor.chunk

    def observe(
        self: Redactor, data: bytes, *, final: bool, skip: int = 0
    ) -> tuple[bytes, bytes]:
        blocks.append(len(data))
        return redact(self, data, final=final, skip=skip)

    monkeypatch.setattr(Redactor, "chunk", observe)
    await session.flush_log()
    expected = data.removesuffix(b"test-bound").replace(
        key.encode(), b"[REDACTED:PRIVATE]"
    )
    assert session.log.read_bytes() == expected
    assert session.state.log_offset == len(expected)
    assert max(blocks) < len(data) // 2
    with session.log.open("ab") as stale:
        stale.write(b"interrupted write")
    with session.events.open("ab") as events:
        events.write(b"ary-value\ntest-bound")
    await session.flush_log(final=True)
    assert session.log.read_bytes() == expected + b"[REDACTED:PRIVATE]\ntest-bound"
    assert session.state.events_offset == session.events.stat().st_size


async def test_unconfirmed_log_reaches_disk_before_its_upload(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = runner.Session(
        agent.queue.harness, agent.registry, agent.queue.client, uuid4(), START
    )
    session.folder.mkdir(parents=True)
    session.events.write_bytes(b"training\n")
    synced: set[int] = set()
    sync = os.fsync

    def observe(fd: int) -> None:
        sync(fd)
        synced.add(os.fstat(fd).st_ino)

    async def upload(
        client: httpx2.AsyncClient, run_id: UUID, path: Path, size: int
    ) -> bool:
        assert path.stat().st_ino in synced
        assert (path.parent / "state.json").stat().st_ino in synced
        return False

    monkeypatch.setattr(os, "fsync", observe)
    monkeypatch.setattr(runner, "upload_log", upload)
    await session.flush_log(final=True)
    assert session.state.pending_log == len(b"training\n")


async def test_result_survives_a_failed_log_checkpoint(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = uuid4()
    write = runner.publish
    failed = False

    def fail_once(path: Path, text: str, *, durable: bool = False) -> None:
        nonlocal failed
        if (
            not failed
            and path.name == "state.json"
            and json.loads(text)["pending_log"]
            and "Pushed to " in (path.parent / "log").read_text()
        ):
            failed = True
            raise OSError("Temporary error checkpointing the log")
        write(path, text, durable=durable)

    monkeypatch.setattr(runner, "publish", fail_once)
    await agent.send(START, run)
    assert failed
    await agent.next("started")
    assert (await agent.next("ended"))["status"] == "succeeded"


async def test_fast_command_keeps_its_last_unterminated_measurement(
    agent: Agent, logs: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    agent.queue.harness.name = "codex"

    def finish_before_start_returns(
        runtime: local.LocalRuntime, cwd: Path, args: list[str]
    ) -> None:
        with (runtime.folder / "terminal.out").open("ab") as terminal:
            subprocess.run(args, cwd=cwd, stdout=terminal, check=True)
        (runtime.folder / "exit").write_text("0")

    monkeypatch.setattr(local.LocalRuntime, "start", finish_before_start_returns)
    await agent.send(
        COMMAND.model_copy(update={"command": r"printf 'metric 1\nmetric 2'"})
    )
    assert (await agent.next("ended"))["report"] == {"metric": 2}
    assert "metric 1\nmetric 2\n" in logs[-1]


@pytest.mark.parametrize("command", [False, True])
async def test_completed_work_is_kept_after_a_temporary_push_failure(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, command: bool
) -> None:
    run = uuid4()
    pushes = 0
    original = workspaces.git

    def flaky_push(
        directory: Path,
        *args: str,
        remote: dict[str, str] | None = None,
        stop: threading.Event | None = None,
    ) -> None:
        nonlocal pushes
        original(directory, *args, remote=remote, stop=stop)
        if args[0] == "push":
            pushes += 1
            if pushes == 1:
                raise GitError(
                    "push", "fatal: unable to access repository: returned error: 503"
                )

    monkeypatch.setattr(workspaces, "git", flaky_push)
    message: Start | Run = START
    if command:
        agent.queue.harness.name = "claude"
        message = COMMAND.model_copy(
            update={"command": "echo training >> times; echo metric 7"}
        )
    await agent.send(message, run)
    if not command:
        await agent.next("started")
    event = await agent.next("ended")
    assert event["status"] == "succeeded"
    assert event["report"] == (
        {"metric": 7} if command else {"account": "Training complete"}
    )
    assert pushes == 2
    await agent.send(Probe(session_id=run), run)
    if command:
        assert (agent.registry.path(REPO.key) / "times").read_text() == "training\n"
    assert agent.events.empty()


async def test_final_report_survives_log_write_outage_and_client_restart(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent.queue.harness.name = "codex"
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    command = COMMAND.model_copy(
        update={"command": "echo training >> times; echo metric 9"}
    )
    failures = 0
    blocked = asyncio.Event()
    real = runner.append_log

    async def unavailable(
        events: Path,
        path: Path,
        redactor: Redactor,
        offset: int,
        size: int,
        *,
        final: bool,
    ) -> tuple[int, int]:
        nonlocal failures
        if final:
            failures += 1
            if failures == 3:
                blocked.set()
            raise OSError("Temporary storage failure")
        return await real(events, path, redactor, offset, size, final=final)

    with monkeypatch.context() as outage:
        outage.setattr(runner, "append_log", unavailable)
        task = asyncio.create_task(agent.send(command, run))
        try:
            async with asyncio.timeout(5):
                await blocked.wait()
            pending = Ended.model_validate_json((folder / "outgoing.json").read_bytes())
            assert pending.report == {"metric": 9}
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    await agent.send(Probe(session_id=run), run)
    result = await agent.next("ended")
    assert result["event_id"] == str(pending.event_id)
    assert result["status"] == "succeeded"
    assert result["report"] == {"metric": 9}
    assert (agent.registry.path(REPO.key) / "times").read_text() == "training\n"
    assert agent.events.empty()


@pytest.mark.parametrize("restart", [False, True])
async def test_lost_interrupt_reply_resumes_before_reporting_healthy_again(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, restart: bool
) -> None:
    run = uuid4()
    agent.scenarios({"steps": [{"delay": 3600}]})
    suspended = False
    recovering = False
    resumed = asyncio.Event()
    lost = asyncio.Event()

    async def signal_worker(
        runtime: local.LocalRuntime, action: signal.Signals
    ) -> None:
        nonlocal suspended
        if action == signal.SIGSTOP:
            suspended = True
            raise OSError("Lost pause response")
        if action == signal.SIGCONT:
            if not recovering:
                lost.set()
                raise OSError("Runtime unavailable")
            suspended = False
            resumed.set()

    async with asyncio.timeout(6), asyncio.TaskGroup() as tasks:
        work = tasks.create_task(agent.send(START, run))
        await agent.next("started")
        session = runner.active[agent.registry.agent_id, run]
        with monkeypatch.context() as outage:
            outage.setattr(local.LocalRuntime, "send_signal", signal_worker)
            with pytest.raises(OSError, match="Lost pause response"):
                await agent.send(Control(action="interrupt", session_id=run))
            session.next_heartbeat = 0
            async with asyncio.timeout(2):
                await lost.wait()
            assert agent.events.empty()
            if restart:
                work.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await work
                tasks.create_task(agent.send(Probe(session_id=run), run))
            recovering = True
            await resumed.wait()
            assert not suspended
            assert not runner.active[agent.registry.agent_id, run].state.interrupted
        await agent.send(Control(action="stop", session_id=run))


@pytest.mark.parametrize(
    ("colored", "expected"),
    [
        (r"\033[32mscore 2\033[0m", 2),
        (r"\033[1msco\033[0mre = \033[38;5;202m-1.25e2\033[0m", -125),
        (r"score \033[38:5:4mNaN\033[m", None),
        (r"\033[2Kscore \033[1m+Inf\033[0m", None),
    ],
)
async def test_colored_measurement_supersedes_an_earlier_value(
    agent: Agent, logs: list[str], colored: str, expected: float | None
) -> None:
    agent.queue.harness.name = "codex"
    await agent.send(
        COMMAND.model_copy(
            update={
                "command": rf"printf 'score 1\n{colored}\n'",
                "context": {"prisma": {"metric": "score"}},
            }
        )
    )
    result = await agent.next("ended")
    if expected is None:
        assert result["reason"] == "No measurement for score"
    else:
        assert result["report"] == {"metric": expected}
    assert "\x1b[" in logs[-1]
