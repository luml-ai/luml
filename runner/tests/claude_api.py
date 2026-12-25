import asyncio
import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from uuid import uuid4

type Reply = str | tuple[str, dict[str, object]]


def stream(model: str, reply: Reply) -> bytes:
    message = {
        "id": f"msg_{uuid4().hex}",
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": [],
        "usage": {"input_tokens": 1, "output_tokens": 0},
    }
    if isinstance(reply, str):
        block = {"type": "text", "text": ""}
        delta = {"type": "text_delta", "text": reply}
        reason = "end_turn"
    else:
        block = {
            "type": "tool_use",
            "id": f"toolu_{uuid4().hex}",
            "name": reply[0],
            "input": {},
        }
        delta = {"type": "input_json_delta", "partial_json": json.dumps(reply[1])}
        reason = "tool_use"
    events = [
        {"type": "message_start", "message": message},
        {"type": "content_block_start", "index": 0, "content_block": block},
        {"type": "content_block_delta", "index": 0, "delta": delta},
        {"type": "content_block_stop", "index": 0},
        {
            "type": "message_delta",
            "delta": {"stop_reason": reason, "stop_sequence": None},
            "usage": {"output_tokens": 10},
        },
        {"type": "message_stop"},
    ]
    return "".join(
        f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events
    ).encode()


@asynccontextmanager
async def messages(
    replies: list[Reply], requests: list[str], *, systems: list[str] | None = None
) -> AsyncGenerator[str]:
    async def respond(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        try:
            headers = (
                (await reader.readuntil(b"\r\n\r\n")).decode().strip().splitlines()
            )
            fields = {
                name.lower(): value
                for name, value in (line.split(":", 1) for line in headers[1:])
            }
            data = json.loads(await reader.readexactly(int(fields["content-length"])))
            # The terminal also sends separate title generation requests.
            if not data.get("tools") or not data.get("stream") or not replies:
                writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
                return
            requests.append(json.dumps(data["messages"]))
            if systems is not None:
                systems.append(json.dumps(data["system"]))
            body = stream(data["model"], replies.pop(0))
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
