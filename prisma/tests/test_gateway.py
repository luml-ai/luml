import asyncio
from pathlib import Path

import httpx2
import pytest
from websockets.asyncio.server import ServerConnection, serve

from luml_prisma import gateway
from luml_prisma.client import Identity, run
from luml_prisma.gateway import gateway_grant
from luml_prisma.harness import MockHarness


async def test_gateway_refreshes_setup_and_wakes_immediately(tmp_path: Path) -> None:
    initial_poll = asyncio.Event()
    refreshed_poll = asyncio.Event()
    audits: list[tuple[str, str]] = []
    calls: list[str] = []
    setups = iter(["initial", "current"])
    harness = MockHarness("mock", {}, tmp_path / "memory")

    async def gateway(socket: ServerConnection) -> None:
        assert socket.request is not None
        audits.append((socket.request.path, socket.request.headers["Authorization"]))
        await refreshed_poll.wait()
        await socket.send("wake")
        await socket.wait_closed()

    async with serve(gateway, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]

        async def respond(request: httpx2.Request) -> httpx2.Response:
            assert request.headers["Authorization"] == "Bearer pair_forever"
            path = request.url.path
            calls.append(path)
            if path == "/gateway":
                await initial_poll.wait()
                return httpx2.Response(
                    200, json={"url": f"ws://127.0.0.1:{port}/agent", "token": "ticket"}
                )
            if path == "/setup":
                return httpx2.Response(200, json={"name": next(setups)})
            if path == "/poll":
                if refreshed_poll.is_set():
                    return httpx2.Response(401, json={"detail": "Not authenticated"})
                if harness.setup == {"name": "current"}:
                    refreshed_poll.set()
                initial_poll.set()
            return httpx2.Response(204)

        identity = Identity("https://platform.example", "pair_forever")
        async with httpx2.AsyncClient(
            base_url=identity.platform_url,
            headers={"Authorization": f"Bearer {identity.key}"},
            transport=httpx2.MockTransport(respond),
        ) as client:
            with pytest.raises(ValueError, match="HTTP 401"):
                await asyncio.wait_for(
                    run(client, harness, identity, tmp_path / "identity.json", 3600), 3
                )
    assert [path for path in calls if path != "/gateway"] == [
        "/pair",
        "/setup",
        "/poll",
        "/setup",
        "/poll",
        "/poll",
    ]
    assert audits == [("/agent", "Bearer ticket")]


async def test_fallback_poll_continues_during_stalled_discovery(tmp_path: Path) -> None:
    discovering = asyncio.Event()
    never = asyncio.Event()

    async def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/gateway":
            discovering.set()
            await never.wait()
        if request.url.path == "/poll" and discovering.is_set():
            return httpx2.Response(401, json={"detail": "Not authenticated"})
        if request.url.path == "/setup":
            return httpx2.Response(200, json={})
        return httpx2.Response(204)

    identity = Identity("https://platform.example", "pair_test")
    async with httpx2.AsyncClient(
        base_url=identity.platform_url, transport=httpx2.MockTransport(respond)
    ) as client:
        with pytest.raises(ValueError, match="HTTP 401"):
            await asyncio.wait_for(
                run(
                    client,
                    MockHarness("mock", {}, tmp_path / "memory"),
                    identity,
                    tmp_path / "identity.json",
                    0.001,
                ),
                2,
            )


@pytest.mark.parametrize(
    "grant",
    [
        {},
        [],
        {"url": "ws://remote.example", "token": "ticket"},
        {"url": "wss://user:password@remote.example", "token": "ticket"},
        {"url": "wss://remote.example", "token": ""},
        {"url": "wss://remote.example", "token": "bad\r\nheader"},
        {"url": "wss://remote.example", "token": "pair_forever"},
    ],
)
def test_invalid_or_insecure_gateway_grants_are_rejected(grant: object) -> None:
    with pytest.raises(ValueError, match="gateway"):
        gateway_grant(grant, "Bearer pair_forever")


async def test_gateway_reconnects_with_jittered_backoff_independent_of_polling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    jitter_ranges: list[tuple[float, float]] = []
    delays: list[float] = []

    def uniform(low: float, high: float) -> float:
        jitter_ranges.append((low, high))
        return high / 2

    async def sleep(seconds: float) -> None:
        delays.append(seconds)
        if len(delays) == 9:
            raise asyncio.CancelledError

    monkeypatch.setattr(gateway.random, "uniform", uniform)
    monkeypatch.setattr(gateway.asyncio, "sleep", sleep)
    async with httpx2.AsyncClient(
        base_url="https://platform.example",
        transport=httpx2.MockTransport(lambda _: httpx2.Response(503)),
    ) as client:
        with pytest.raises(asyncio.CancelledError):
            await gateway.listen(
                client,
                asyncio.Event(),
                asyncio.Event(),
                asyncio.Event(),
                asyncio.Event().set,
            )
    ceilings = [1, 2, 4, 8, 16, 32, 60, 60, 60]
    assert jitter_ranges == [(0, ceiling) for ceiling in ceilings]
    assert delays == [ceiling / 2 for ceiling in ceilings]


async def test_connected_state_follows_the_socket_and_a_drop_wakes_at_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    close = asyncio.Event()
    wake = asyncio.Event()
    connected = asyncio.Event()
    monkeypatch.setattr(gateway.random, "uniform", lambda low, high: high)

    async def handler(socket: ServerConnection) -> None:
        await close.wait()

    async with serve(handler, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        grant = {"url": f"ws://127.0.0.1:{port}/agent", "token": "ticket"}
        async with httpx2.AsyncClient(
            base_url="https://platform.example",
            transport=httpx2.MockTransport(lambda _: httpx2.Response(200, json=grant)),
        ) as client:
            listener = asyncio.create_task(
                gateway.listen(
                    client, wake, asyncio.Event(), connected, asyncio.Event().set
                )
            )
            await asyncio.wait_for(connected.wait(), 2)
            wake.clear()
            close.set()
            await asyncio.wait_for(wake.wait(), 2)
            assert not connected.is_set()
            listener.cancel()
            with pytest.raises(asyncio.CancelledError):
                await listener


async def test_replacement_ends_listener_without_reconnecting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import AsyncMock, MagicMock

    from websockets.exceptions import ConnectionClosedError
    from websockets.frames import Close

    socket = MagicMock()
    socket.__aiter__.side_effect = ConnectionClosedError(Close(4001, ""), None)
    connect = MagicMock()
    connect.return_value.__aenter__.return_value = socket
    monkeypatch.setattr(gateway, "connect", connect)
    sleep = AsyncMock(side_effect=AssertionError("replaced client tried to reconnect"))
    monkeypatch.setattr(gateway.asyncio, "sleep", sleep)
    grant = {"url": "wss://gateway.example/connect", "token": "ticket"}
    async with httpx2.AsyncClient(
        base_url="https://platform.example",
        transport=httpx2.MockTransport(lambda _: httpx2.Response(200, json=grant)),
    ) as client:
        replaced = asyncio.Event()
        wake = asyncio.Event()
        connected = asyncio.Event()
        await gateway.listen(client, wake, asyncio.Event(), connected, replaced.set)
        assert replaced.is_set()
        assert wake.is_set()
        assert not connected.is_set()
        connect.assert_called_once()
