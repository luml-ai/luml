"""One writer per notebook store, across processes.

Each lumlflow keeps its own step counter for an open notebook, so two of them
appending to one journal hand out the same steps. The owner of a store holds an
OS advisory lock on `.lumlflow/owner.lock` for as long as it has the notebook
open. The OS lets go of it when the process exits, however it exits, so a lock
file left behind never blocks anyone: it only holds the last owner's details.

The lock belongs to the process. Several stores of one notebook within a process
(a request opening it while another reads it) share the one lock.
"""

import errno
import json
import logging
import os
import socket
import stat
import sys
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from lumlflow import __version__
from lumlflow.flow.errors import FlowError, FlowOpenElsewhere

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

logger = logging.getLogger(__name__)

OWNER_LOCK_NAME = "owner.lock"

# The first byte is the one locked: Windows refuses reads of a locked range,
# and the owner's details after it stay readable to whoever was refused.
_LOCKED_BYTES = 1
_BUSY = frozenset({errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK, errno.EDEADLK})

# A notebook can arrive with its store, so the lock entry is whatever its
# supplier left there. It is never followed: a link would aim the owner record
# at a file of the opener's.
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
# Windows opens in text mode otherwise, and the record's newline would come
# back as CRLF.
_BINARY = getattr(os, "O_BINARY", 0)
# What the owner record starts with: the locked byte, then the JSON object.
_RECORD_START = b'\n{"pid":'


@dataclass
class _Held:
    handle: int | None
    count: int
    # Held by work that must not run under an open store (a repair): nobody
    # in this process shares it meanwhile.
    sole: bool = False


_held: dict[Path, _Held] = {}
_held_lock = threading.Lock()


class OwnerLock:
    """This process's hold on one notebook store. `release` is idempotent."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._released = False

    @classmethod
    def acquire(cls, store_dir: Path, *, sole: bool = False) -> "OwnerLock":
        """Take the store, or share this process's hold on it. `sole` refuses
        to share: for work that must not run under an open store."""
        path = _lock_path(store_dir)
        with _held_lock:
            held = _held.get(path)
            if held is not None:
                if sole:
                    raise FlowError("close the notebook first")
                if held.sole:
                    raise FlowOpenElsewhere(
                        "This notebook is being repaired. Open it once the "
                        "repair is done."
                    )
                held.count += 1
                return cls(path)
            handle = _take(path)
            _held[path] = _Held(handle=handle, count=1, sole=sole)
        return cls(path)

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        with _held_lock:
            held = _held.get(self.path)
            if held is None:
                return
            held.count -= 1
            if held.count > 0:
                return
            del _held[self.path]
            if held.handle is not None:
                _unlock(held.handle)
                os.close(held.handle)


def held_here(store_dir: Path) -> bool:
    """Whether this process holds the store's lock."""
    with _held_lock:
        return _lock_path(store_dir) in _held


def _lock_path(store_dir: Path) -> Path:
    # The directory is resolved, the lock entry in it is not: resolving it
    # would follow a link planted there.
    return store_dir.resolve() / OWNER_LOCK_NAME


def read_owner(store_dir: Path) -> dict[str, object]:
    """The details the last owner left in the lock file, if any were readable."""
    try:
        descriptor = os.open(
            store_dir / OWNER_LOCK_NAME, os.O_RDONLY | _NOFOLLOW | _BINARY
        )
        with os.fdopen(descriptor, "rb") as handle:
            if not _is_lock_file(os.fstat(descriptor)):
                return {}
            handle.seek(_LOCKED_BYTES)
            loaded = json.loads(handle.read().decode("utf-8"))
    except (OSError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def describe(owner: dict[str, object]) -> str:
    parts = []
    if owner.get("pid"):
        parts.append(f"pid {owner['pid']}")
    if owner.get("host") and owner.get("host") != socket.gethostname():
        parts.append(f"on {owner['host']}")
    if owner.get("state_dir"):
        parts.append(f"state dir {owner['state_dir']}")
    if owner.get("version"):
        parts.append(f"lumlflow {owner['version']}")
    return ", ".join(parts)


def open_elsewhere(store_dir: Path) -> FlowOpenElsewhere:
    owner = read_owner(store_dir)
    details = describe(owner)
    suffix = f" ({details})" if details else ""
    return FlowOpenElsewhere(
        f"This notebook is already open in another lumlflow{suffix}. "
        "Close it there, or stop that lumlflow, then open it here.",
        owner=owner,
    )


def _take(path: Path) -> int | None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        handle = _open_lock(path)
    except OSError as error:
        # ELOOP is POSIX refusing a link; EMLINK is how FreeBSD says it.
        if error.errno in (errno.ELOOP, errno.EMLINK) or path.is_symlink():
            raise _not_a_lock_file(path) from error
        raise
    os.set_inheritable(handle, False)
    try:
        if not _is_lock_file(os.fstat(handle)) or path.is_symlink():
            raise _not_a_lock_file(path)
    except BaseException:
        os.close(handle)
        raise
    try:
        locked = _lock(handle)
    except OSError as error:
        os.close(handle)
        # A filesystem that cannot lock at all (some network mounts) must not
        # make its notebooks impossible to open: open them unguarded.
        logger.warning("could not lock %s, opening without it: %s", path, error)
        return None
    if not locked:
        os.close(handle)
        raise open_elsewhere(path.parent)
    try:
        # Read under the lock: before it, another owner may be mid-write.
        if not _holds_a_record(handle):
            raise _not_a_lock_file(path)
    except BaseException:
        _unlock(handle)
        os.close(handle)
        raise
    # Only now: a file that is no lock keeps the access its owner gave it.
    _share_like_the_store(handle, path.parent)
    try:
        _write_owner(handle)
    except OSError:
        logger.warning("could not record the owner in %s", path, exc_info=True)
    return handle


def _open_lock(path: Path) -> int:
    if _NOFOLLOW:
        return os.open(path, os.O_CREAT | os.O_RDWR | _NOFOLLOW | _BINARY, 0o644)
    # Without O_NOFOLLOW (Windows) a creating open follows a link to nothing
    # and makes the file it points at. O_EXCL never follows one, so create
    # only with it, and open what is already there without creating.
    if path.is_symlink():
        raise _not_a_lock_file(path)
    try:
        return os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR | _BINARY, 0o644)
    except FileExistsError:
        return os.open(path, os.O_RDWR | _BINARY)


