import asyncio
import errno
import json
import os
import socket
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch
from uuid import UUID, uuid4

import httpx2
import pytest

import test_runner
from luml_runner_protocol import LOG_SIZE_HEADER, Run, Start
from luml_session_runner import local, runner
from luml_session_runner.logs import StreamingLog
from luml_session_runner.redaction import Redactor
from test_runner import COMMAND, Agent

agent = test_runner.agent


@pytest.mark.parametrize("fault", ["short", "full", "persistent"])
def test_terminal_drains_worker_output_across_storage_errors(
    tmp_path: Path, fault: str
) -> None:
    data = b"progress 123456\n" * 4096
    saved = bytearray()
    attempts = 0

    def write(block: bytes) -> int:
        nonlocal attempts
        attempts += 1
        if fault == "persistent" or (attempts == 2 and fault == "full"):
            raise OSError(errno.ENOSPC, "No space left")
        count = 7 if attempts == 1 else len(block)
        saved.extend(block[:count])
        return count

    incoming = tmp_path / "terminal.in"
    os.mkfifo(incoming)
    reader, writer = socket.socketpair()
    with reader, writer, incoming.open("r+b", buffering=0) as pipe:
        writer.sendall(data)
        writer.shutdown(socket.SHUT_WR)
        output = nullcontext(Mock(write=write))
        with patch.object(Path, "open", side_effect=[nullcontext(pipe), output]):
            local.relay_terminal(tmp_path, reader.fileno(), None)
        assert not reader.recv(1)
    if fault == "persistent":
        assert (tmp_path / "failure").read_text() == "Could not save terminal output"
    else:
        assert saved == data
        assert not (tmp_path / "failure").exists()


