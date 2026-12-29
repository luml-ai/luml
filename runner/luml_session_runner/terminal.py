import asyncio
import codecs
import re
from collections.abc import AsyncIterable, Awaitable, Callable
from typing import TYPE_CHECKING
from uuid import UUID

from luml_prisma.client import Identity
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed

from luml_session_runner.redaction import Redactor

if TYPE_CHECKING:
    from luml_session_runner.docker import DockerRuntime
    from luml_session_runner.kubernetes import KubernetesRuntime
    from luml_session_runner.local import LocalRuntime

type TerminalConnection = tuple[
    AsyncIterable[bytes | str],
    Callable[[bytes], Awaitable[None]],
    Callable[[int, int], Awaitable[None]],
]

FRAME_SIZE = 65536
SIZE = re.compile(r"([1-9][0-9]{0,3}),([1-9][0-9]{0,3})")


class Terminal:
    def __init__(
        self,
        runtime: LocalRuntime | DockerRuntime | KubernetesRuntime,
        redactor: Redactor,
    ) -> None:
        self.runtime = runtime
        self.redactor = redactor

    async def attach(
        self, identity: Identity, run_id: UUID, connection_id: UUID, *, readonly: bool
    ) -> None:
        url = identity.platform_url.replace("http", "ws", 1)
        async with (
            connect(
                f"{url}/v1/pe/runner/{run_id}/terminal/{connection_id}",
                additional_headers={"Authorization": f"Bearer {identity.key}"},
                proxy=None,
            ) as socket,
            self.runtime.attach(readonly=readonly) as (stream, write, resize),
            asyncio.TaskGroup() as tasks,
        ):
            await socket.send("")
            output = tasks.create_task(self.stream(socket, stream))
            try:
                async for frame in socket:
                    if readonly or not isinstance(frame, str):
                        continue
                    kind, data = frame[:1], frame[1:]
                    if kind == "d":
                        await write(data.encode())
                    elif kind == "r" and (size := SIZE.fullmatch(data)):
                        await resize(int(size[1]), int(size[2]))
            finally:
                output.cancel()

    async def stream(
        self, socket: ClientConnection, stream: AsyncIterable[bytes | str]
    ) -> None:
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        tail = b""
        chunks: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=16)
        disconnected = False

        async def read() -> None:
            try:
                async for data in stream:
                    await chunks.put(data.encode() if isinstance(data, str) else data)
            finally:
                if not disconnected:
                    await chunks.put(None)

        reader = asyncio.create_task(read())
        try:
            ended = False
            while not ended:
                if (raw := await chunks.get()) is None:
                    break
                # Join what is already waiting, but never wait to fill a frame.
                while len(raw) < FRAME_SIZE and not chunks.empty():
                    if (more := chunks.get_nowait()) is None:
                        ended = True
                        break
                    raw += more
                safe, tail = self.redactor.chunk(tail + raw, final=False)
                await send(socket, decoder.decode(safe))
            await reader
            await send(
                socket,
                decoder.decode(self.redactor.chunk(tail, final=True)[0], final=True),
            )
        except ConnectionClosed:
            pass
        finally:
            disconnected = True
            reader.cancel()
            await asyncio.gather(reader, return_exceptions=True)
            await socket.close()


async def send(socket: ClientConnection, text: str) -> None:
    # Masks and replacement characters can make the text longer than its bytes,
    # and the platform refuses frames over 64 KiB.
    step = FRAME_SIZE if len(text.encode()) <= FRAME_SIZE else FRAME_SIZE // 4
    for start in range(0, len(text), step):
        await socket.send(text[start : start + step])
