import asyncio
import contextlib
import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
from lumlflow.flow.daemon.main import QUIET_AFTER_S, Daemon

from tests.helpers.daemon import make_workspace


class _Clock:
    def __init__(self) -> None:
        self.now = 10_000.0

    def __call__(self) -> float:
        return self.now


class _Agent:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.reader = reader
        self.writer = writer
        self.next_id = 0

    async def call(self, method: str, params: dict[str, Any]) -> Any:
        self.next_id += 1
        asked = self.next_id
        line = {"jsonrpc": "2.0", "id": asked, "method": method, "params": params}
        self.writer.write(json.dumps(line).encode() + b"\n")
        await self.writer.drain()
        while True:
            answer = json.loads(await asyncio.wait_for(self.reader.readline(), 10))
            if answer.get("id") == asked:
                if "error" in answer:
                    raise AssertionError(answer["error"])
                return answer["result"]


@contextlib.asynccontextmanager
async def _daemon(root: Path, monkeypatch: pytest.MonkeyPatch):
    daemon = Daemon(root)
    clock = _Clock()
    daemon.clock = clock
    ready = asyncio.Event()
    monkeypatch.setattr(daemon.api, "sync_agents", lambda: [])
    monkeypatch.setattr(daemon.watcher, "start", AsyncMock(return_value=None))
    monkeypatch.setattr(daemon, "_serve_web", lambda listener: listener.close())
    serving = asyncio.create_task(
        daemon.serve(web_port=0, announce=lambda _record: ready.set())
    )
    await asyncio.wait_for(ready.wait(), 30)
    try:
        yield daemon, clock
    finally:
        daemon.stop()
        await asyncio.wait_for(serving, 30)


async def _connect(daemon: Daemon) -> _Agent:
    reader, writer = await asyncio.open_connection("127.0.0.1", daemon.port)
    writer.write(
        json.dumps(
            {"method": "authenticate", "params": {"token": daemon.token}}
        ).encode()
        + b"\n"
    )
    await writer.drain()
    return _Agent(reader, writer)


async def _present(daemon: Daemon) -> dict[str, tuple[str, bool]]:
    tree = await daemon.api.tree({"flow": "churn"})
    return {
        row["actor"]: (row["label"], row["leased"]) for row in tree["agent_sessions"]
    }


async def test_confirmed_rename_ends_only_the_affected_agent_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_workspace(tmp_path / "project", flows=("churn", "sales"))
    async with _daemon(root, monkeypatch) as (daemon, _clock):
        agent = await _connect(daemon)
        try:
            for flow in ("churn", "sales"):
                await agent.call(
                    "agent.begin", {"flow": flow, "actor": "pair", "lease": True}
                )
            await daemon.api.flow_rename(
                {"flow": "churn", "name": "report", "close_open": True}
            )
            moved = await agent.call("tree", {"flow": "report"})
            other = await agent.call("tree", {"flow": "sales"})
            assert moved["agent_sessions"] == []
            assert other["agent_sessions"][0]["leased"]
            assert daemon._leases() == {(str(root / "sales.flow"), "pair", "pair")}
        finally:
            agent.writer.close()


async def test_a_quiet_agent_leaves_and_its_next_call_brings_it_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_workspace(tmp_path / "project")
    async with _daemon(root, monkeypatch) as (daemon, clock):
        codex = await _connect(daemon)
        claude = await _connect(daemon)
        try:
            await codex.call("flow.open", {"flow": "churn"})
            for agent, actor, label in (
                (codex, "codex-1", "codex"),
                (claude, "claude-1", "claude-code"),
            ):
                await agent.call(
                    "agent.begin",
                    {"flow": "churn", "actor": actor, "label": label, "lease": True},
                )
            both = await _present(daemon)

            clock.now += QUIET_AFTER_S - 60
            await claude.call("context", {"flow": "churn", "actor": "claude-1"})
            clock.now += 60
            await daemon.end_quiet()
            after_quiet = await _present(daemon)

            await codex.call("context", {"flow": "churn", "actor": "codex-1"})
            back = await _present(daemon)
        finally:
            for agent in (codex, claude):
                agent.writer.close()

    assert both == {"codex-1": ("codex", True), "claude-1": ("claude-code", True)}
    assert after_quiet == {"claude-1": ("claude-code", True)}
    assert back == {"codex-1": ("codex", True), "claude-1": ("claude-code", True)}


