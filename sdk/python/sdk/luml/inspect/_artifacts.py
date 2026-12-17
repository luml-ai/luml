from __future__ import annotations

import csv
import io
import json
import re
import tarfile
import zipfile
from collections.abc import Generator
from contextlib import ExitStack, contextmanager
from functools import cached_property
from itertools import islice
from pathlib import Path
from typing import IO, TYPE_CHECKING

from luml.artifacts._base import DiskReference
from luml.artifacts.dataset._manifest import (
    DatasetArtifactManifest,
    TabularDatasetPayload,
)
from luml.artifacts.skill import SKILL_PREFIX, check_skill_path
from luml.inspect._platform import platform
from luml.inspect._results import (
    DEFAULT_LIMIT,
    Page,
    Row,
    bounded,
    check_limit,
    content,
    page,
)

if TYPE_CHECKING:
    from luml_api import RemoteArtifact

type Source = str | Path | DiskReference | RemoteArtifact
_SNAPSHOT = re.compile(
    r"(?:meta_artifacts/dataforce\.studio~c~~c~experiment_snapshot~c~v[12]~~et~~[^/]+/)?"
    r"exp\.db(?:\.zip)?"
)


class _AttachmentTar(io.RawIOBase):
    """Seek over older archives whose index points at tar headers or is absent."""

    def __init__(self, remote: RemoteArtifact, member: str) -> None:
        self.remote: RemoteArtifact = remote
        self.member: str = member
        self.size: int = remote.artifact.file_index[member][1]
        self.pos: int = 0

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        self.pos = (0, self.pos, self.size)[whence] + offset
        return self.pos

    def read(self, size: int = -1) -> bytes:
        if size < 0:
            raise ValueError("Unbounded read of attachment archive")
        if self.pos >= self.size:
            return b""
        data = self.remote.read_member(
            self.member, offset=self.pos, size=min(size, self.size - self.pos)
        )
        self.pos += len(data)
        return data


@contextmanager
def open_artifact(source: Source, kind: str | None = None) -> Generator[Artifact]:
    with ExitStack() as stack:
        if isinstance(source, str) and source.startswith("luml://"):
            client, artifact_id = stack.enter_context(platform(source))
            source = stack.enter_context(client.artifacts.open_remote(artifact_id))
        if isinstance(source, str | Path | DiskReference):
            path = Path(
                source.path if isinstance(source, DiskReference) else source
            ).expanduser()
            archive = stack.enter_context(tarfile.open(path, "r:"))
            yield Artifact(archive, path.stat().st_size, kind)
        else:
            yield Artifact(source, source.artifact.size, kind)


class Artifact:
    def __init__(
        self, archive: tarfile.TarFile | RemoteArtifact, size: int, kind: str | None
    ) -> None:
        self._archive: tarfile.TarFile | RemoteArtifact = archive
        self.size: int = size
        self.index: dict[str, tarfile.TarInfo] = {}
        self.manifest: Row
        if isinstance(archive, tarfile.TarFile):
            for member in archive:
                if not member.isfile():
                    continue
                if member.name in self.index or member.size < 0:
                    raise ValueError(f"Duplicate or invalid member {member.name!r}")
                self.index[member.name] = member
            self.manifest = json.loads(self.read("manifest.json"))
        else:
            details = archive.artifact
            self.manifest = details.manifest
            # The platform may return the file index in JSON key order.
            for name, (offset, length) in sorted(
                details.file_index.items(), key=lambda item: item[1][0]
            ):
                member = tarfile.TarInfo(name)
                member.offset_data = offset
                member.size = length
                self.index[name] = member
        if not isinstance(self.manifest, dict) or not (
            self.manifest.get("artifact_type") or self.manifest.get("variant")
        ):
            raise ValueError("Invalid artifact manifest")
        # FNNX model manifests predate the artifact_type field.
        self.kind: str = self.manifest.get("artifact_type", "model")
        if self.kind not in ("model", "experiment", "dataset", "skill"):
            raise ValueError(f"Unknown artifact kind {self.kind!r}")
        if kind is not None and kind != self.kind:
            raise ValueError(f"Expected a {kind} artifact, got {self.kind}")

    @property
    def remote(self) -> RemoteArtifact | None:
        return None if isinstance(self._archive, tarfile.TarFile) else self._archive

    @contextmanager
    def open_member(self, name: str) -> Generator[IO[bytes]]:
        if name not in self.index:
            raise ValueError(f"Artifact member {name!r} not found")
        if isinstance(self._archive, tarfile.TarFile):
            stream = self._archive.extractfile(self.index[name])
            if stream is None:
                raise ValueError(f"Cannot read artifact member {name!r}")
        else:
            stream = io.BytesIO(self._archive.read_member(name))
        with stream:
            yield stream

    def read(self, name: str) -> bytes:
        with self.open_member(name) as stream:
            return stream.read()

    @cached_property
    def _attachment_index(self) -> Row | None:
        member = self.snapshot().rsplit("exp.db", 1)[0] + "attachments.index.json"
        if member not in self.index:
            return None
        index = json.loads(self.read(member))
        if not isinstance(index, dict):
            raise ValueError("Invalid attachment index")
        # Older indexes included directories and pointed at tar headers.
        return None if "attachments/" in index else index

    def attachment(self, name: str) -> bytes | None:
        member = self.snapshot().rsplit("exp.db", 1)[0] + "attachments.tar"
        key = f"attachments/{name}"
        if member not in self.index:
            raise ValueError(f"Artifact member {member!r} not found")
        if self.remote is not None and self._attachment_index is not None:
            if key not in self._attachment_index:
                return None
            entry = self._attachment_index[key]
            if (
                not isinstance(entry, list)
                or len(entry) != 2
                or not all(type(n) is int for n in entry)
            ):
                raise ValueError("Invalid attachment range")
            return self.remote.read_member(member, offset=entry[0], size=entry[1])
        files = (
            self.open_member(member)
            if self.remote is None
            else _AttachmentTar(self.remote, member)
        )
        with (
            files as stream,
            tarfile.open(fileobj=stream, mode="r:") as nested,
        ):
            for item in nested:
                if item.name == key and item.isfile():
                    data = nested.extractfile(item)
                    if data is not None:
                        return data.read()
        return None

    def snapshot(self) -> str:
        for name in self.index:
            if self.kind in ("experiment", "model") and _SNAPSHOT.fullmatch(name):
                return name
        raise ValueError(f"No experiment snapshot in {self.kind} artifact")

    def unzip(self, name: str, member: str) -> bytes:
        with self.open_member(name) as stream, zipfile.ZipFile(stream) as archive:
            try:
                return archive.read(member)
            except KeyError:
                raise ValueError(f"{member!r} missing from {name!r}") from None


