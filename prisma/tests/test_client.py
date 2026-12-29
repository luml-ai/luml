import asyncio
import json
import stat
import sys
from collections.abc import Awaitable, Callable, Coroutine
from functools import partial
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

import httpx2
import pytest

from luml_prisma import (
    client as client_module,
    messages as messages_module,
)
from luml_prisma.client import Identity, WorkAccess, fetch_work_access, main, run
from luml_prisma.harness import MockHarness
from luml_prisma.version import __version__


async def test_each_agent_retains_its_own_identity_and_memory(tmp_path: Path) -> None:
    async def start_agent(name: str) -> None:
        path = tmp_path / name / "identity.json"
        identity = Identity("https://platform.example", f"pair_{name}")
        harness = MockHarness(name, {}, path.parent / "memory")
        calls: list[str] = []

        def respond(request: httpx2.Request) -> httpx2.Response:
            calls.append(request.url.path)
            assert request.headers["Authorization"] == f"Bearer pair_{name}"
            if request.url.path.endswith("/pair"):
                assert json.loads(request.content) == {
                    "harness": name,
                    "llm": None,
                    "client_version": __version__,
                    "capabilities": {},
                }
                return httpx2.Response(200)
            if request.url.path == "/setup":
                return httpx2.Response(200, json={"name": name})
            return httpx2.Response(401, json={"detail": "Not authenticated"})

        async with httpx2.AsyncClient(
            base_url=identity.platform_url,
            headers={"Authorization": f"Bearer {identity.key}"},
            transport=httpx2.MockTransport(respond),
        ) as client:
            with pytest.raises(ValueError, match="HTTP 401"):
                await run(client, harness, identity, path)
        assert [path for path in calls if path != "/gateway"] == [
            "/pair",
            "/setup",
            "/poll",
        ]
        assert harness.setup == {"name": name}
        assert Identity.load(path) == identity
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        (harness.memory / "marker").write_text(name)

    await start_agent("first")
    await start_agent("second")
    assert (tmp_path / "first/memory/marker").read_text() == "first"
    assert (tmp_path / "second/memory/marker").read_text() == "second"


async def test_redeclares_and_resumes_after_transient_failures(tmp_path: Path) -> None:
    paths: list[str] = []
    statuses = iter([503, 200, 200, 204, 0, 200, 200, 404, 302, 401])
    setups = iter(["initial", "changed offline"])

    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/gateway":
            return httpx2.Response(204)
        paths.append(request.url.path)
        code = next(statuses)
        if not code:
            raise httpx2.ConnectError("unavailable")
        if code == 401:
            return httpx2.Response(code, json={"detail": "Not authenticated"})
        if request.url.path == "/setup":
            return httpx2.Response(code, json={"name": next(setups)})
        return httpx2.Response(code)

    identity = Identity("https://platform.example", "pair_first")
    harness = MockHarness("mock", {}, tmp_path / "memory")
    async with httpx2.AsyncClient(
        base_url=identity.platform_url, transport=httpx2.MockTransport(respond)
    ) as client:
        with pytest.raises(ValueError, match="HTTP 401"):
            await run(client, harness, identity, tmp_path / "identity.json", 0.001)
    assert paths == [
        "/pair",
        "/pair",
        "/setup",
        "/poll",
        "/poll",
        "/pair",
        "/setup",
        "/poll",
        "/pair",
        "/pair",
    ]
    assert harness.setup == {"name": "changed offline"}


async def test_refused_first_pair_does_not_save_a_key(tmp_path: Path) -> None:
    identity = Identity("https://platform.example", "pair_invalid")
    path = tmp_path / "identity.json"
    async with httpx2.AsyncClient(
        base_url=identity.platform_url,
        transport=httpx2.MockTransport(
            lambda _: httpx2.Response(401, json={"detail": "Not authenticated"})
        ),
    ) as client:
        with pytest.raises(ValueError, match="HTTP 401"):
            await run(
                client, MockHarness("mock", {}, tmp_path / "memory"), identity, path
            )
    assert Identity.load(path) is None


