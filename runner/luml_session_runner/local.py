import asyncio
import ctypes
import fcntl
import os
import pty
import select
import signal
import subprocess
import sys
import termios
import time
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import ExitStack, asynccontextmanager, nullcontext, suppress
from pathlib import Path
from tempfile import TemporaryFile
from threading import Thread
from typing import TYPE_CHECKING, BinaryIO

import psutil

from luml_session_runner.files import nofollow, publish
from luml_session_runner.redaction import Redactor

if TYPE_CHECKING:
    from luml_session_runner.terminal import TerminalConnection

_children: dict[Path, subprocess.Popen[bytes]] = {}
PR_SET_CHILD_SUBREAPER = 36
DEFAULT_SIZE = (40, 120)
TERMINAL_ERROR = "Could not save terminal output"


class LocalRuntime:
    def __init__(self, folder: Path) -> None:
        self.folder: Path = folder
        self.marker: Path = folder.parent.parent / "processes" / folder.name
        self.owner: str = f"{folder.parent.parent.name}/{folder.name} "
        self.environment: dict[str, str] = {}
        self.started: str = "a local process"

    def running(self) -> bool:
        child = _children.get(self.marker)
        if child and child.poll() is not None:
            del _children[self.marker]
        try:
            with self.marker.open() as marker:
                fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        except FileNotFoundError:
            pass
        return False

    def start(self, cwd: Path, command: list[str]) -> None:
        env = {
            "PATH": os.defpath,
            "HOME": str(self.folder / "home"),
            "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
            "PYTHONNOUSERSITE": "1",
            "TERM": "xterm-256color",
        }
        if self.environment.keys() & env.keys():
            raise ValueError("Agent secret conflicts with the runtime environment")
        self.marker.parent.mkdir(mode=0o700, exist_ok=True)
        with self.marker.open("a+") as marker:
            # The terminal supervisor holds this lock across client restarts.
            fcntl.flock(marker, fcntl.LOCK_EX | fcntl.LOCK_NB)
            marker.truncate(0)
            marker.write(self.owner)
            marker.flush()
            pipe = self.folder / "terminal.in"
            pipe.unlink(missing_ok=True)
            os.mkfifo(pipe, mode=0o600)
            _children[self.marker] = subprocess.Popen(
                [
                    sys.executable,
                    "-P",
                    "-m",
                    "luml_session_runner.local",
                    str(self.folder),
                    str(marker.fileno()),
                    *command,
                ],
                pass_fds=(marker.fileno(),),
                start_new_session=True,
                cwd=cwd,
                env=env | self.environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )

    async def send_signal(self, action: signal.Signals) -> None:
        while self.running():
            contents = self.marker.read_text()
            if not contents.startswith(self.owner):
                raise ValueError("Unrecognized local process")
            if pid := contents.removeprefix(self.owner):
                if not pid.isdecimal() or int(pid) <= 1:
                    raise ValueError("Invalid process group")
                with suppress(ProcessLookupError, psutil.NoSuchProcess):
                    root = psutil.Process(int(pid))
                    if os.getpgid(root.pid) != root.pid:
                        raise ValueError("Invalid process group")
                    # Claude launches tools and hooks in separate process groups.
                    if action != signal.SIGCONT:
                        root.suspend()
                    for child in root.children(recursive=True):
                        with suppress(psutil.NoSuchProcess):
                            child.send_signal(action)
                    os.killpg(root.pid, action)
                return
            await asyncio.sleep(0.01)

    async def stop(self) -> None:
        if self.marker.is_symlink() or not self.marker.is_file():
            return
        if not self.marker.read_bytes().startswith(self.owner.encode()):
            return
        while self.running():
            await self.send_signal(signal.SIGKILL)
            await asyncio.sleep(0.01)
        if child := _children.pop(self.marker, None):
            await asyncio.to_thread(child.wait)
        self.marker.unlink(missing_ok=True)

    @asynccontextmanager
    async def attach(self, *, readonly: bool) -> AsyncGenerator[TerminalConnection]:
        async def write(data: bytes) -> None:
            if not readonly:
                with open(
                    self.folder / "terminal.in",
                    "wb",
                    buffering=0,
                    opener=lambda path, flags: os.open(path, flags | os.O_NONBLOCK),
                ) as incoming:
                    incoming.write(data)

        async def output() -> AsyncIterator[bytes]:
            with open(self.folder / "terminal.out", "rb", opener=nofollow) as stream:
                while True:
                    running = self.running()
                    if data := stream.read(16384):
                        yield data
                    elif running:
                        await asyncio.sleep(0.02)
                    else:
                        return

        # Resizing would need a control channel to the supervisor's PTY master.
        async def resize(columns: int, rows: int) -> None:
            pass

        yield output(), write, resize


