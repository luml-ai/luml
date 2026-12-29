import json
import sys
import tarfile
from pathlib import Path

import datasets
import pandas as pd
import pytest

from luml import inspect, save_hf_dataset, save_tabular_dataset
from luml.artifacts._helpers import add_bytes_to_tar
from luml.artifacts.model import ModelReference
from luml.artifacts.skill import pack_skill


def test_model_metadata_and_card_without_loading_code(tmp_path: Path) -> None:
    path = tmp_path / "model.luml"
    manifest = {"variant": "pyfunc", "producer_tags": ["tag"], "name": "regressor"}
    with tarfile.open(path, "w") as archive:
        add_bytes_to_tar(archive, "manifest.json", json.dumps(manifest).encode())
        add_bytes_to_tar(archive, "meta.json", b'[{"id":"base","payload":{"x":1}}]')
        add_bytes_to_tar(
            archive, "variant_artifacts/__pyfunc__.py", b"raise SystemExit"
        )
    model = ModelReference(str(path))
    with pytest.raises(ValueError, match="model card"):
        inspect.card(model)
    with pytest.raises(ValueError, match="snapshot"):
        inspect.metrics(model)
    model.add_model_card("<h1>Test</h1>")
    before = path.read_bytes()
    assert inspect.manifest(path) == manifest
    assert inspect.show(path) == {
        "kind": "model",
        "name": "regressor",
        "description": None,
        "size": len(before),
        "tags": ["tag"],
    }
    assert inspect.members(path, limit=1) == {
        "items": [{"name": "manifest.json", "size": len(json.dumps(manifest))}],
        "omitted": 4,
    }
    entries = inspect.metadata(model)["items"]
    assert entries[0] == {"id": "base", "payload": {"x": 1}}
    assert entries[1]["tags"] == ["dataforce.studio::model_card:v1"]
    assert inspect.card(path) == {"encoding": "utf-8", "content": "<h1>Test</h1>"}
    assert path.read_bytes() == before


def test_skill_files_are_relative_and_binary_content_is_lossless(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "skill"
    (folder / "data").mkdir(parents=True)
    text = "---\nname: reader\ndescription: Check rows\n---\nRead me"
    (folder / "SKILL.md").write_text(text)
    (folder / "data" / "sample").write_bytes(b"\xff\x00")
    (folder / "empty").write_bytes(b"")
    skill = pack_skill(folder, tmp_path / "reader.luml")
    assert inspect.show(skill)["kind"] == "skill"
    assert inspect.files(skill, limit=2) == {
        "items": [
            {"name": "SKILL.md", "size": len(text)},
            {"name": "data/sample", "size": 2},
        ],
        "omitted": 1,
    }
    assert inspect.file(skill, "SKILL.md")["content"] == text
    assert inspect.file(skill, "empty")["content"] == ""
    assert inspect.file(skill, "data/sample") == {
        "encoding": "base64",
        "content": "/wA=",
    }
    for path in ("../manifest.json", "/SKILL.md", "missing", r"data\sample"):
        with pytest.raises(ValueError, match="path|not found"):
            inspect.file(skill, path)
    with pytest.raises(ValueError, match="dataset"):
        inspect.preview(skill)


def test_preview_only_the_requested_csv_chunk(tmp_path: Path) -> None:
    csv = tmp_path / "input.csv"
    csv.write_text('name,text\nA,"two\nlines"\nB,"x,y"\nC,end\n')
    artifact = save_tabular_dataset(
        {"test": csv},
        file_format="csv",
        description="three rows",
        output_path=str(tmp_path / "data.tar"),
    )
    assert inspect.show(artifact)["description"] == "three rows"
    assert inspect.manifest(artifact)["variant"] == "tabular"
    assert inspect.preview(artifact, "data/default/test/chunk_000.csv", limit=1) == {
        "items": [{"name": "A", "text": "two\nlines"}],
        "omitted": 2,
    }
    with pytest.raises(ValueError, match="chunk"):
        inspect.preview(artifact, "manifest.json")


def test_parquet_chunk_selection_and_optional_dependency(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    artifact = save_tabular_dataset(
        pd.DataFrame({"n": [2, 4, 6]}),
        chunk_size=2,
        output_path=str(tmp_path / "data.luml"),
    )
    assert inspect.preview(artifact, limit=1) == {"items": [{"n": 2}], "omitted": 1}
    assert inspect.preview(artifact, "data/default/train/chunk_001.parquet") == {
        "items": [{"n": 6}],
        "omitted": 0,
    }
    monkeypatch.setitem(sys.modules, "pyarrow.parquet", None)
    with pytest.raises(ImportError, match=r"luml-sdk\[datasets\]"):
        inspect.preview(artifact)


def test_huggingface_arrow_chunk(tmp_path: Path) -> None:
    artifact = save_hf_dataset(
        datasets.Dataset.from_dict({"x": [0, 1, 2]}),
        output_path=str(tmp_path / "data.luml"),
    )
    assert inspect.preview(artifact, limit=2) == {
        "items": [{"x": 0}, {"x": 1}],
        "omitted": 1,
    }


def test_invalid_manifest_and_non_regular_members(tmp_path: Path) -> None:
    path = tmp_path / "bad.luml"
    with tarfile.open(path, "w") as archive:
        add_bytes_to_tar(archive, "manifest.json", b'{"artifact_type":"other"}')
    with pytest.raises(ValueError, match="kind"):
        inspect.show(path)
    with tarfile.open(path, "w") as archive:
        add_bytes_to_tar(archive, "manifest.json", b'{"artifact_type":"skill"}')
        link = tarfile.TarInfo("skill/link")
        link.type = tarfile.SYMTYPE
        link.linkname = "../manifest.json"
        archive.addfile(link)
    assert inspect.files(path)["items"] == []
    with pytest.raises(ValueError, match="not found"):
        inspect.file(path, "link")


def test_preview_does_not_read_an_unselected_chunk(tmp_path: Path) -> None:
    first = tmp_path / "first.csv"
    first.write_bytes(b"\xff")
    second = tmp_path / "second.csv"
    second.write_text("correct\nrow\n")
    artifact = save_tabular_dataset(
        {"train": first, "test": second},
        file_format="csv",
        output_path=str(tmp_path / "data.luml"),
    )
    assert inspect.preview(artifact, "data/default/test/chunk_000.csv")["items"] == [
        {"correct": "row"}
    ]
    with pytest.raises(UnicodeDecodeError):
        inspect.preview(artifact)


def test_duplicate_members_are_ambiguous(tmp_path: Path) -> None:
    path = tmp_path / "ambiguous.tar"
    with tarfile.open(path, "w") as archive:
        for kind in ("dataset", "experiment"):
            data = json.dumps({"artifact_type": kind}).encode()
            add_bytes_to_tar(archive, "manifest.json", data)
    with pytest.raises(ValueError, match="Duplicate"):
        inspect.show(path)