def test_existing_identity_cannot_be_replaced_or_sent_elsewhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "identity.json"
    first = Identity("https://first.example", "pair_first")
    first.save(path)
    with pytest.raises(ValueError, match="another agent"):
        Identity("https://second.example", "pair_second").save(path)
    monkeypatch.delenv("LUML_PRISMA_PAIRING_KEY", raising=False)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "luml-prisma",
            "--data-dir",
            str(tmp_path),
            "--platform-url",
            "https://second.example",
        ],
    )
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 1
    assert Identity.load(path) == first


def test_reconnecting_with_saved_identity_needs_no_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "identity.json"
    identity = Identity("https://platform.example", "pair_first")
    identity.save(path)

    def read_only(*args: object, **kwargs: object) -> None:
        raise PermissionError("Read-only directory")

    monkeypatch.setattr("luml_prisma.client.NamedTemporaryFile", read_only)
    identity.save(path)
    assert Identity.load(path) == identity


@pytest.mark.parametrize(
    "url",
    [
        "http://remote.example",
        "https://user:pass@remote.example",
        "ftp://localhost",
        "https://remote.example?key=one",
    ],
)
def test_refuses_unsafe_platform_url(url: str) -> None:
    with pytest.raises(ValueError, match="platform URL"):
        Identity(url, "pair_test")