def write_terminal(output: BinaryIO, data: bytes) -> bool:
    remaining = memoryview(data)
    failures = 0
    while remaining:
        try:
            written = output.write(remaining)
            if not written:
                raise OSError(TERMINAL_ERROR)
        except OSError:
            failures += 1
            if failures == 3:
                return False
            time.sleep(0.05)
        else:
            remaining = remaining[written:]
            failures = 0
    return True


def capture_failure(folder: Path, storage: ExitStack) -> None:
    with suppress(OSError):
        storage.close()
    with suppress(OSError):
        publish(folder / "failure", TERMINAL_ERROR)


def relay_terminal(folder: Path, master: int, masks: Redactor | None) -> bool:
    tail = b""
    with (
        ExitStack() as storage,
        (
            nullcontext(sys.stdin.buffer)
            if masks
            else (folder / "terminal.in").open("r+b", buffering=0)
        ) as incoming,
    ):
        try:
            # Leave room to save the exit, failure and result on a full volume.
            reserve = storage.enter_context(TemporaryFile(dir=folder, buffering=0))
            reserve.write(bytes(256 * 1024))
            output = storage.enter_context(
                (folder / "terminal.out").open("ab", buffering=0)
            )
        except OSError:
            output = None
            capture_failure(folder, storage)
        while True:
            readable, _, _ = select.select([master, incoming], [], [])
            if master in readable:
                try:
                    data = os.read(master, 16384)
                except OSError:
                    break
                if not data:
                    break
                if output is not None and not write_terminal(output, data):
                    # Keep draining the PTY so the worker can still exit.
                    output = None
                    capture_failure(folder, storage)
                if masks:
                    # Docker keeps stdout for terminal replay even without a viewer.
                    safe, tail = masks.chunk(tail + data, final=False)
                    sys.stdout.buffer.write(safe)
                    sys.stdout.buffer.flush()
            if incoming in readable:
                os.write(master, os.read(incoming.fileno(), 4096))
        if masks:
            sys.stdout.buffer.write(masks.chunk(tail, final=True)[0])
            sys.stdout.buffer.flush()
        return output is not None


def outer_size() -> tuple[int, int]:
    try:
        rows, columns = termios.tcgetwinsize(sys.stdin.fileno())
    except termios.error, OSError, ValueError:
        return DEFAULT_SIZE
    return (rows, columns) if rows and columns else DEFAULT_SIZE


def resize_inner(master: int) -> None:
    with suppress(termios.error, OSError):
        termios.tcsetwinsize(master, outer_size())


def kill_workers() -> None:
    supervisor = psutil.Process()
    while workers := supervisor.children():
        for worker in workers:
            with suppress(psutil.NoSuchProcess):
                worker.kill()
        for worker in workers:
            os.waitpid(worker.pid, 0)


def supervise(
    folder: Path,
    command: list[str],
    *,
    marker: int | None = None,
    masks: Redactor | None = None,
    started: Path | None = None,
) -> None:
    size = outer_size()
    pid, master = pty.fork()
    if pid == 0:
        termios.tcsetwinsize(0, size)
        if marker is not None:
            os.close(marker)
        os.execvp(command[0], command)
    if marker is not None:
        os.write(marker, str(pid).encode())
    if started is not None:
        publish(started, str(pid))
    # Setting the size on the master signals SIGWINCH to the harness.
    signal.signal(signal.SIGWINCH, lambda signum, frame: resize_inner(master))
    # A worker may keep the terminal open after the harness exits.
    captured = False

    def relay() -> None:
        nonlocal captured
        try:
            captured = relay_terminal(folder, master, masks)
        finally:
            os.close(master)

    terminal = Thread(target=relay)
    terminal.start()
    while True:
        child_pid, status = os.wait()
        if child_pid == pid:
            break
    kill_workers()
    terminal.join()
    if folder.exists():
        if not captured and not (folder / "failure").exists():
            publish(folder / "failure", TERMINAL_ERROR)
        publish(folder / "exit", str(os.waitstatus_to_exitcode(status)))


if __name__ == "__main__":
    # In a container PID 1 already adopts orphaned workers.
    if sys.platform == "linux":
        libc = ctypes.CDLL(None, use_errno=True)
        if libc.prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) != 0:
            error = ctypes.get_errno()
            raise OSError(error, os.strerror(error))
    supervise(Path(sys.argv[1]), sys.argv[3:], marker=int(sys.argv[2]))