async def test_a_quiet_agent_gives_its_name_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_workspace(tmp_path / "project")
    async with _daemon(root, monkeypatch) as (daemon, clock):
        stale = await _connect(daemon)
        fresh = await _connect(daemon)
        try:
            await stale.call("flow.open", {"flow": "churn"})
            await stale.call(
                "agent.begin",
                {"flow": "churn", "actor": "codex-1", "label": "codex", "lease": True},
            )
            clock.now += QUIET_AFTER_S
            await daemon.end_quiet()
            begun = await fresh.call(
                "agent.begin",
                {"flow": "churn", "actor": "codex-2", "label": "codex", "lease": True},
            )
            await stale.call("context", {"flow": "churn", "actor": "codex-1"})
            present = await _present(daemon)
        finally:
            for agent in (stale, fresh):
                agent.writer.close()

    assert begun["label"] == "codex"
    assert present == {"codex-2": ("codex", True), "codex-1": ("codex 2", True)}


async def test_a_ping_is_not_presence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_workspace(tmp_path / "project")
    async with _daemon(root, monkeypatch) as (daemon, clock):
        codex = await _connect(daemon)
        try:
            await codex.call("flow.open", {"flow": "churn"})
            await codex.call(
                "agent.begin",
                {"flow": "churn", "actor": "codex-1", "label": "codex", "lease": True},
            )
            clock.now += QUIET_AFTER_S - 1
            await codex.call("ping", {"actor": "codex-1"})
            clock.now += 1
            await daemon.end_quiet()
            present = await _present(daemon)
        finally:
            codex.writer.close()

    assert present == {}


def _hello(
    directory: Path, actor: str = "claude-code-7", **given: Any
) -> dict[str, Any]:
    return {
        "actor": actor,
        "label": "claude-code",
        "harness": "claude-code",
        "client": "claude-code",
        "pid": 11,
        "ppid": 7,
        "cwd": str(directory),
        "started_at": 1_700_000_000_000,
    } | given


def _announcements(daemon: Daemon, monkeypatch: pytest.MonkeyPatch) -> list[int]:
    made: list[int] = []
    announce = daemon.api.announce_presence

    def counted() -> None:
        made.append(1)
        announce()

    monkeypatch.setattr(daemon.api, "announce_presence", counted)
    return made


async def _listed(daemon: Daemon, directory: Path) -> list[dict[str, Any]]:
    return (await daemon.api.agents_present({"directory": str(directory)}))["agents"]


async def test_a_connected_agent_is_present_where_it_works_until_it_hangs_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_workspace(tmp_path / "project")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    async with _daemon(root, monkeypatch) as (daemon, _clock):
        made = _announcements(daemon, monkeypatch)
        agent = await _connect(daemon)
        answered = await agent.call("agent.hello", _hello(root / "src"))
        here = await _listed(daemon, root)
        there = await _listed(daemon, elsewhere)
        on_flow = (await daemon.api.tree({"flow": "churn"}))["present_agents"]
        sessions = await _present(daemon)
        greeted = len(made)

        agent.writer.close()
        await agent.writer.wait_closed()
        for _ in range(100):
            if not await _listed(daemon, root):
                break
            await asyncio.sleep(0.01)
        gone = await _listed(daemon, root)

    row = {
        "actor": "claude-code-7",
        "label": "claude-code",
        "harness": "claude-code",
        "harness_name": "Claude Code",
        "started_at": 1_700_000_000_000,
        "cwd": "src",
    }
    assert answered == {"ok": True}
    assert here == [row]
    assert there == []
    assert on_flow == [row]
    assert sessions == {}
    assert greeted == 1
    assert gone == []
    assert len(made) == 2


