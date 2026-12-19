import json
from pathlib import Path
from typing import Any

import pytest

from handlers.model_handler import REFERENCE_PROFILE_TAG, ModelHandler, read_reference_profile


def _write_entry(
    artifact: Path,
    meta_file: str,
    entry_id: str,
    profile: dict[str, Any] | None,
    tags: list[str] | None = None,
) -> None:
    entry = {
        "id": entry_id,
        "producer": "luml.ai",
        "producer_version": "1",
        "producer_tags": [REFERENCE_PROFILE_TAG] if tags is None else tags,
        "payload": {},
    }
    (artifact / meta_file).write_text(json.dumps([entry]))
    if profile is not None:
        entry_dir = artifact / "meta_artifacts" / entry_id
        entry_dir.mkdir(parents=True)
        (entry_dir / "reference_profile.json").write_text(json.dumps(profile))


def _artifact(tmp_path: Path) -> Path:
    (tmp_path / "meta.json").write_text("[]")
    return tmp_path


def test_reads_the_profile_of_the_tagged_metadata_entry(tmp_path: Path) -> None:
    artifact = _artifact(tmp_path)
    _write_entry(artifact, "meta-a.json", "profile~~et~~1", {"task_type": "regression"})

    assert read_reference_profile(artifact) == {"task_type": "regression"}


def test_root_profile_file_is_not_a_profile(tmp_path: Path) -> None:
    artifact = _artifact(tmp_path)
    (artifact / "reference_profile.json").write_text(json.dumps({"task_type": "regression"}))

    assert read_reference_profile(artifact) == {}


def test_entry_without_the_tag_is_ignored(tmp_path: Path) -> None:
    artifact = _artifact(tmp_path)
    _write_entry(artifact, "meta-a.json", "card", {"task_type": "regression"}, tags=["x::card:v1"])

    assert read_reference_profile(artifact) == {}


def test_last_entry_in_fnnx_order_wins(tmp_path: Path) -> None:
    artifact = _artifact(tmp_path)
    _write_entry(artifact, "meta-b.json", "second", {"task_type": "classification"})
    _write_entry(artifact, "meta-a.json", "first", {"task_type": "regression"})

    assert read_reference_profile(artifact) == {"task_type": "classification"}


def test_unsafe_entry_id_and_unreadable_metadata_are_ignored(tmp_path: Path) -> None:
    artifact = _artifact(tmp_path)
    (artifact / "meta-broken.json").write_text("{not json")
    _write_entry(artifact, "meta-a.json", "..", None)

    assert read_reference_profile(artifact) == {}


def _handler(artifact: Path) -> ModelHandler:
    handler = ModelHandler.__new__(ModelHandler)
    handler.extracted_path = str(artifact)
    return handler


def test_manifest_has_patches_applied_in_name_order(tmp_path: Path) -> None:
    (tmp_path / "manifest.json").write_text(json.dumps({"producer_tags": ["a"]}))
    (tmp_path / "manifest-b.patch.json").write_text(
        json.dumps([{"op": "add", "path": "/producer_tags/-", "value": "c"}])
    )
    (tmp_path / "manifest-a.patch.json").write_text(
        json.dumps([{"op": "add", "path": "/producer_tags/-", "value": "b"}])
    )

    assert _handler(tmp_path)._get_manifest() == {"producer_tags": ["a", "b", "c"]}


def test_manifest_patch_with_a_forbidden_op_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "manifest.json").write_text(json.dumps({"producer_tags": ["a"]}))
    (tmp_path / "manifest-a.patch.json").write_text(
        json.dumps([{"op": "remove", "path": "/producer_tags/0"}])
    )

    with pytest.raises(ValueError, match="remove"):
        _handler(tmp_path)._get_manifest()