def manifest(source: Source, *, limit: int = DEFAULT_LIMIT) -> Row:
    check_limit(limit)
    with open_artifact(source) as artifact:
        return {k: bounded(v, limit) for k, v in artifact.manifest.items()}


def members(source: Source, *, limit: int = DEFAULT_LIMIT) -> Page:
    with open_artifact(source) as artifact:
        return page(
            [
                {"name": name, "size": member.size}
                for name, member in artifact.index.items()
            ],
            limit,
        )


def metadata(source: Source, *, limit: int = DEFAULT_LIMIT) -> Page:
    with open_artifact(source, "model") as artifact:
        entries: list[Row] = []
        for name in artifact.index:
            if re.fullmatch(r"meta(?:-[^/]+)?\.json", name):
                data = json.loads(artifact.read(name))
                if not isinstance(data, list) or not all(
                    isinstance(item, dict) for item in data
                ):
                    raise ValueError(f"Invalid metadata in {name}")
                entries.extend(data)
        return page(entries, limit)


def card(source: Source) -> dict[str, str]:
    with open_artifact(source, "model") as artifact:
        for name in artifact.index:
            if name == "card.zip" or re.fullmatch(
                r"meta_artifacts/[^/]+/model_card\.zip", name
            ):
                return content(artifact.unzip(name, "index.html"))
        raise ValueError("No model card in artifact")


def files(source: Source, *, limit: int = DEFAULT_LIMIT) -> Page:
    with open_artifact(source, "skill") as artifact:
        return page(
            [
                {
                    "name": check_skill_path(name.removeprefix(SKILL_PREFIX)),
                    "size": member.size,
                }
                for name, member in artifact.index.items()
                if name.startswith(SKILL_PREFIX)
            ],
            limit,
        )


def file(source: Source, name: str) -> dict[str, str]:
    with open_artifact(source, "skill") as artifact:
        return content(artifact.read(SKILL_PREFIX + check_skill_path(name)))


def preview(
    source: Source, chunk: str | None = None, *, limit: int = DEFAULT_LIMIT
) -> Page:
    """Read the first rows of a dataset member, defaulting to its first chunk."""
    check_limit(limit)
    with open_artifact(source, "dataset") as artifact:
        payload = DatasetArtifactManifest.model_validate(artifact.manifest).payload
        if isinstance(payload, TabularDatasetPayload):
            formats = {
                name: split.file_format
                for subset in payload.subsets.values()
                for split in subset.splits.values()
                for name in split.chunk_files
            }
        else:
            formats = {
                name: "arrow"
                for name in artifact.index
                if name.startswith(payload.data_dir) and name.endswith(".arrow")
            }
        if chunk is None:
            chunk = next((name for name in artifact.index if name in formats), None)
        if chunk is None or chunk not in formats:
            raise ValueError(f"Dataset chunk not found: {chunk!r}")
        with artifact.open_member(chunk) as stream:
            rows: list[Row] = []
            total = 0
            if formats[chunk] == "csv":
                reader = csv.DictReader(
                    io.TextIOWrapper(stream, encoding="utf-8-sig", newline="")
                )
                rows = list(islice(reader, limit))
                return page(rows, limit, len(rows) + sum(1 for _ in reader))

            try:
                import pyarrow.ipc
                import pyarrow.parquet
            except ImportError:
                raise ImportError(
                    "Install luml-sdk[datasets] to preview Parquet or Arrow"
                ) from None
            if formats[chunk] == "parquet":
                parquet = pyarrow.parquet.ParquetFile(stream)
                total = parquet.metadata.num_rows
                batch = next(parquet.iter_batches(batch_size=limit), None)
                rows = batch.to_pylist() if batch is not None else []
            else:
                for batch in pyarrow.ipc.open_stream(stream):
                    total += batch.num_rows
                    if len(rows) < limit:
                        rows.extend(batch.slice(0, limit - len(rows)).to_pylist())
            return page(rows, limit, total)
