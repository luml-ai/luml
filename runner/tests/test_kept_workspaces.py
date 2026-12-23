import asyncio
import threading
from multiprocessing import get_context
from multiprocessing.synchronize import Event
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest

import test_runner
from luml_runner_protocol import Run, Start, Workspace
from luml_session_runner import workspaces
from test_runner import COMMAND, REPO, START, Agent

agent = test_runner.agent


@pytest.mark.parametrize("kind", ["run", "debug", "fork", "closing"])
@pytest.mark.parametrize("child", [False, True])
async def test_search_does_not_replace_a_missing_attempt_with_its_source(
    agent: Agent, tmp_path: Path, kind: str, child: bool
) -> None:
    registry = agent.registry
    space = REPO
    if child:
        registry.checkout(REPO, {})
        space = Workspace(key="child", parent=REPO.key)
    registry.checkout(space, {})
    tree = registry.path(space.key)
    (tree / "model.py").write_text("candidate")
    tree.rename(tmp_path / "lost")
    tree.with_suffix(".origin").unlink()

    tags = {"type": "tree_search", "task": str(uuid4()), "unit": 2, "kind": kind}
    context = {"prisma": tags}
    action: Start | Run
    if kind == "run":
        agent.queue.harness.name = "codex"
        action = COMMAND.model_copy(
            update={
                "workspace": space,
                "context": context,
                "command": "echo metric 1",
            }
        )
    else:
        action = START.model_copy(update={"workspaces": [space], "context": context})
    await agent.send(action)
    result = await agent.next("ended")
    assert result["status"] == "failed"
    assert "workspace is missing" in str(result["reason"])
    assert result.get("report") == ({"failure": "runner"} if kind == "run" else None)
    assert not tree.exists()


async def test_stop_before_publishing_a_fork_leaves_a_clean_retry(
    agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry = agent.registry
    registry.checkout(REPO, {})
    note = registry.path(REPO.key) / "notes"
    note.write_text("before")
    child = Workspace(key="child", parent=REPO.key)
    tree = registry.path(child.key)
    kept = set(tree.parent.iterdir())
    stopped = threading.Event()
    git = workspaces.git

    def stop_after_switch(
        directory: Path,
        *args: str,
        remote: dict[str, str] | None = None,
        stop: threading.Event | None = None,
    ) -> None:
        git(directory, *args, remote=remote, stop=stop)
        if args[0] == "switch":
            stopped.set()

    with monkeypatch.context() as overrides:
        overrides.setattr(workspaces, "git", stop_after_switch)
        with pytest.raises(workspaces.WorkspaceStoppedError):
            registry.checkout(child, {}, stop=stopped)
    assert set(tree.parent.iterdir()) == kept
    assert note.read_text() == "before"
    note.write_text("after")
    registry.checkout(child, {})
    assert (tree / "notes").read_text() == "after"


def pause_before_publication(
    registry: workspaces.WorkspaceRegistry, space: Workspace, ready: Event
) -> None:
    git = workspaces.git

    def pause(
        directory: Path,
        *args: str,
        remote: dict[str, str] | None = None,
        stop: threading.Event | None = None,
    ) -> None:
        git(directory, *args, remote=remote, stop=stop)
        if args[0] == "switch":
            ready.set()
            threading.Event().wait()

    with patch.object(workspaces, "git", pause):
        registry.checkout(space, {})


@pytest.mark.parametrize("fork", [False, True])
async def test_sweep_reclaims_only_abandoned_checkouts(
    agent: Agent, fork: bool
) -> None:
    registry = agent.registry
    space = REPO
    if fork:
        registry.checkout(REPO, {})
        space = Workspace(key="child", parent=REPO.key)
    target = registry.path(space.key)
    folder = target.parent
    unrelated = folder / ".checkout-unrelated"
    unrelated.mkdir(parents=True)
    (unrelated / "tree").mkdir()
    (unrelated / "tree/keep").write_text("keep")
    (folder / ".checkout-link").symlink_to(unrelated)
    retained = set(folder.iterdir())

    context = get_context("spawn")
    ready = context.Event()
    client = context.Process(
        target=pause_before_publication, args=(registry, space, ready)
    )
    client.start()
    try:
        assert await asyncio.to_thread(ready.wait, 20)
        [staging] = set(folder.iterdir()) - retained
        await agent.sweep()
        assert (staging / "tree/model.py").read_text() == "seed=1\n"
    finally:
        client.kill()
        client.join()

    await agent.sweep()
    assert set(folder.iterdir()) == retained
    assert (unrelated / "tree/keep").read_text() == "keep"
    registry.checkout(space, {})
    assert (target / "model.py").read_text() == "seed=1\n"
