import io
import json
import tarfile
from pathlib import Path

import pytest

from luml.artifacts._base import DiskReference, append_members


def _artifact(tmp_path: Path) -> Path:
    path = tmp_path / "artifact.luml"
    manifest = json.dumps({"producer_tags": ["a"]}).encode()
    with tarfile.open(path, "w") as tar:
        info = tarfile.TarInfo("manifest.json")
        info.size = len(manifest)
        tar.addfile(info, io.BytesIO(manifest))
    return path


def _patch(tag: str) -> bytes:
    return json.dumps(
        [{"op": "add", "path": "/producer_tags/-", "value": tag}]
    ).encode()


def test_manifest_patches_apply_in_filename_order(tmp_path: Path) -> None:
    path = _artifact(tmp_path)
    append_members(
        str(path),
        {"manifest-b.patch.json": _patch("c"), "manifest-a.patch.json": _patch("b")},
    )

    assert DiskReference(str(path)).get_manifest() == {"producer_tags": ["a", "b", "c"]}


def test_manifest_patch_with_a_forbidden_op_is_rejected(tmp_path: Path) -> None:
    path = _artifact(tmp_path)
    remove = json.dumps([{"op": "remove", "path": "/producer_tags/0"}]).encode()
    append_members(str(path), {"manifest-a.patch.json": remove})

    with pytest.raises(ValueError, match="remove"):
        DiskReference(str(path)).get_manifest()