@pytest.mark.parametrize(
    ("platform_url", "destination"),
    [
        ("http://localhost:8000", ("localhost", 8000)),
        ("http://127.0.0.1:8000", ("127.0.0.1", 8000)),
        ("http://[::1]:8000", ("::1", 8000)),
        ("https://platform.example", ("proxy.example", 8080)),
    ],
)
def test_pairing_bypasses_the_proxy_for_loopback_http(
    platform_url: str,
    destination: tuple[str, int],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("no_proxy", "")
    monkeypatch.setenv("http_proxy", "http://proxy.example:8080")
    monkeypatch.setenv("https_proxy", "http://proxy.example:8080")
    monkeypatch.setenv("LUML_PRISMA_PAIRING_KEY", "pair_test")
    monkeypatch.setattr(
        sys,
        "argv",
        ["luml-prisma", "--data-dir", str(tmp_path), "--platform-url", platform_url],
    )
    with patch("anyio.connect_tcp", side_effect=KeyboardInterrupt) as connect:
        main()
    args = connect.call_args.kwargs
    assert (args["remote_host"], args["remote_port"]) == destination


async def test_work_client_sends_only_the_work_token_to_its_orbit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[httpx2.Request] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(
            302, headers={"Location": "https://bucket.example/upload"}
        )

    monkeypatch.setattr(
        httpx2,
        "AsyncClient",
        partial(httpx2.AsyncClient, transport=httpx2.MockTransport(respond)),
    )
    org, orbit = UUID(int=1), UUID(int=2)
    work = WorkAccess("https://platform.example", "work_test", org, orbit)
    assert "work_test" not in repr(work)
    async with work.orbit_client() as client:
        with pytest.raises(ValueError, match="assigned orbit"):
            await client.get("collections", follow_redirects=True)
        with pytest.raises(ValueError, match="assigned orbit"):
            await client.get("https://platform.example/pct/v1/setup")
    assert len(seen) == 1
    assert seen[0].url.path == f"/v1/organizations/{org}/orbits/{orbit}/collections"
    assert seen[0].headers["Authorization"] == "Bearer work_test"
    assert not any("work" in name.lower() for name in seen[0].headers)


async def test_harness_fetches_work_tokens_without_holding_the_key(
    tmp_path: Path,
) -> None:
    work_id, org, orbit = UUID(int=3), UUID(int=1), UUID(int=2)
    fetched: list[httpx2.Request] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/pair":
            return httpx2.Response(200, json={"id": str(UUID(int=4))})
        if request.url.path.startswith("/agents/v1/work/"):
            fetched.append(request)
            return httpx2.Response(
                200,
                json={
                    "token": f"work_{len(fetched)}",
                    "organization_id": str(org),
                    "orbit_id": str(orbit),
                },
            )
        if request.url.path == "/setup":
            return httpx2.Response(200, json={"name": "agent"})
        return httpx2.Response(401, json={"detail": "Not authenticated"})

    identity = Identity("https://platform.example", "pair_secret")
    harness = MockHarness("mock", {}, tmp_path / "memory")
    async with httpx2.AsyncClient(
        base_url=identity.platform_url,
        headers={"Authorization": f"Bearer {identity.key}"},
        transport=httpx2.MockTransport(respond),
    ) as client:
        with pytest.raises(ValueError, match="HTTP 401"):
            await run(client, harness, identity, tmp_path / "identity.json", 0.001)
        assert harness.open_work is not None
        first = await harness.open_work(work_id)
        second = await harness.open_work(work_id)
    assert (first.token, second.token) == ("work_1", "work_2")
    assert (first.organization_id, first.orbit_id) == (org, orbit)
    assert [request.url.path for request in fetched] == [
        f"/agents/v1/work/{work_id}/token"
    ] * 2
    assert fetched[0].headers["Authorization"] == "Bearer pair_secret"
    assert identity.key not in repr(vars(first))


async def test_work_token_uses_the_agents_prefix_and_poll_the_pct_prefix(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    work_id = UUID(int=3)
    requested: list[str] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        requested.append(str(request.url))
        if request.url.path.endswith("/token"):
            return httpx2.Response(
                200,
                json={
                    "token": "work_1",
                    "organization_id": str(UUID(int=1)),
                    "orbit_id": str(UUID(int=2)),
                },
            )
        return httpx2.Response(204)

    async def poll_then_fetch_work(
        client: httpx2.AsyncClient, *args: object, **kwargs: object
    ) -> None:
        await client.post("poll")
        await fetch_work_access(client, identity.platform_url, work_id)

    monkeypatch.setattr(
        httpx2,
        "AsyncClient",
        partial(httpx2.AsyncClient, transport=httpx2.MockTransport(respond)),
    )
    monkeypatch.setattr(client_module, "run", poll_then_fetch_work)
    identity = Identity("https://platform.example/", "pair_secret")
    harness = MockHarness("mock", {}, tmp_path / "memory")
    await client_module.start(identity, tmp_path / "identity.json", harness, 1)
    assert requested == [
        "https://platform.example/pct/v1/poll",
        f"https://platform.example/agents/v1/work/{work_id}/token",
    ]


def _plainly_reachable(root: object) -> list[object]:
    """What harness code reaches through attributes, partial arguments and bound
    methods, without closures, frames or gc."""
    found: list[object] = []
    pending = [root]
    while pending:
        item = pending.pop()
        if any(item is seen for seen in found):
            continue
        found.append(item)
        if isinstance(item, dict):
            pending.extend(item.values())
        elif isinstance(item, list | tuple | set | frozenset):
            pending.extend(item)
        if item is root or callable(item):
            pending.extend(vars(item).values() if hasattr(item, "__dict__") else ())
            for name in ("args", "keywords", "__self__", "func"):
                pending.extend([getattr(item, name)] if hasattr(item, name) else [])
    return found


async def test_harness_cannot_plainly_reach_the_key(tmp_path: Path) -> None:
    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/pair":
            return httpx2.Response(200, json={"id": str(UUID(int=4))})
        if request.url.path == "/setup":
            return httpx2.Response(200, json={"name": "agent"})
        return httpx2.Response(401, json={"detail": "Not authenticated"})

    identity = Identity("https://platform.example", "pair_secret")
    harness = MockHarness("mock", {}, tmp_path / "memory")
    async with httpx2.AsyncClient(
        base_url=identity.platform_url,
        headers={"Authorization": f"Bearer {identity.key}"},
        transport=httpx2.MockTransport(respond),
    ) as client:
        with pytest.raises(ValueError, match="HTTP 401"):
            await run(client, harness, identity, tmp_path / "identity.json", 0.001)
    assert harness.open_work is not None
    reachable = _plainly_reachable(harness)
    assert any(item is harness.open_work for item in reachable)
    assert not any(item is client for item in reachable)
    assert not any(
        isinstance(item, Identity | httpx2.AsyncClient) for item in reachable
    )
    assert not any(identity.key in repr(item) for item in reachable)


REFUSED = {"detail": "Not authenticated"}


def repair_platform(
    paired_agent: UUID | None, new_agent: UUID, calls: list[str]
) -> httpx2.MockTransport:
    def respond(request: httpx2.Request) -> httpx2.Response:
        calls.append(request.url.path)
        if request.url.path == "/setup" and len(calls) == 1:
            if paired_agent is None:
                return httpx2.Response(409, json={"detail": "Pair the agent first"})
            return httpx2.Response(200, json={"id": str(paired_agent)})
        if request.url.path == "/pair":
            return httpx2.Response(200, json={"id": str(new_agent)})
        if request.url.path == "/setup":
            return httpx2.Response(200, json={"id": str(new_agent)})
        return httpx2.Response(401, json=REFUSED)

    return httpx2.MockTransport(respond)


def test_new_key_for_the_saved_agent_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved = Identity("https://platform.example", "pair_old", UUID(int=1))
    saved.save(tmp_path / "identity.json")
    monkeypatch.setenv("LUML_PRISMA_PAIRING_KEY", "pair_new")
    monkeypatch.setattr(sys, "argv", ["luml-prisma", "--data-dir", str(tmp_path)])
    with patch("anyio.connect_tcp", side_effect=KeyboardInterrupt) as connect:
        main()
    connect.assert_called_once()


async def test_new_key_after_repair_replaces_the_saved_key(tmp_path: Path) -> None:
    agent = UUID(int=1)
    path = tmp_path / "identity.json"
    Identity("https://platform.example", "pair_old", agent).save(path)
    calls: list[str] = []
    identity = Identity("https://platform.example", "pair_new")
    async with httpx2.AsyncClient(
        base_url=identity.platform_url, transport=repair_platform(None, agent, calls)
    ) as client:
        with pytest.raises(ValueError, match="HTTP 401"):
            await run(
                client, MockHarness("mock", {}, tmp_path / "memory"), identity, path
            )
    assert Identity.load(path) == Identity(identity.platform_url, "pair_new", agent)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


@pytest.mark.parametrize("already_paired", [True, False])
async def test_key_of_another_agent_is_refused_in_a_used_directory(
    tmp_path: Path, already_paired: bool
) -> None:
    saved = Identity("https://platform.example", "pair_old", UUID(int=1))
    path = tmp_path / "identity.json"
    saved.save(path)
    other = UUID(int=2)
    calls: list[str] = []
    identity = Identity("https://platform.example", "pair_other")
    async with httpx2.AsyncClient(
        base_url=identity.platform_url,
        transport=repair_platform(other if already_paired else None, other, calls),
    ) as client:
        with pytest.raises(ValueError, match="holds another agent"):
            await run(
                client, MockHarness("mock", {}, tmp_path / "memory"), identity, path
            )
    assert ("/pair" in calls) != already_paired
    assert Identity.load(path) == saved


def test_new_key_is_refused_when_the_saved_agent_is_unknown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "identity.json"
    path.write_text('{"platform_url": "https://platform.example", "key": "pair_old"}')
    monkeypatch.setenv("LUML_PRISMA_PAIRING_KEY", "pair_new")
    monkeypatch.setattr(sys, "argv", ["luml-prisma", "--data-dir", str(tmp_path)])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 1
    assert Identity.load(path) == Identity("https://platform.example", "pair_old")


class FakeGateway:
    def __init__(self) -> None:
        self.connect = asyncio.Event()
        self.drop = asyncio.Event()

    async def listen(
        self,
        client: httpx2.AsyncClient,
        wake: asyncio.Event,
        reconnect: asyncio.Event,
        connected: asyncio.Event,
        replaced: Callable[[], None],
    ) -> None:
        await self.connect.wait()
        connected.set()
        wake.set()
        await self.drop.wait()
        connected.clear()
        wake.set()
        await asyncio.Event().wait()


class PollHandlerEntry:
    """Poll handler plug-in whose answer for each poll comes from a table."""

    def __init__(self, answers: dict[int, object], polls: list[int]) -> None:
        self.answers = answers
        self.polls = polls

    def load(self) -> Callable[[], Callable[..., Awaitable[object]]]:
        async def answer(*args: object) -> object:
            return self.answers.get(len(self.polls))

        return lambda: answer


async def test_polls_rarely_while_connected_and_fast_without_the_socket(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gateway = FakeGateway()
    waits: list[float] = []
    polls: list[int] = []
    entries = [
        PollHandlerEntry({3: 12, 4: 0.2}, polls),
        PollHandlerEntry({3: float("nan"), 4: -5}, polls),
    ]

    async def wait_for(
        waiting: Coroutine[object, object, object], timeout: float
    ) -> None:
        waiting.close()
        waits.append(timeout)
        raise TimeoutError

    async def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/setup":
            return httpx2.Response(200, json={})
        if request.url.path != "/poll":
            return httpx2.Response(200)
        polls.append(len(polls) + 1)
        if len(polls) == 2:
            gateway.connect.set()
        if len(polls) == 6:
            gateway.drop.set()
        for _ in range(5):
            await asyncio.sleep(0)
        status = {5: 503, 7: 401}.get(len(polls), 204)
        return httpx2.Response(status, json={"detail": "Not authenticated"})

    monkeypatch.setattr(client_module, "listen", gateway.listen)
    monkeypatch.setattr(client_module.asyncio, "wait_for", wait_for)
    monkeypatch.setattr(
        messages_module,
        "entry_points",
        lambda group: entries if group == "luml_prisma.poll_handlers" else [],
    )
    identity = Identity("https://platform.example", "pair_first")
    async with httpx2.AsyncClient(
        base_url=identity.platform_url, transport=httpx2.MockTransport(respond)
    ) as client:
        with pytest.raises(ValueError, match="HTTP 401"):
            await run(
                client,
                MockHarness("mock", {}, tmp_path / "memory"),
                identity,
                tmp_path / "identity.json",
                30,
            )
    # Unconnected, connected, two handler requests, a failed poll, the drop.
    assert waits == [30, 600, 12, 1, 30, 30]


@pytest.mark.parametrize("option", ["--poll-interval", "--connected-poll-interval"])
@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf"])
def test_poll_intervals_must_be_positive_and_finite(
    option: str, value: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUML_PRISMA_PAIRING_KEY", "pair_test")
    monkeypatch.setattr(
        sys,
        "argv",
        ["luml-prisma", "--data-dir", str(tmp_path), f"{option}={value}"],
    )
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 1


async def test_replaced_startup_pauses_without_promoting_or_rolling_back(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    paused = asyncio.Event()
    started = asyncio.Event()
    calls: list[str] = []

    async def listen(
        client: httpx2.AsyncClient,
        wake: asyncio.Event,
        reconnect: asyncio.Event,
        connected: asyncio.Event,
        replaced: Callable[[], None],
    ) -> None:
        replaced()
        wake.set()
        started.set()

    async def respond(request: httpx2.Request) -> httpx2.Response:
        calls.append(request.url.path)
        if request.url.path == "/setup":
            await started.wait()
            return httpx2.Response(200, json={})
        return httpx2.Response(204)

    monkeypatch.setenv("LUML_PRISMA_STARTING", "1.0")
    monkeypatch.setattr(client_module, "listen", listen)
    monkeypatch.setattr(client_module.logger, "warning", lambda *_: paused.set())
    identity = Identity("https://platform.example", "pair_first")
    async with httpx2.AsyncClient(
        base_url=identity.platform_url, transport=httpx2.MockTransport(respond)
    ) as client:
        with patch.object(client_module, "remember_release") as remember:
            task = asyncio.create_task(
                run(
                    client,
                    MockHarness("mock", {}, tmp_path / "memory"),
                    identity,
                    tmp_path / "identity.json",
                )
            )
            try:
                await asyncio.wait_for(paused.wait(), 3)
                assert not task.done()
                assert "LUML_PRISMA_STARTING" not in client_module.os.environ
                assert calls == ["/pair", "/setup"]
                remember.assert_not_called()
            finally:
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
