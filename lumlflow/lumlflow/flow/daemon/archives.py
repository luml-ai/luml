"""Describe workspace LUML packages without unpacking their payloads."""

import json
import os
import tarfile
from collections import defaultdict
from pathlib import Path
from typing import Any, Self

from luml.artifacts._base import MANIFEST_PATCH_PATTERN, read_effective_manifest
from luml.artifacts.dataset import HFDatasetPayload, TabularDatasetPayload
from luml.artifacts.model import ModelReference
from pydantic import (
    BaseModel,
    Field,
    FiniteFloat,
    NonNegativeInt,
    ValidationError,
    model_validator,
)

from lumlflow.file_response import file_version
from lumlflow.flow.daemon.files import os_errors, regular_file
from lumlflow.flow.errors import FlowError


class _WeightLayer(BaseModel):
    name: str
    shape: list[NonNegativeInt]
    parameters: NonNegativeInt
    mean: FiniteFloat | None
    std: FiniteFloat | None = Field(ge=0)
    min: FiniteFloat | None
    max: FiniteFloat | None
    counts: list[NonNegativeInt] = Field(min_length=1)


class _WeightsSummary(BaseModel):
    layers: list[_WeightLayer]


class _GraphNode(BaseModel):
    id: str = Field(min_length=1)
    type: str = Field(min_length=1)
    module: str | None = None
    scope: str | None = None


class _GraphEdge(BaseModel):
    source: str = Field(alias="from")
    to: str
    shape: list[NonNegativeInt] | None = None


class _ModelGraph(BaseModel):
    nodes: list[_GraphNode] = Field(min_length=1)
    edges: list[_GraphEdge]
    modules: dict[str, str] | None = None

    @model_validator(mode="after")
    def check_references(self) -> Self:
        ids = {node.id for node in self.nodes}
        if len(ids) != len(self.nodes):
            raise ValueError("Duplicate graph node ID")
        for edge in self.edges:
            if edge.source not in ids or edge.to not in ids:
                raise ValueError("Unknown graph node ID")
        return self


def luml_file(path: str) -> Path:
    file = regular_file(path)
    if file.suffix.lower() != ".luml":
        raise FlowError("Choose a .luml file")
    return file


def _json_object(
    tar: tarfile.TarFile, members: dict[str, tarfile.TarInfo], name: str
) -> dict[str, Any] | None:
    member = members.get(name)
    if member is None:
        return None
    stream = tar.extractfile(member)
    assert stream is not None  # members contains regular files only
    with stream:
        try:
            value = json.load(stream)
        except (ValueError, RecursionError):
            return None
    return value if isinstance(value, dict) else None


def _rows(count: object) -> int | None:
    return count if type(count) is int and count >= 0 else None


def _tabular_splits(payload: TabularDatasetPayload) -> list[dict[str, Any]]:
    return [
        {
            "subset": subset,
            "name": name,
            "format": info.file_format,
            "files": info.chunk_files,
            "num_rows": _rows(info.num_rows),
        }
        for subset, config in payload.subsets.items()
        for name, info in config.splits.items()
    ]


def _hf_splits(
    tar: tarfile.TarFile,
    members: dict[str, tarfile.TarInfo],
    payload: HFDatasetPayload,
) -> list[dict[str, Any]]:
    chunks: dict[str, list[str]] = defaultdict(list)
    for path in sorted(members):
        if path.endswith(".arrow"):
            chunks[path.rpartition("/")[0]].append(path)

    splits = []
    for subset, names in payload.subsets.items():
        for name in names:
            folder = f"data/{subset}/{name}"
            info = _json_object(tar, members, f"{folder}/dataset_info.json") or {}
            counts = info.get("splits")
            split_info = counts.get(name) if isinstance(counts, dict) else None
            count = (
                split_info.get("num_examples") if isinstance(split_info, dict) else None
            )
            splits.append(
                {
                    "subset": subset,
                    "name": name,
                    "format": "arrow",
                    "files": chunks[folder],
                    "num_rows": _rows(count),
                }
            )
    return splits


@os_errors()
def inspect_archive(path: Path, *, include_graph: bool = True) -> dict[str, Any]:
    result: dict[str, Any] = {"kind": "unknown", "manifest": None, "files": []}
    try:
        with path.open("rb") as handle, tarfile.open(fileobj=handle, mode="r:") as tar:
            members = {entry.name: entry for entry in tar if entry.isfile()}
            # The version the listing describes: member reads bound to it are
            # refused once another file replaces this one at the path.
            result["version"] = file_version(os.fstat(handle.fileno()))
            result["files"] = [
                {"name": name, "size": entry.size} for name, entry in members.items()
            ]
            manifest = _json_object(tar, members, "manifest.json")
            if manifest is not None and any(map(MANIFEST_PATCH_PATTERN.match, members)):
                try:
                    manifest = read_effective_manifest(tar)
                except (ValueError, LookupError, TypeError):
                    pass  # a broken patch still leaves manifest.json to show
            result["manifest"] = manifest
            kind = (manifest or {}).get("artifact_type")
            if kind == "experiment":
                result["kind"] = kind
                return result
            if manifest is not None and kind == "dataset":
                variant = manifest.get("variant")
                payload = manifest.get("payload")
                result.update(kind=kind, variant=None, splits=[])
                try:
                    if variant == "hf":
                        result["variant"] = variant
                        hf = HFDatasetPayload.model_validate(payload, strict=True)
                        result["splits"] = _hf_splits(tar, members, hf)
                    elif variant == "tabular":
                        result["variant"] = variant
                        tabular = TabularDatasetPayload.model_validate(
                            payload, strict=True
                        )
                        result["splits"] = _tabular_splits(tabular)
                except ValidationError:
                    # The manifest can still be displayed when its preview fields
                    # are incomplete or from another dataset format version.
                    pass
                return result
            # The SDK reads metadata in fnnx order without executing model code.
            try:
                metadata = ModelReference(str(path)).read().metadata
            except OSError:
                raise
            except Exception:
                return result
            result["kind"] = "model"
            # Use the latest tagged entry for each preview independently.
            entries = {
                tag: entry.id
                for entry in metadata
                if entry.id not in {"", ".", ".."} and "/" not in entry.id
                for tag in entry.producer_tags
            }
            for key, schema in (
                ("weights_summary", _WeightsSummary),
                ("model_graph", _ModelGraph),
            ):
                entry_id = entries.get(f"luml.ai::{key}:v1")
                if entry_id is None:
                    continue
                name = f"meta_artifacts/{entry_id}/{key}.json"
                try:
                    preview = schema.model_validate(
                        _json_object(tar, members, name), strict=True
                    )
                except ValidationError:
                    continue  # Keep the other preview when one entry is damaged.
                if isinstance(preview, _ModelGraph) and not include_graph:
                    result["model_graph_summary"] = {
                        "nodes": len(preview.nodes),
                        "edges": len(preview.edges),
                    }
                else:
                    result[key] = preview.model_dump(
                        by_alias=True, exclude_defaults=True
                    )
    except (tarfile.TarError, EOFError):
        return result
    return result
