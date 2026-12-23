import asyncio
import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import NamedTuple
from uuid import uuid4


class Patch(NamedTuple):
    text: str


class Script(NamedTuple):
    """JavaScript for the code-mode exec tool, run by codex-code-mode-host."""

    text: str


type Command = dict[str, str | int]
type Reply = str | Command | Patch | Script | asyncio.Future[Command]


@dataclass
class Rotation:
    expired: str
    replacement: dict[str, str]
    clients: int
    grants: list[str] = field(default_factory=list)
    rejected: int = 0
    all_expired: asyncio.Event = field(default_factory=asyncio.Event)

    async def reject(self, authorization: str, writer: asyncio.StreamWriter) -> bool:
        if authorization != f"Bearer {self.expired}":
            return False
        self.rejected += 1
        if self.rejected >= self.clients:
            self.all_expired.set()
        await self.all_expired.wait()
        writer.write(b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\n\r\n")
        return True

    def exchange(self, token: str, writer: asyncio.StreamWriter) -> None:
        self.grants.append(token)
        body = json.dumps(self.replacement).encode()
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
            + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
            + body
        )


def handle_get(request: str, writer: asyncio.StreamWriter) -> None:
    if "accounts/check" in request:
        body = json.dumps(
            {
                "accounts": [
                    {
                        "id": "local-account-id",
                        "workspace_backend_origin": "https://localhost",
                        "account_routing_override": "NO_CONSTRAINT",
                        "plan_type": "plus",
                    }
                ]
            }
        ).encode()
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
            + f"Content-Length: {len(body)}\r\n\r\n".encode()
            + body
        )
        return
    # Decline the WebSocket upgrade to exercise the HTTP stream.
    writer.write(b"HTTP/1.1 426 Upgrade Required\r\nContent-Length: 0\r\n\r\n")


async def post_headers(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter
) -> list[str]:
    try:
        headers = (await reader.readuntil(b"\r\n\r\n")).decode().splitlines()
    except asyncio.IncompleteReadError as exc:
        if exc.partial:
            raise
        return []
    if headers[0].startswith("GET "):
        handle_get(headers[0], writer)
        return []
    return headers


@asynccontextmanager
async def responses(
    replies: list[Reply],
    requests: list[str],
    authorization: str,
    *,
    rotation: Rotation | None = None,
) -> AsyncGenerator[str]:
    async def respond(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            headers = await post_headers(reader, writer)
            if not headers:
                return
            fields = {
                name.lower(): value.strip()
                for name, value in (line.split(":", 1) for line in headers[1:] if line)
            }
            data = json.loads(await reader.readexactly(int(fields["content-length"])))
            if rotation and headers[0].startswith("POST /oauth/token "):
                rotation.exchange(data["refresh_token"], writer)
                return
            items = data.get("input", [])
            # Serve only the user's turns, not title generation or analytics events.
            metadata = data.get("client_metadata", {}).get("x-codex-turn-metadata")
            source = json.loads(metadata or "{}").get("thread_source")
            if not replies or source != "user":
                writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
                return
            if rotation and await rotation.reject(fields["authorization"], writer):
                return
            assert fields["authorization"] == f"Bearer {authorization}"
            requests.append(json.dumps(items))
            reply = replies.pop(0)
            if isinstance(reply, asyncio.Future):
                reply = await reply
            if isinstance(reply, str):
                item = {
                    "type": "message",
                    "id": f"msg_{uuid4().hex}",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": reply}],
                }
            elif isinstance(reply, Script):
                item = {
                    "type": "custom_tool_call",
                    "call_id": f"call_{uuid4().hex}",
                    "name": "exec",
                    "input": reply.text,
                }
            elif isinstance(reply, Patch):
                item = {
                    "type": "custom_tool_call",
                    "call_id": f"call_{uuid4().hex}",
                    "name": "apply_patch",
                    "input": reply.text,
                }
            else:
                item = {
                    "type": "function_call",
                    "call_id": f"call_{uuid4().hex}",
                    "name": "exec_command",
                    "arguments": json.dumps(reply),
                }
            response_id = f"resp_{uuid4().hex}"
            events = [
                {"type": "response.created", "response": {"id": response_id}},
                {"type": "response.output_item.done", "output_index": 0, "item": item},
                {
                    "type": "response.completed",
                    "response": {
                        "id": response_id,
                        "status": "completed",
                        "output": [item],
                    },
                },
            ]
            body = "".join(
                f"event: {event['type']}\ndata: {json.dumps(event)}\n\n"
                for event in events
            ).encode()
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                + f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
                + body
            )
            await writer.drain()
        finally:
            writer.close()

    async with await asyncio.start_server(respond, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        yield f"http://127.0.0.1:{port}"
