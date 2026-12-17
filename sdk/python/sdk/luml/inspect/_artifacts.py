import csv
import io
import json
import re
import tarfile
import zipfile
from collections.abc import Generator
from contextlib import contextmanager
from itertools import islice
from pathlib import Path
from typing import IO

from luml.artifacts._base import DiskReference
from luml.artifacts.dataset._manifest import (
    DatasetArtifactManifest,
    TabularDatasetPayload,
)
from luml.artifacts.skill import SKILL_PREFIX, check_skill_path
from luml.inspect._results import (
    DEFAULT_LIMIT,
    Page,
    Row,
    bounded,
    check_limit,
    content,
    page,
)

type Source = str | Path | DiskReference
_SNAPSHOT = re.compile(
    r"(?:meta_artifacts/dataforce\.studio~c~~c~experiment_snapshot~c~v[12]~~et~~[^/]+/)?"
    r"exp\.db(?:\.zip)?"
)


class Artifact:
    def __init__(self, source: Source, kind: str | None = None) -> None:
        self.path: Path = Path(
            source.path if isinstance(source, DiskReference) else source
        ).expanduser()
        self.size: int = self.path.stat().st_size
        self.index: dict[str, tarfile.TarInfo] = {}
        with tarfile.open(self.path, "r:") as archive:
            for member in archive:
                if not member.isfile():
                    continue
                if member.name in self.index or member.size < 0:
                    raise ValueError(f"Duplicate or invalid member {member.name!r}")
                self.index[member.name] = member
        self.manifest: Row = json.loads(self.read("manifest.json"))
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

    @contextmanager
    def open_member(self, name: str) -> Generator[IO[bytes]]:
        if name not in self.index:
            raise ValueError(f"Artifact member {name!r} not found")
        with tarfile.open(self.path, "r:") as archive:
            stream = archive.extractfile(self.index[name])
            if stream is None:
                raise ValueError(f"Cannot read artifact member {name!r}")
            with stream:
                yield stream

    def read(self, name: str) -> bytes:
        with self.open_member(name) as stream:
            return stream.read()

    def attachment(self, name: str) -> bytes | None:
        prefix, separator, _ = self.snapshot().rpartition("/")
        # Older attachment indexes point at tar headers instead of file data.
        # Both tar streams are seekable, so unrelated files are skipped.
        with (
            self.open_member(f"{prefix}{separator}attachments.tar") as stream,
            tarfile.open(fileobj=stream, mode="r:") as nested,
        ):
            for item in nested:
                if item.name == f"attachments/{name}" and item.isfile():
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
    return {k: bounded(v, limit) for k, v in Artifact(source).manifest.items()}


def members(source: Source, *, limit: int = DEFAULT_LIMIT) -> Page:
    return page(
        [
            {"name": name, "size": member.size}
            for name, member in Artifact(source).index.items()
        ],
        limit,
    )


def metadata(source: Source, *, limit: int = DEFAULT_LIMIT) -> Page:
    artifact = Artifact(source, "model")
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
    artifact = Artifact(source, "model")
    for name in artifact.index:
        if name == "card.zip" or re.fullmatch(
            r"meta_artifacts/[^/]+/model_card\.zip", name
        ):
            return content(artifact.unzip(name, "index.html"))
    raise ValueError("No model card in artifact")


def files(source: Source, *, limit: int = DEFAULT_LIMIT) -> Page:
    artifact = Artifact(source, "skill")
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
    artifact = Artifact(source, "skill")
    return content(artifact.read(SKILL_PREFIX + check_skill_path(name)))


def preview(
    source: Source, chunk: str | None = None, *, limit: int = DEFAULT_LIMIT
) -> Page:
    """Read the first rows of a dataset member, defaulting to its first chunk."""
    check_limit(limit)
    artifact = Artifact(source, "dataset")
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
        chunk = next(iter(formats), None)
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
