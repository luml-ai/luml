import asyncio
import logging
import os
import shutil
import stat
import sys
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Never
from uuid import UUID

from packaging.version import InvalidVersion, Version

from luml_prisma._launch import diagnostic
from luml_prisma.version import __version__


class ActivityGate:
    def __init__(self) -> None:
        self._admission = asyncio.Lock()
        self._active: int = 0
        self._idle = asyncio.Event()
        self._idle.set()

    @asynccontextmanager
    async def running(self) -> AsyncGenerator[None, None]:
        async with self._admission:
            self._active += 1
            self._idle.clear()
        try:
            yield
        finally:
            self._active -= 1
            if not self._active:
                self._idle.set()

    @asynccontextmanager
    async def updating(
        self, *, check: Callable[[], Awaitable[object]] | None = None
    ) -> AsyncGenerator[None, None]:
        while True:
            await self._idle.wait()
            if check is not None:
                await check()
            async with self._admission:
                if not self._active:
                    yield
                    return


class MemoryGate(ActivityGate):
    @asynccontextmanager
    async def updating(
        self, *, check: Callable[[], Awaitable[object]] | None = None
    ) -> AsyncGenerator[None, None]:
        # New readers must not continually postpone a queued snapshot.
        async with self._admission:
            await self._idle.wait()
            if check is not None:
                await check()
            yield


class WorkGate(ActivityGate):
    def __init__(self) -> None:
        super().__init__()
        self.memory = MemoryGate()

    @asynccontextmanager
    async def running(self, *, uses_memory: bool = True) -> AsyncGenerator[None, None]:
        """Defer client updates and protect memory used by local work."""
        async with (
            super().running(),
            self.memory.running() if uses_memory else nullcontext(),
        ):
            yield


def release_version(value: object) -> str:
    if isinstance(value, str) and len(value) <= 64:
        try:
            if str(Version(value)) == value:
                return value
        except InvalidVersion:
            pass
    raise ValueError("Expected an exact, canonical client release version")


def _launch_args(
    release: Path, version: str, message: str, args: list[str]
) -> list[str]:
    return [
        sys.executable,
        "-P",
        str(Path(__file__).with_name("_launch.py")),
        str(release),
        version,
        message,
        *args,
    ]


def _launch(release: Path, version: str, message: str) -> Never:
    os.execv(sys.executable, _launch_args(release, version, message, sys.argv[1:]))


def _private_group(gid: int) -> bool:
    # With user private groups (Debian, Ubuntu, Fedora) the default umask 002 makes
    # directories group-writable, but the group holds only its user.
    import grp
    import pwd

    try:
        group = grp.getgrgid(gid)
        user = pwd.getpwuid(os.geteuid()).pw_name
    except KeyError:
        return False
    return gid == os.getegid() and group.gr_name == user and set(group.gr_mem) <= {user}


def _writable_by_others(info: os.stat_result) -> bool:
    return bool(
        info.st_mode & 0o002
        or (info.st_mode & 0o020 and not _private_group(info.st_gid))
    )


def _release_store(data_dir: Path, *, create: bool = False) -> Path:
    releases = data_dir.absolute() / "releases"
    if not hasattr(os, "geteuid"):
        raise PermissionError("Cannot verify ownership of the client release directory")
    uid = os.geteuid()
    for parent in reversed(releases.parents):
        info = parent.lstat()
        sticky_ancestor = parent != releases.parent and info.st_mode & stat.S_ISVTX
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid not in (0, uid)
            or (_writable_by_others(info) and not sticky_ancestor)
        ):
            raise PermissionError(f"Unsafe client release directory: {parent}")
    if create:
        releases.mkdir(mode=0o700, exist_ok=True)
    info = releases.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != uid or info.st_mode & 0o077:
        raise PermissionError(
            f"Client releases require an owner-only directory: {releases}"
        )
    return releases.resolve()


def resume_release(data_dir: Path) -> None:
    if not (data_dir / "releases" / "active").exists():
        return
    try:
        releases = _release_store(data_dir)
        if Path(__file__).resolve().parents[2] == releases:
            return
        version = release_version((releases / "active").read_text())
        # A newer manual install of the package replaces an older staged release.
        if Version(version) <= Version(__version__):
            return
        release = releases / version
        if release.is_symlink():
            raise PermissionError("The selected client release is a symbolic link")
    except FileNotFoundError:
        return
    except (OSError, ValueError) as exc:
        logging.warning("Using the installed Prisma client: %s", exc)
        return
    _launch(release, version, "resume")


