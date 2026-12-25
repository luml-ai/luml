import asyncio
import os
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from hmac import compare_digest
from itertools import count
from uuid import UUID

import anyio
import httpx2
import jwt
from fastapi import Depends, FastAPI, HTTPException, Request, Response, WebSocket
from fastapi.websockets import WebSocketDisconnect

REPLACED = 4001


@dataclass(eq=False)
class Connection:
    pairing: str
    scope: anyio.CancelScope
    order: int
    pending: asyncio.Event = field(default_factory=asyncio.Event)
    replaced: bool = False


def _bearer(authorization: str) -> str:
    scheme, _, credentials = authorization.partition(" ")
    return credentials if scheme.lower() == "bearer" else ""


async def _send_wakes(socket: WebSocket, pending: asyncio.Event) -> None:
    while True:
        await pending.wait()
        pending.clear()
        try:
            await socket.send_text("wake")
        except WebSocketDisconnect:
            return


async def _identity_active(issuer: str, agent_id: UUID, pairing: str, key: str) -> bool | None:
    """True if active, False if the platform says it is not, None if the platform gave no answer."""
    try:
        url = httpx2.URL(issuer)
        local = url.host in {"localhost", "127.0.0.1", "::1"}
        if (
            not url.host
            or url.userinfo
            or url.query
            or url.fragment
            or not (url.scheme == "https" or (local and url.scheme == "http"))
        ):
            return False
        async with httpx2.AsyncClient(timeout=2, trust_env=not local) as client:
            response = await client.post(
                f"{issuer.rstrip('/')}/pct/v1/gateway/identities/{agent_id}",
                params={"pairing": pairing},
                headers={"X-Agent-Gateway-Secret": key},
            )
    except httpx2.InvalidURL:
        return False
    except httpx2.HTTPError:
        return None
    if response.status_code == 204:
        return True
    return False if response.status_code == 404 else None


@contextmanager
def _registered[T](registry: dict[UUID, set[T]], key: UUID, item: T) -> Generator[None, None, None]:
    members = registry.setdefault(key, set())
    members.add(item)
    try:
        yield
    finally:
        members.remove(item)
        if not members:
            del registry[key]


def create_app() -> FastAPI:
    key = os.environ.get("AGENT_GATEWAY_SECRET", "")
    if len(key) < 32 or not key.isascii() or not key.isprintable() or " " in key:
        raise ValueError("AGENT_GATEWAY_SECRET requires at least 32 visible ASCII characters")
    secret = key.encode()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    order = count()
    connections: dict[UUID, Connection] = {}
    agents: dict[UUID, set[Connection]] = {}
    organizations: dict[UUID, set[anyio.CancelScope]] = {}

    def activate(agent_id: UUID, connection: Connection) -> None:
        # A slower handshake must never displace a newer connection.
        for previous in agents[agent_id]:
            if previous.order < connection.order:
                previous.replaced = True
        old = connections.get(agent_id)
        connections[agent_id] = connection
        if old is not None:
            old.scope.cancel()

    async def require_platform(request: Request) -> None:
        token = _bearer(request.headers.get("authorization", ""))
        if not compare_digest(token.encode(), secret):
            raise HTTPException(401, headers={"WWW-Authenticate": "Bearer"})

    @app.websocket("/connect")
    async def connect(socket: WebSocket) -> None:
        token = _bearer(socket.headers.get("authorization", ""))
        try:
            claims = jwt.decode(
                token,
                secret,
                algorithms=["HS256"],
                audience="luml-agent-gateway",
                options={
                    "require": ["sub", "org", "pairing", "iss", "exp", "aud"],
                    "strict_aud": True,
                },
            )
            agent_id = UUID(claims["sub"])
            organization_id = UUID(str(claims["org"]))
            issuer = claims["iss"]
            pairing = claims["pairing"]
            if not isinstance(issuer, str) or not isinstance(pairing, str) or not pairing:
                raise ValueError("Invalid gateway identity")
        except (jwt.InvalidTokenError, ValueError, TypeError, OverflowError):
            await socket.close(code=1008)
            return

        identity: bool | None = False
        async with anyio.create_task_group() as tasks:
            connection = Connection(pairing, tasks.cancel_scope, next(order))
            # Disconnect requests must also reach handshakes still being checked.
            with (
                _registered(organizations, organization_id, tasks.cancel_scope),
                _registered(agents, agent_id, connection),
            ):
                identity = await _identity_active(issuer, agent_id, pairing, key)
                if identity:
                    await socket.accept()
                    if not connection.replaced:
                        activate(agent_id, connection)
                        try:
                            tasks.start_soon(_send_wakes, socket, connection.pending)
                            while (await socket.receive())["type"] != "websocket.disconnect":
                                pass
                            tasks.cancel_scope.cancel()
                            return
                        finally:
                            if connections.get(agent_id) is connection:
                                del connections[agent_id]
        if connection.replaced and identity:
            await socket.close(code=REPLACED)
            return
        # 1013 "try again later": the platform gave no answer, so the identity may still be active.
        await socket.close(code=1013 if identity is None else 1008)

    @app.post(
        "/organizations/{organization_id}/disconnect",
        status_code=204,
        dependencies=[Depends(require_platform)],
    )
    async def disconnect(organization_id: UUID) -> Response:
        for scope in organizations.get(organization_id, ()):
            scope.cancel()
        return Response(status_code=204)

    @app.post(
        "/agents/{agent_id}/disconnect", status_code=204, dependencies=[Depends(require_platform)]
    )
    async def disconnect_agent(agent_id: UUID, pairing: str | None = None) -> Response:
        for connection in agents.get(agent_id, ()):
            if pairing is None or connection.pairing == pairing:
                connection.scope.cancel()
        return Response(status_code=204)

    @app.post("/agents/{agent_id}/wake", status_code=204, dependencies=[Depends(require_platform)])
    async def wake(agent_id: UUID, pairing: str) -> Response:
        connection = connections.get(agent_id)
        if connection and connection.pairing == pairing:
            connection.pending.set()
        return Response(status_code=204)

    @app.post("/presence", dependencies=[Depends(require_platform)])
    async def presence(agent_ids: list[UUID] | dict[UUID, str]) -> list[UUID]:
        return [
            agent_id
            for agent_id in dict.fromkeys(agent_ids)
            if (connection := connections.get(agent_id))
            and (isinstance(agent_ids, list) or connection.pairing == agent_ids[agent_id])
        ]

    return app
