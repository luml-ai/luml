# ruff: noqa: N802 - APSW names the SQLite VFS callbacks.
from collections.abc import Generator
from contextlib import closing, contextmanager
from uuid import uuid4

import apsw
from luml_api import RemoteArtifact


class _DatabaseFile(apsw.VFSFile):
    def __init__(self, remote: RemoteArtifact, member: str) -> None:
        self.remote: RemoteArtifact = remote
        self.member: str = member

    def xRead(self, amount: int, offset: int) -> bytes:
        return self.remote.read_member(self.member, offset=offset, size=amount)

    def xFileSize(self) -> int:
        return self.remote.artifact.file_index[self.member][1]

    def xDeviceCharacteristics(self) -> int:
        return apsw.SQLITE_IOCAP_IMMUTABLE

    def xFileControl(self, op: int, ptr: int) -> bool:
        return False

    def xClose(self) -> None:
        pass


class _SnapshotVFS(apsw.VFS):
    def __init__(self, remote: RemoteArtifact, member: str) -> None:
        self.name: str = f"luml-{uuid4().hex}"
        super().__init__(self.name, "")
        self.remote: RemoteArtifact = remote
        self.member: str = member

    def xOpen(
        self, name: str | apsw.URIFilename | None, flags: list[int]
    ) -> apsw.VFSFile:
        if (
            not flags[0] & apsw.SQLITE_OPEN_MAIN_DB
            or not flags[0] & apsw.SQLITE_OPEN_READONLY
        ):
            raise apsw.ReadOnlyError("Only the experiment snapshot may be opened")
        flags[1] = apsw.SQLITE_OPEN_READONLY
        return _DatabaseFile(self.remote, self.member)


@contextmanager
def remote_connection(
    remote: RemoteArtifact, member: str
) -> Generator[apsw.Connection]:
    vfs = _SnapshotVFS(remote, member)
    try:
        with closing(
            apsw.Connection("exp.db", flags=apsw.SQLITE_OPEN_READONLY, vfs=vfs.name)
        ) as conn:
            yield conn
    except apsw.Error as error:
        raise ValueError(f"Cannot read experiment database: {error}") from None
    finally:
        vfs.unregister()
