from __future__ import annotations

import io
import json
import os
import re
import tarfile
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

from fnnx.jsonpatcher import apply_patches
from pydantic import BaseModel

MANIFEST_PATCH_PATTERN = re.compile(r"^manifest-[^/]+\.patch\.json$")


class PathSeparators(str, Enum):
    COLON = "~c~"
    SLASH = "~s~"
    ENDTAG = "~~et~~"


class _BaseFile(ABC):
    @abstractmethod
    def get_content(self) -> bytes:
        pass

    def add_to_tar(self, tar: tarfile.TarFile, name: str) -> None:
        content = self.get_content()
        info = tarfile.TarInfo(name=name)
        info.size = len(content)
        tar.addfile(info, fileobj=io.BytesIO(content))


class DiskFile(_BaseFile):
    def __init__(self, path: str | Path) -> None:
        self.path = path

    def get_content(self) -> bytes:
        with open(self.path, "rb") as f:
            return f.read()

    def add_to_tar(self, tar: tarfile.TarFile, name: str) -> None:
        """Streams the file, which can be far larger than memory."""
        with open(self.path, "rb") as f:
            info = tarfile.TarInfo(name=name)
            info.size = os.fstat(f.fileno()).st_size
            tar.addfile(info, fileobj=f)


class MemoryFile(_BaseFile):
    def __init__(self, data: bytes) -> None:
        self.data = data

    def get_content(self) -> bytes:
        return self.data


@dataclass
class FileMap:
    file: _BaseFile
    remote_path: str


class ArtifactManifest(BaseModel):
    artifact_type: str
    variant: str
    name: str | None = None
    description: str | None = None
    version: str | None = None
    producer_name: str
    producer_version: str
    producer_tags: list[str]
    payload: dict[str, Any] | BaseModel


def read_effective_manifest(tar: tarfile.TarFile) -> dict[str, Any]:
    """``manifest.json`` with every root manifest patch applied in filename order."""
    manifest_file = tar.extractfile(tar.getmember("manifest.json"))
    if manifest_file is None:
        return {}
    manifest = json.loads(manifest_file.read().decode("utf-8"))
    patch_names = sorted(
        {
            member.name
            for member in tar.getmembers()
            if member.isfile() and MANIFEST_PATCH_PATTERN.match(member.name)
        }
    )
    patches = []
    for name in patch_names:
        patch_file = tar.extractfile(tar.getmember(name))
        if patch_file is not None:
            patches.append(json.loads(patch_file.read().decode("utf-8")))
    return apply_patches(manifest, patches) if patches else manifest


def append_members(path: str, members: dict[str, bytes]) -> None:
    """Append new members at the end of an uncompressed tar, leaving the rest intact.

    On failure the archive is cut back to its original members.
    """
    end_of_members: int | None = None
    try:
        with tarfile.open(path, "a") as tar:
            end_of_members = tar.offset
            for name, payload in members.items():
                info = tarfile.TarInfo(name=name)
                info.size = len(payload)
                info.mode = 0o644
                tar.addfile(info, io.BytesIO(payload))
    except BaseException:
        if end_of_members is not None:
            _cut_archive(path, end_of_members)
        raise


def _cut_archive(path: str, end_of_members: int) -> None:
    """Drops what was appended after `end_of_members`, so the archive stays valid."""
    with open(path, "r+b") as archive:
        archive.truncate(end_of_members)
        archive.seek(end_of_members)
        archive.write(tarfile.NUL * tarfile.BLOCKSIZE * 2)


class DiskReference:
    def __init__(self, path: str) -> None:
        self.path = path

    def get_manifest(self) -> dict[str, Any]:
        with tarfile.open(self.path, "r") as tar:
            return read_effective_manifest(tar)

    def validate(self) -> bool:
        try:
            self.get_manifest()
            return True
        except Exception:
            return False

    def list_files(self) -> list[str]:
        with tarfile.open(self.path, "r") as tar:
            return [m.name for m in tar.getmembers() if m.isfile()]

    def _append_metadata(
        self,
        idx: str | None,
        tags: list[str],
        payload: dict[str, Any],
        data: list[FileMap],
        prefix: str | None = None,
    ) -> None:
        from luml import __version__ as luml_sdk_version
        from luml._constants import FNNX_PRODUCER_NAME

        idx = idx or uuid.uuid4().hex
        if prefix is not None:
            prefix = prefix.replace(":", PathSeparators.COLON.value).replace(
                "/", PathSeparators.SLASH.value
            )
        idx = idx if prefix is None else f"{prefix}{PathSeparators.ENDTAG.value}{idx}"

        body = {
            "id": idx,
            "producer": FNNX_PRODUCER_NAME,
            "producer_version": luml_sdk_version,
            "producer_tags": tags,
            "tags": tags,
            "payload": payload,
        }
        body_str = json.dumps([body]).encode("utf-8")
        uid = uuid.uuid4().hex
        artifact_path_prefix = f"meta_artifacts/{idx}/"
        end_of_members: int | None = None
        try:
            with tarfile.open(self.path, "a") as tar:
                end_of_members = tar.offset
                info = tarfile.TarInfo(name=f"meta-{uid}.json")
                info.size = len(body_str)
                tar.addfile(info, fileobj=io.BytesIO(body_str))
                for item in data:
                    item.file.add_to_tar(
                        tar, f"{artifact_path_prefix}{item.remote_path}"
                    )
        except BaseException:
            if end_of_members is not None:
                _cut_archive(self.path, end_of_members)
            raise

    def extract_file(self, name: str) -> bytes:
        with tarfile.open(self.path, "r") as tar:
            member = tar.getmember(name)
            extracted = tar.extractfile(member)
            if extracted is None:
                raise FileNotFoundError(f"Cannot read file '{name}' from archive")
            return extracted.read()
