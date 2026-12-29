import asyncio
import threading
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx2
import pytest
from luml_prisma.client import WorkAccess

import test_runner
from luml_runner_protocol import Control
from luml_session_runner import runner, workspaces
from test_runner import REPO, START, Agent

agent = test_runner.agent


def response_error(status: int) -> httpx2.HTTPStatusError:
    request = httpx2.Request("POST", "http://localhost/work")
    return httpx2.HTTPStatusError(
        "private details",
        request=request,
        response=httpx2.Response(status, request=request),
    )


@pytest.mark.parametrize("failure", ["timeout", "busy", "refused", "exhausted"])
async def test_open_work_retries_only_temporary_failures(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    monkeypatch.setattr(runner, "PREPARE_RETRY_SECONDS", 0.001)
    access = WorkAccess("http://localhost", "work_selected", uuid4(), uuid4())
    attempts = {
        "timeout": [httpx2.ReadTimeout("private details"), access],
        "busy": [response_error(503), response_error(429), access],
        "refused": [response_error(403)],
        "exhausted": [response_error(502)] * 3,
    }[failure]
    open_work = AsyncMock(side_effect=attempts)
    agent.queue.harness.open_work = open_work
    await agent.send(START)
    assert open_work.await_count == len(attempts)
    assert all(call.args == (START.work_id,) for call in open_work.await_args_list)
    if failure in ("refused", "exhausted"):
        result = await agent.next("ended")
        assert result["status"] == "failed"
        assert result["reason"] == "Could not open session work"
        assert not agent.registry.path(REPO.key).exists()
    else:
        await agent.next("started")
        assert (await agent.next("ended"))["status"] == "succeeded"
    assert agent.events.empty()


async def test_stop_preempts_a_work_retry(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "PREPARE_RETRY_SECONDS", 3600)
    attempted = asyncio.Event()

    async def unavailable(work_id: UUID) -> WorkAccess:
        attempted.set()
        raise httpx2.ReadTimeout("private details")

    open_work = AsyncMock(side_effect=unavailable)
    agent.queue.harness.open_work = open_work
    run = uuid4()
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, run))
        await attempted.wait()
        await agent.send(Control(action="stop", session_id=run))
    outcome = await agent.next("ended")
    assert outcome["status"] == "stopped", outcome.get("reason")
    assert open_work.await_count == 1
    assert not agent.registry.path(REPO.key).exists()


@pytest.mark.parametrize("mode", ["recovery", "permanent", "exhausted", "stop"])
async def test_initial_clone_retries_only_the_unpublished_tree(
    agent: Agent, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    delay = 3600 if mode == "stop" else 0.001
    monkeypatch.setattr(workspaces, "CLONE_RETRY_SECONDS", delay)
    git = workspaces.git
    attempted = threading.Event()
    calls: list[str] = []

    def interrupted(
        directory: Path,
        *args: str,
        remote: dict[str, str] | None = None,
        stop: threading.Event | None = None,
    ) -> None:
        calls.append(args[0])
        if args[0] == "clone":
            tree = directory / "tree"
            assert not tree.exists()
            if mode != "recovery" or len(calls) < 3:
                tree.mkdir()
                (tree / "partial").write_text("unfinished")
                attempted.set()
                status = 403 if mode == "permanent" else 503
                raise workspaces.GitError("clone", f"returned error: {status}")
        git(directory, *args, remote=remote, stop=stop)

    monkeypatch.setattr(workspaces, "git", interrupted)
    run = uuid4()
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, run))
        if mode == "stop":
            assert await asyncio.to_thread(attempted.wait, 5)
            await agent.send(Control(action="stop", session_id=run))
    tree = agent.registry.path(REPO.key)
    if mode == "recovery":
        assert calls == ["clone", "clone", "clone", "switch", "push"]
        await agent.next("started")
        assert (await agent.next("ended"))["status"] == "succeeded"
        assert (tree / "model.py").read_text() == "seed=1\n"
        assert not (tree / "partial").exists()
    else:
        assert calls == ["clone"] * (3 if mode == "exhausted" else 1)
        assert not tree.exists()
        assert (await agent.next("ended"))["status"] == (
            "stopped" if mode == "stop" else "failed"
        )
    assert not list(tree.parent.glob(".checkout-*"))