def _is_lock_file(status: os.stat_result) -> bool:
    """A plain file with one name: a second name would be another file's."""
    return stat.S_ISREG(status.st_mode) and status.st_nlink == 1


def _holds_a_record(handle: int) -> bool:
    """Whether the file is empty or holds an owner record: nothing else is
    written over."""
    os.lseek(handle, 0, os.SEEK_SET)
    start = os.read(handle, len(_RECORD_START))
    return not start or start == _RECORD_START


def _not_a_lock_file(path: Path) -> FlowError:
    return FlowError(
        f"{path} is not a lumlflow lock file, so this notebook was not opened "
        "and that file was left untouched. Check what it is, remove it from "
        "the notebook, then open the notebook again."
    )


def _share_like_the_store(handle: int, store_dir: Path) -> None:
    """Give the lock file the store directory's group and its read and write
    bits. A store its group can write to is one several accounts open in turn,
    and each of them opens the lock for writing: created 0644, or in the
    creator's own group, it would shut out everyone but the first. Only the
    file's owner can do this, so it also mends a lock an older lumlflow left."""
    if sys.platform == "win32":
        return
    try:
        status = os.fstat(handle)
        if status.st_uid != os.geteuid():
            return
        store = os.stat(store_dir)
        shared = stat.S_IMODE(store.st_mode) & 0o066
        if status.st_gid != store.st_gid:
            try:
                os.fchown(handle, -1, store.st_gid)
            except OSError:
                pass  # Not a member of the store's group.
            status = os.fstat(handle)
        if status.st_gid != store.st_gid:
            # The group bits would go to the creator's group, not the store's.
            shared &= ~0o060
        wanted = 0o600 | shared
        if stat.S_IMODE(status.st_mode) != wanted:
            os.fchmod(handle, wanted)
    except OSError:
        logger.warning("could not set the mode of the lock in %s", store_dir)


def _lock(handle: int) -> bool:
    """True when taken, False when someone else holds it; raises when the
    filesystem cannot lock."""
    try:
        if sys.platform == "win32":
            os.lseek(handle, 0, os.SEEK_SET)
            msvcrt.locking(handle, msvcrt.LK_NBLCK, _LOCKED_BYTES)
        else:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        if sys.platform == "win32" or error.errno in _BUSY:
            return False
        raise
    return True


def _unlock(handle: int) -> None:
    try:
        if sys.platform == "win32":
            os.lseek(handle, 0, os.SEEK_SET)
            msvcrt.locking(handle, msvcrt.LK_UNLCK, _LOCKED_BYTES)
        else:
            fcntl.flock(handle, fcntl.LOCK_UN)
    except OSError:
        pass


def _write_owner(handle: int) -> None:
    from lumlflow.flow.daemon import workspace

    owner = {
        "pid": os.getpid(),
        "host": socket.gethostname(),
        "state_dir": str(workspace.state_dir()),
        "executable": sys.executable,
        "version": __version__,
        "since": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    body = b"\n" + json.dumps(owner).encode("utf-8") + b"\n"
    os.lseek(handle, 0, os.SEEK_SET)
    os.write(handle, body)
    os.ftruncate(handle, len(body))
