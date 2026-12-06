import asyncio
from pathlib import Path

import httpx2
import pytest
from websockets.asyncio.server import ServerConnection, serve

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
                    return httpx2.Response(401)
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
            return httpx2.Response(403)
        if request.url.path == "/setup":
            return httpx2.Response(200, json={})
        return httpx2.Response(204)

    identity = Identity("https://platform.example", "pair_test")
    async with httpx2.AsyncClient(
        base_url=identity.platform_url, transport=httpx2.MockTransport(respond)
    ) as client:
        with pytest.raises(ValueError, match="HTTP 403"):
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