async def test_incomplete_terminal_never_selects_an_earlier_measurement(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent.queue.harness.name = "codex"

    def truncated(runtime: local.LocalRuntime, cwd: Path, args: list[str]) -> None:
        (runtime.folder / "terminal.out").write_text("metric 1\n")
        (runtime.folder / "failure").write_text("Could not save terminal output")
        (runtime.folder / "exit").write_text("0")

    monkeypatch.setattr(local.LocalRuntime, "start", truncated)
    await agent.send(COMMAND)
    result = await agent.next("ended")
    assert result["status"] == "failed"
    assert result["reason"] == "Could not save terminal output"
    assert result["report"] == {"failure": "runner"}


@pytest.mark.skipif(sys.platform != "linux", reason="Uses a per-process file limit")
def test_full_terminal_does_not_block_a_worker_larger_than_the_pty(
    tmp_path: Path,
) -> None:
    os.mkfifo(tmp_path / "terminal.in")
    program = """
import resource
import sys
from pathlib import Path
from luml_session_runner.local import supervise

resource.setrlimit(resource.RLIMIT_FSIZE, (4096, 4096))
supervise(Path.cwd(), [sys.executable, "-c",
    'import os, signal; signal.alarm(5); os.write(1, b"x" * 1048576)'])
"""
    subprocess.run(
        [sys.executable, "-c", program],
        cwd=tmp_path,
        stdin=subprocess.DEVNULL,
        timeout=10,
        check=True,
        start_new_session=True,
    )
    assert (tmp_path / "exit").read_text() == "0"
    assert (tmp_path / "failure").read_text() == "Could not save terminal output"


@pytest.mark.parametrize("restart", [False, True])
async def test_full_log_volume_does_not_hold_the_result_or_drop_the_last_chunk(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, restart: bool
) -> None:
    agent.queue.harness.name = "codex"
    agent.queue.harness.secrets["PRIVATE"] = "synthetic-hidden-value"
    run = uuid4()
    command = COMMAND.model_copy(
        update={
            "command": 'echo ran >> counter; echo "epoch 1 $PRIVATE"; echo metric 9'
        }
    )
    sent = bytearray()
    last = b""
    accepted = asyncio.Event()
    stalled = asyncio.Event()
    real_post = httpx2.AsyncClient.post
    size = 0

    async def no_space(
        events: Path,
        path: Path,
        redactor: Redactor,
        offset: int,
        size: int,
        *,
        final: bool,
    ) -> tuple[int, int]:
        raise OSError(errno.ENOSPC, "Disk full")

    async def post(
        client: httpx2.AsyncClient, url: str, *, json: test_runner.Event
    ) -> httpx2.Response:
        nonlocal size
        if json["kind"] == "ended":
            size = int(url.split("?pending_log=")[1])
            accepted.set()
        return await real_post(client, url, json=json)

    async def put(
        client: httpx2.AsyncClient, url: str, **kwargs: object
    ) -> httpx2.Response:
        nonlocal last
        request = client.build_request("PUT", url)
        if url == "https://bucket.test/chunk":
            assert accepted.is_set()
            content = kwargs["content"]
            assert isinstance(content, bytes)
            last = content
            return httpx2.Response(200, request=request)
        if f"{run}/log/" in url:
            sent.extend(last)
            if restart and not stalled.is_set():
                stalled.set()
                await asyncio.Future[None]()
            return httpx2.Response(204, request=request)
        assert url == f"{run}/log?size={size}"
        return httpx2.Response(
            200,
            json={
                "url": "https://bucket.test/chunk",
                "offset": len(sent),
                "number": len(sent) + 1,
                "index_url": None,
                "azure": False,
                "max_bytes": 79,
            },
            request=request,
        )

    monkeypatch.setattr(runner, "append_log", no_space)
    monkeypatch.setattr(httpx2.AsyncClient, "post", post)
    monkeypatch.setattr(httpx2.AsyncClient, "put", put)
    async with asyncio.timeout(8):
        if restart:
            work = asyncio.create_task(agent.send(command, run))
            try:
                await stalled.wait()
            finally:
                work.cancel()
                await asyncio.gather(work, return_exceptions=True)
        await agent.send(command, run)
    result = await agent.next("ended")
    assert result["report"] == {"metric": 9}
    if restart:
        assert await agent.next("ended") == result
    assert len(sent) == size
    assert sent.count(b"epoch 1 [REDACTED:PRIVATE]") == 1
    assert b"synthetic-hidden-value" not in sent
    assert b"metric 9" in sent
    assert b"Pushed to" in sent
    await agent.send(command, run)
    assert agent.events.empty()
    assert (
        agent.registry.path(test_runner.REPO.key) / "counter"
    ).read_text() == "ran\n"


async def uploaded_bytes(path: Path | StreamingLog, size: int) -> bytes:
    data = (
        path.read_bytes()
        if isinstance(path, Path)
        else b"".join([part async for part in path.read(0, size)])
    )
    assert len(data) == size
    return data


async def interrupt_final_report(
    agent: Agent,
    run: UUID,
    crash: str,
    monkeypatch: pytest.MonkeyPatch,
    message: Start | Run = test_runner.START,
) -> int:
    marker = agent.registry.root / "finished" / run.hex
    post = httpx2.AsyncClient.post
    announced = 0

    async def accept(
        client: httpx2.AsyncClient, url: str, *, json: test_runner.Event
    ) -> httpx2.Response:
        nonlocal announced
        response = await post(client, url, json=json)
        if json["kind"] == "ended":
            announced = int(url.split("?pending_log=")[1])
            if crash != "cleanup":
                await asyncio.Future[None]()
        return response

    persist = runner.persist_session_file

    async def write(path: Path, text: str, *, read: Path | None = None) -> None:
        if path == marker:
            raise asyncio.CancelledError
        await persist(path, text, read=read)

    publish = runner.publish
    failed = False

    def save(path: Path, text: str, *, durable: bool = False) -> None:
        nonlocal failed
        if (
            (not failed or crash == "full")
            and path.name == "state.json"
            and json.loads(text).get("deferred_log")
        ):
            failed = True
            raise OSError(errno.ENOSPC, "Disk full")
        publish(path, text, durable=durable)

    with monkeypatch.context() as interrupted:
        interrupted.setattr(runner, "publish", save)
        interrupted.setattr(httpx2.AsyncClient, "post", accept)
        interrupted.setattr(runner, "persist_session_file", write)
        async with asyncio.timeout(6):
            task = asyncio.create_task(agent.send(message, run))
            try:
                if isinstance(message, Start):
                    await agent.next("started")
                await agent.next("ended")
                if crash != "cleanup":
                    task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
    return announced


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("crash", ["report", "cleanup"])
async def test_withdrawn_session_retains_announced_log_after_restart(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, streaming: bool, crash: str
) -> None:
    run = uuid4()
    root = agent.registry.root
    folder = root / "sessions" / run.hex
    access = root / "access" / run.hex
    marker = root / "finished" / run.hex
    agent.queue.harness.secrets["PRIVATE"] = "value-before-rotation"
    agent.scenarios({"steps": [{"delay": 0, "output": "result value-before-rotation"}]})
    received: list[bytes] = []
    offline = True

    async def upload(
        client: httpx2.AsyncClient, run_id: UUID, path: Path | StreamingLog, size: int
    ) -> bool:
        if offline:
            return False
        assert run_id == run
        assert size == announced
        received.append(await uploaded_bytes(path, size))
        return True

    if streaming:
        monkeypatch.setattr(
            runner, "append_log", AsyncMock(side_effect=OSError(errno.ENOSPC, "Full"))
        )
    monkeypatch.setattr(runner, "upload_log", upload)
    announced = await interrupt_final_report(agent, run, crash, monkeypatch)
    assert announced > 0
    assert not marker.exists()
    with (folder / "events").open("ab") as output:
        output.write(b"after the final report")
    if crash == "report":
        (folder / "log").rename(folder / "filtered-log")
        (folder / "events").rename(folder / "log")
    agent.queue.harness.secrets["PRIVATE"] = "new-value"
    await agent.sweep()
    assert folder.is_dir()
    assert not runner.has_sessions(agent.registry)
    assert access.exists() == streaming
    offline = False
    await agent.sweep()
    await agent.sweep()
    [log] = received
    assert len(log) == announced
    assert log.count(b"result [REDACTED:PRIVATE]") == 1
    assert b"value-before-rotation" not in log
    assert b"after the final report" not in log
    assert not folder.exists()
    assert not marker.exists()
    assert not access.exists()
    assert agent.events.empty()


@pytest.mark.parametrize("command", [False, True])
async def test_withdrawn_log_uses_board_limit_if_all_metadata_writes_fail(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, command: bool
) -> None:
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    agent.queue.harness.secrets["DATA"] = "previous-value"
    agent.scenarios({"steps": [{"delay": 0, "output": "result previous-value"}]})
    full = AsyncMock(side_effect=OSError(errno.ENOSPC, "Disk full"))
    monkeypatch.setattr(runner, "append_log", full)
    message: Run | Start = test_runner.START
    if command:
        agent.queue.harness.name = "codex"
        message = COMMAND.model_copy(
            update={"command": 'echo "result $DATA"; echo metric 42'}
        )
    announced = await interrupt_final_report(agent, run, "full", monkeypatch, message)
    assert announced > 0
    assert (folder / "outgoing.json").exists()
    events = folder / ("terminal.out" if command else "events")
    with events.open("ab") as output:
        output.write(b"unexpected late output")
    agent.queue.harness.secrets["DATA"] = "new-value"
    put = AsyncMock(side_effect=httpx2.ReadError("offline"))
    monkeypatch.setattr(httpx2.AsyncClient, "put", put)
    await agent.sweep()
    assert folder.exists()
    request = httpx2.Request("PUT", "http://localhost")
    url = "https://bucket.test/chunk"
    put.reset_mock()
    put.side_effect = [
        httpx2.Response(
            409, headers={LOG_SIZE_HEADER: str(announced)}, request=request
        ),
        httpx2.Response(
            200,
            json={
                "url": url,
                "number": 1,
                "offset": 0,
                "azure": False,
                "index_url": None,
            },
            request=request,
        ),
        httpx2.Response(200, request=request),
        httpx2.Response(204, request=request),
    ]
    await agent.sweep()
    assert not folder.exists()
    assert put.await_args_list[1].args == (f"{run}/log?size={announced}",)
    log = put.await_args_list[2].kwargs["content"]
    assert len(log) == announced
    assert b"result [REDACTED:DATA]" in log
    assert b"previous-value" not in log
    assert b"unexpected late output" not in log


@pytest.mark.parametrize("final", [False, True])
async def test_withdrawn_log_survives_a_crash_during_an_upload(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, final: bool
) -> None:
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    stalled = asyncio.Event()
    if not final:
        agent.scenarios({"steps": [{"delay": 7200}]})

    async def upload(
        client: httpx2.AsyncClient, run_id: UUID, path: Path, size: int
    ) -> bool:
        if not final or b"Pushed to" in path.read_bytes():
            stalled.set()
            await asyncio.Future[None]()
        return True

    monkeypatch.setattr(runner, "upload_log", upload)
    async with asyncio.timeout(8):
        task = asyncio.create_task(agent.send(test_runner.START, run))
        try:
            await agent.next("started")
            await stalled.wait()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    data = (folder / "log").read_bytes()
    if not final:
        with (folder / "events").open("ab") as output:
            output.write(b"last available line\n")
    received: list[bytes] = []

    async def collect(
        client: httpx2.AsyncClient, run_id: UUID, path: Path | StreamingLog, size: int
    ) -> bool:
        assert run_id == run
        received.append(await uploaded_bytes(path, size))
        return True

    monkeypatch.setattr(runner, "upload_log", collect)
    await agent.sweep()
    [log] = received
    if final:
        assert log == data
    else:
        assert log.startswith(data)
        assert b"last available line" in log
    assert not folder.exists()
    assert agent.events.empty()


@pytest.mark.parametrize("restart", [False, True])
async def test_withdrawal_preserves_output_after_a_successful_periodic_upload(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, restart: bool
) -> None:
    run = uuid4()
    agent.scenarios({"steps": [{"delay": 7200}]})
    agent.queue.harness.secrets["DATA"] = "previous-value"
    root = agent.registry.root
    folder = root / "sessions" / run.hex
    uploads: list[bytes] = []
    first = asyncio.Event()

    async def upload(
        client: httpx2.AsyncClient, run_id: UUID, path: Path | StreamingLog, size: int
    ) -> bool:
        assert run_id == run
        uploads.append(await uploaded_bytes(path, size))
        first.set()
        return len(uploads) != 2

    monkeypatch.setattr(runner, "upload_log", upload)
    async with asyncio.timeout(8):
        task = asyncio.create_task(agent.send(test_runner.START, run))
        try:
            await agent.next("started")
            await first.wait()
            state = runner.State.model_validate_json(
                (folder / "state.json").read_bytes()
            )
            assert state.pending_log == 0
            assert state.log_offset == len(uploads[0])
            with (folder / "events").open("ab") as output:
                output.write(b"last available previous-value\n")
            if restart:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            await agent.sweep()
            assert folder.exists()
            assert not (root / "access" / run.hex).exists()
            assert not runner.has_sessions(agent.registry)
            await agent.sweep()
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    before, after, retry = uploads
    assert retry == after
    assert after.startswith(before)
    assert after.count(b"last available [REDACTED:DATA]") == 1
    assert b"previous-value" not in after
    assert not folder.exists()
    assert not (root / "access" / run.hex).exists()


async def test_withdrawal_skips_already_confirmed_output(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = uuid4()
    root = agent.registry.root
    folder = root / "sessions" / run.hex
    folder.mkdir(parents=True)
    (folder / "message.json").write_text(test_runner.START.model_dump_json())
    (folder / "events").write_bytes(b"saved\n")
    (folder / "log").write_bytes(b"saved\n")
    state = runner.State(phase="running", events_offset=6, log_offset=6)
    (folder / "state.json").write_text(state.model_dump_json())
    (root / "access").mkdir(exist_ok=True)
    (root / "access" / run.hex).write_text(runner.Access(secrets={}).model_dump_json())
    upload = AsyncMock(return_value=True)
    monkeypatch.setattr(runner, "upload_log", upload)
    await agent.sweep()
    upload.assert_not_awaited()
    assert not folder.exists()


async def test_withdrawn_log_can_drain_without_space_for_a_new_marker(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = uuid4()
    root = agent.registry.root
    folder = root / "sessions" / run.hex
    folder.mkdir(parents=True)
    (folder / "message.json").write_text(test_runner.START.model_dump_json())
    (folder / "log").write_bytes(b"final\n")
    state = runner.State(phase="finished", log_end=6, events_offset=6, pending_log=6)
    (folder / "state.json").write_text(state.model_dump_json())
    persist = AsyncMock(side_effect=OSError(errno.ENOSPC, "Disk full"))
    monkeypatch.setattr(runner, "persist_session_file", persist)
    upload = AsyncMock(side_effect=[False, True])
    monkeypatch.setattr(runner, "upload_log", upload)
    sweep = runner.Sweep()
    for attempt in (1, 2):
        sweep.retry_logs = 0
        await sweep(agent.queue.harness, [])
        assert sweep.log_worker is not None
        await sweep.log_worker
        assert upload.await_count == attempt
        assert folder.exists() == (attempt == 1)
    assert upload.await_args_list[-1].args[1:] == (run, folder / "log", 6)


@pytest.mark.parametrize("disk_first", [False, True])
async def test_simultaneous_disk_and_bucket_failure_releases_work_before_recovery(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, disk_first: bool
) -> None:
    agent.queue.harness.name = "codex"
    agent.queue.harness.secrets["PRIVATE"] = "value-before-rotation"
    run = uuid4()
    root = agent.registry.root
    folder = root / "sessions" / run.hex
    access = root / "access" / run.hex
    command = COMMAND.model_copy(
        update={"command": 'echo ran >> times; echo "one $PRIVATE"; echo metric 3'}
    )
    disk_full = True
    offline = True
    real = runner.append_log
    publish = runner.publish
    failed = False
    received: list[bytes] = []

    def final_state(path: Path, text: str, *, durable: bool = False) -> None:
        nonlocal failed
        if (
            not failed
            and path.name == "state.json"
            and json.loads(text)["phase"] == "finished"
        ):
            failed = True
            raise OSError(errno.ENOSPC, "Disk full")
        publish(path, text, durable=durable)

    async def write(
        events: Path,
        path: Path,
        redactor: Redactor,
        offset: int,
        size: int,
        *,
        final: bool,
        limit: int | None = None,
    ) -> tuple[int, int]:
        if disk_full:
            raise OSError(errno.ENOSPC, "Disk full")
        return await real(
            events, path, redactor, offset, size, final=final, limit=limit
        )

    async def upload(
        client: httpx2.AsyncClient, run_id: UUID, path: Path | StreamingLog, size: int
    ) -> bool:
        if offline:
            return False
        received.append(await uploaded_bytes(path, size))
        return True

    monkeypatch.setattr(runner, "publish", final_state)
    monkeypatch.setattr(runner, "append_log", write)
    monkeypatch.setattr(runner, "upload_log", upload)
    async with asyncio.timeout(4):
        await agent.send(command, run)
    assert (await agent.next("ended"))["report"] == {"metric": 3}
    assert failed
    assert folder.is_dir()
    assert not runner.has_sessions(agent.registry)
    assert (root / "finished" / run.hex).exists()
    await agent.send(command, run)
    assert agent.events.empty()
    agent.queue.harness.secrets["PRIVATE"] = "changed"
    with (folder / "terminal.out").open("ab") as terminal:
        terminal.write(b"output after the worker ended")
    saved = access.read_bytes()
    access.write_bytes(
        saved.replace(b"value-before-rotation", b"unrelated-secret-data")
    )
    offline = False
    await agent.sweep()
    assert not received
    assert folder.is_dir()
    access.write_bytes(saved)
    offline = True
    if disk_first:
        disk_full = False
        await agent.sweep()
        assert not access.exists()
        assert folder.is_dir()
    offline = False
    await agent.sweep()
    assert not folder.exists()
    assert not access.exists()
    [log] = received
    assert b"value-before-rotation" not in log
    assert log.count(b"one [REDACTED:PRIVATE]") == 1
    assert b"metric 3" in log
    assert (agent.registry.path(test_runner.REPO.key) / "times").read_text() == "ran\n"
