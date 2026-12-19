import io
import json
import tarfile
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fnnx.extras.reader import Reader
from numpy.typing import NDArray
from sklearn.linear_model import LinearRegression

from luml.artifacts.model import ModelReference
from luml.integrations.sklearn import save_sklearn
from luml.utils.packaging import (
    REFERENCE_PROFILE_TAG,
    TABULAR_MONITORING_TAG,
    read_reference_profile,
)

LLM_KIND_TAG = "luml.ai::kind_llm:v1"
TABULAR_KIND_TAG = "luml.ai::kind_tabular:v1"


def _save_model(
    tmp_path: Path,
    *,
    extra_tags: list[str] | None = None,
) -> tuple[ModelReference, NDArray[np.float64]]:
    rng = np.random.default_rng(12)
    features = rng.normal(size=(80, 3))
    target = features[:, 0] * 2.0 - features[:, 1]
    estimator = LinearRegression().fit(features, target)
    reference = save_sklearn(
        estimator,
        features,
        path=str(tmp_path / "model.luml"),
        manifest_extra_producer_tags=extra_tags,
    )
    return reference, features


def _replace_producer_tags(path: Path, tags: list[str]) -> None:
    source = io.BytesIO(path.read_bytes())
    output = io.BytesIO()

    with (
        tarfile.open(fileobj=source, mode="r") as src,
        tarfile.open(fileobj=output, mode="w") as dst,
    ):
        for member in src.getmembers():
            content = None
            if member.isreg():
                extracted = src.extractfile(member)
                assert extracted is not None
                content = extracted.read()
            if member.name == "manifest.json":
                assert content is not None
                manifest = json.loads(content)
                manifest["producer_tags"] = tags
                content = json.dumps(manifest).encode("utf-8")
                member.size = len(content)
            dst.addfile(member, io.BytesIO(content) if content is not None else None)

    path.write_bytes(output.getvalue())


def _archive_state(
    path: Path,
) -> tuple[list[str], list[str], dict[str, Any]]:
    with tarfile.open(path, "r") as archive:
        names = archive.getnames()
        manifest_file = archive.extractfile("manifest.json")
        assert manifest_file is not None
        manifest = json.load(manifest_file)
    profile = read_reference_profile(str(path))
    assert profile is not None
    return names, manifest["producer_tags"], profile


def _profile_entry_count(path: Path) -> int:
    return sum(
        REFERENCE_PROFILE_TAG in entry.producer_tags
        for entry in Reader(str(path)).metadata
    )


def _profile_file_count(names: list[str]) -> int:
    return sum(name.endswith("/reference_profile.json") for name in names)


def test_add_reference_profile_embeds_and_replaces_profile(tmp_path: Path) -> None:
    reference, features = _save_model(tmp_path)
    path = Path(reference.path)
    manifest = reference.get_manifest()
    tags_without_kind = [
        tag for tag in manifest["producer_tags"] if tag != TABULAR_KIND_TAG
    ]
    _replace_producer_tags(path, tags_without_kind)

    first_profile = reference.add_reference_profile(features)
    first_names, first_tags, embedded_first = _archive_state(path)

    assert embedded_first == first_profile
    assert _profile_entry_count(path) == 1
    assert _profile_file_count(first_names) == 1
    assert first_tags.count(TABULAR_KIND_TAG) == 1
    assert first_tags.count(TABULAR_MONITORING_TAG) == 1
    assert reference.validate()

    second_profile = reference.add_reference_profile(features + 5.0)
    second_names, second_tags, embedded_second = _archive_state(path)

    assert embedded_second == second_profile
    assert embedded_second != embedded_first
    assert _profile_entry_count(path) == 1
    assert _profile_file_count(second_names) == 1
    assert second_tags.count(TABULAR_KIND_TAG) == 1
    assert second_tags.count(TABULAR_MONITORING_TAG) == 1
    assert reference.validate()


def _append_member(path: Path, name: str, payload: bytes) -> None:
    with tarfile.open(path, "a") as archive:
        info = tarfile.TarInfo(name=name)
        info.size = len(payload)
        archive.addfile(info, io.BytesIO(payload))


def test_add_reference_profile_keeps_other_metadata(tmp_path: Path) -> None:
    reference, features = _save_model(tmp_path)
    path = Path(reference.path)
    other_entry = json.dumps(
        [
            {
                "id": "other",
                "producer": "test",
                "producer_version": "1",
                "producer_tags": ["test::other:v1"],
                "payload": {"keep": True},
            }
        ]
    ).encode("utf-8")
    _append_member(path, "meta-other.json", other_entry)
    _append_member(path, "meta_artifacts/other/notes.txt", b"notes")

    reference.add_reference_profile(features)
    reference.add_reference_profile(features)

    assert reference.extract_file("meta-other.json") == other_entry
    assert reference.extract_file("meta_artifacts/other/notes.txt") == b"notes"
    assert json.loads(reference.extract_file("meta.json")) == []
    assert _profile_entry_count(path) == 1


def test_add_reference_profile_refuses_llm_without_changing_bundle(
    tmp_path: Path,
) -> None:
    reference, features = _save_model(tmp_path, extra_tags=[LLM_KIND_TAG])
    path = Path(reference.path)
    before = path.read_bytes()

    with pytest.raises(ValueError, match="LLM"):
        reference.add_reference_profile(features)

    assert path.read_bytes() == before