async def test_an_agent_whose_directory_is_not_its_project_is_not_present(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_workspace(tmp_path / "project")
    async with _daemon(root, monkeypatch) as (daemon, _clock):
        agent = await _connect(daemon)
        try:
            await agent.call(
                "agent.hello",
                _hello(root, harness="claude-desktop", label="claude-desktop"),
            )
            listed = await _listed(daemon, root)
        finally:
            agent.writer.close()

    assert listed == []


async def test_a_quiet_presence_is_dropped_and_a_refresh_brings_it_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_workspace(tmp_path / "project")
    async with _daemon(root, monkeypatch) as (daemon, clock):
        made = _announcements(daemon, monkeypatch)
        agent = await _connect(daemon)
        try:
            await agent.call("agent.hello", _hello(root))
            clock.now += QUIET_AFTER_S - 1
            daemon.sweep_presence()
            still = await _listed(daemon, root)
            clock.now += 1
            daemon.sweep_presence()
            daemon.sweep_presence()
            quiet = await _listed(daemon, root)
            went_quiet = len(made)
            await agent.call("agent.hello", _hello(root))
            back = await _listed(daemon, root)
        finally:
            agent.writer.close()

    assert [row["actor"] for row in still] == ["claude-code-7"]
    assert quiet == []
    assert went_quiet == 2
    assert [row["actor"] for row in back] == ["claude-code-7"]
    assert len(made) == 3


async def test_a_hello_neither_revives_a_quiet_session_nor_writes_a_journal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_workspace(tmp_path / "project")
    async with _daemon(root, monkeypatch) as (daemon, clock):
        agent = await _connect(daemon)
        try:
            await agent.call("flow.open", {"flow": "churn"})
            await agent.call(
                "agent.begin",
                {"flow": "churn", "actor": "codex-1", "label": "codex", "lease": True},
            )
            clock.now += QUIET_AFTER_S
            await daemon.end_quiet()
            live = daemon.hub.session("churn")
            before = live.store.next_step
            await agent.call(
                "agent.hello", _hello(root, actor="codex-1", harness="codex")
            )
            after = live.store.next_step
            present = await _present(daemon)
        finally:
            agent.writer.close()

    assert after == before
    assert present == {}


async def test_a_hello_is_refused_over_http_and_leaves_no_presence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import httpx2 as httpx
    from lumlflow.flow.daemon import web

    root = make_workspace(tmp_path / "project")
    async with _daemon(root, monkeypatch) as (daemon, _clock):
        app = web.build_app(
            daemon.hub,
            daemon.api,
            daemon.streams,
            token=daemon.token,
            session_token="session",
            static=tmp_path,
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://flow"
        ) as http:
            answer = await http.post(
                web.RPC_PATH,
                headers={web.TOKEN_HEADER: daemon.token},
                json={"method": "agent.hello", "params": _hello(root)},
            )
        listed = await _listed(daemon, root)

    assert answer.status_code == 400
    assert "only over the socket" in answer.json()["error"]["message"]
    assert listed == []


async def test_a_malformed_hello_is_refused_and_kept_nowhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_workspace(tmp_path / "project")
    async with _daemon(root, monkeypatch) as (daemon, _clock):
        agent = await _connect(daemon)
        try:
            for wrong in (
                {"pid": "11"},
                {"cwd": "relative/dir"},
                {"actor": "x" * 201},
                {"started_at": True},
            ):
                with pytest.raises(AssertionError):
                    await agent.call("agent.hello", _hello(root, **wrong))
            listed = await _listed(daemon, root)
        finally:
            agent.writer.close()

    assert listed == []


async def test_a_session_row_carries_its_harness_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_workspace(tmp_path / "project")
    async with _daemon(root, monkeypatch) as (daemon, _clock):
        agent = await _connect(daemon)
        try:
            await agent.call("flow.open", {"flow": "churn"})
            await agent.call(
                "agent.begin",
                {"flow": "churn", "actor": "codex-1", "label": "codex", "lease": True},
            )
            sessions = (await daemon.api.tree({"flow": "churn"}))["agent_sessions"]
        finally:
            agent.writer.close()

    assert [(row["label"], row["harness_name"]) for row in sessions] == [
        ("codex", "Codex CLI")
    ]
