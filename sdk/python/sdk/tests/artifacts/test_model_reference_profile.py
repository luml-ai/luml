import io
import json
import tarfile
from pathlib import Path

import numpy as np
import pytest
from fnnx.extras.reader import Reader
from numpy.typing import NDArray
from sklearn.linear_model import LinearRegression

from luml.artifacts._base import append_members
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


def _members(path: Path) -> list[tuple[str, bytes | None]]:
    with tarfile.open(path, "r") as archive:
        return [
            (
                member.name,
                extracted.read()
                if member.isreg() and (extracted := archive.extractfile(member))
                else None,
            )
            for member in archive.getmembers()
        ]


def _profile_entry_count(path: Path) -> int:
    return sum(
        REFERENCE_PROFILE_TAG in entry.producer_tags
        for entry in Reader(str(path)).metadata
    )


def test_add_reference_profile_appends_without_rewriting(tmp_path: Path) -> None:
    reference, features = _save_model(tmp_path)
    path = Path(reference.path)
    manifest = reference.get_manifest()
    tags_without_kind = [
        tag for tag in manifest["producer_tags"] if tag != TABULAR_KIND_TAG
    ]
    _replace_producer_tags(path, tags_without_kind)
    before = _members(path)

    profile = reference.add_reference_profile(features)

    after = _members(path)
    appended = [name for name, _ in after[len(before) :]]
    assert after[: len(before)] == before
    assert len(appended) == 3
    assert {name.split("-")[0] for name in appended if "/" not in name} == {
        "meta",
        "manifest",
    }
    assert read_reference_profile(str(path)) == profile
    assert _profile_entry_count(path) == 1
    tags = reference.get_manifest()["producer_tags"]
    assert tags.count(TABULAR_KIND_TAG) == 1
    assert tags.count(TABULAR_MONITORING_TAG) == 1
    assert reference.validate()


def test_reader_finds_both_card_and_reference_profile(tmp_path: Path) -> None:
    reference, features = _save_model(tmp_path)
    reference.add_model_card("<h1>Regression</h1>")
    profile = reference.add_reference_profile(features)

    entries = Reader(reference.path).metadata
    (card,) = [
        entry
        for entry in entries
        if "dataforce.studio::model_card:v1" in entry.producer_tags
    ]
    assert card.producer == "luml.ai"
    assert f"meta_artifacts/{card.id}/model_card.zip" in reference.list_files()
    assert read_reference_profile(reference.path) == profile


def test_add_reference_profile_skips_the_patch_when_tags_are_present(
    tmp_path: Path,
) -> None:
    reference, features = _save_model(tmp_path)
    path = Path(reference.path)
    _replace_producer_tags(
        path, reference.get_manifest()["producer_tags"] + [TABULAR_MONITORING_TAG]
    )

    reference.add_reference_profile(features)

    assert not [name for name, _ in _members(path) if name.startswith("manifest-")]


def test_add_reference_profile_refuses_a_second_profile(tmp_path: Path) -> None:
    reference, features = _save_model(tmp_path)
    path = Path(reference.path)
    reference.add_reference_profile(features)
    before = path.read_bytes()

    with pytest.raises(ValueError, match="already has a reference profile"):
        reference.add_reference_profile(features + 5.0)

    assert path.read_bytes() == before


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
    append_members(
        str(path),
        {"meta-other.json": other_entry, "meta_artifacts/other/notes.txt": b"notes"},
    )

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
