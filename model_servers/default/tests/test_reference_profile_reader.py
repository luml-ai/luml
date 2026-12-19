import json
from pathlib import Path
from typing import Any

from handlers.model_handler import REFERENCE_PROFILE_TAG, read_reference_profile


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