def _stored_version(marker: Path) -> str | None:
    try:
        return release_version(marker.read_text())
    except (FileNotFoundError, ValueError):
        return None


def remember_release(data_dir: Path) -> None:
    release = Path(__file__).resolve().parents[1]
    if release.parent != (data_dir / "releases").resolve():
        return
    releases = _release_store(data_dir)
    version = release_version(release.name)
    active = releases / "active"
    current = _stored_version(active)
    if current != version:
        previous = current or _stored_version(releases / "previous")
        with TemporaryDirectory(dir=releases) as directory:
            pending = Path(directory) / "marker"
            if current:
                pending.write_text(current)
                pending.replace(releases / "previous")
            pending.write_text(version)
            pending.replace(active)
        for path in releases.iterdir():
            if path.name in (version, previous) or not path.is_dir():
                continue
            try:
                release_version(path.name)
            except ValueError:
                continue
            try:
                shutil.rmtree(path)
            except OSError as exc:
                logging.warning(
                    "Could not remove obsolete client release %s: %s", path, exc
                )
    os.environ.pop("LUML_PRISMA_STARTING", None)


async def _check_command(args: list[str], failure: str) -> None:
    env = os.environ.copy()
    env.pop("LUML_PRISMA_PAIRING_KEY", None)
    process = await asyncio.create_subprocess_exec(
        *args,
        # A checkout's package index settings must not select Prisma's next release.
        cwd=Path.home(),
        env=env,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        async with asyncio.timeout(300):
            assert process.stdout is not None
            tail = b""
            truncated = False
            while chunk := await process.stdout.read(8192):
                tail += chunk
                if len(tail) > 8192:
                    truncated = True
                    tail = tail[-8192:]
            if code := await process.wait():
                if truncated:
                    # The first line may start inside a credential-bearing URL.
                    tail = tail.partition(b"\n")[2]
                detail = (
                    diagnostic(tail.decode(errors="replace")) or f"exit status {code}"
                )
                raise RuntimeError(f"{failure}: {detail}")
    except TimeoutError:
        raise RuntimeError(f"{failure} (timed out)") from None
    finally:
        if process.returncode is None:
            process.kill()
            await process.communicate()


async def _stage(releases: Path, version: str) -> Path:
    release = releases / version
    failure = f"Prisma client {version} failed its startup check"
    with TemporaryDirectory(dir=releases) as directory:
        candidate = Path(directory) / "package"
        uv = shutil.which("uv")
        installer = (
            [uv, "pip", "install", "--python", sys.executable]
            if uv
            else [sys.executable, "-m", "pip", "install"]
        )
        await _check_command(
            [
                *installer,
                "--only-binary=:all:",
                "--target",
                str(candidate),
                f"luml-prisma=={version}",
            ],
            f"Could not install luml-prisma {version} from the configured index",
        )
        await _check_command(_launch_args(candidate, version, "", ["--help"]), failure)
        superseded = Path(directory) / "superseded"
        if release.exists():
            release.rename(superseded)
        try:
            candidate.rename(release)
        except OSError:
            if superseded.exists():
                superseded.rename(release)
            raise
    return release


async def update_client(
    data_dir: Path,
    message_id: UUID,
    content: dict[str, object],
    require_pending: Callable[[], Awaitable[None]],
) -> None:
    if content.get("target") != "client":
        raise ValueError("Only client updates are supported")
    version = release_version(content.get("version"))
    requested = Version(version)
    running = Version(__version__)
    if requested == running:
        return
    if requested < running:
        raise ValueError("The requested client version must be newer")
    if os.environ.get("LUML_PRISMA_FAILED_UPDATE") == str(message_id):
        reason = os.environ.get("LUML_PRISMA_UPDATE_REASON", "")
        raise RuntimeError(
            f"Prisma client {version} could not start"
            + (f": {diagnostic(reason)}" if reason else "")
        )
    release = await _stage(_release_store(data_dir, create=True), version)
    await require_pending()
    _launch(release, version, str(message_id))
