import json
import tarfile
from pathlib import Path

import pytest
from fnnx.extras.reader import Reader

from luml.integrations.sklearn.packaging._template import SKlearnPyFunc
from luml.utils.packaging import PyfuncBuilder


def _builder() -> PyfuncBuilder:
    builder = PyfuncBuilder(SKlearnPyFunc, model_name="m")
    builder.set_producer_info(name="luml.ai", version="9.9", tags=[])
    return builder


def test_metadata_is_written_by_the_builder(tmp_path: Path) -> None:
    builder = _builder()
    first = builder.add_metadata("luml.ai::a:v1", {"x": 1}, files={"a.json": "{}"})
    second = builder.add_metadata("luml.ai::b:v1", {})
    path = tmp_path / "model.luml"
    builder.save(str(path))

    with tarfile.open(path) as archive:
        names = archive.getnames()
        meta_file = archive.extractfile("meta.json")
        assert meta_file is not None
        meta = json.load(meta_file)
    entries = Reader(str(path)).metadata

    assert [entry.id for entry in entries] == [first, second]
    assert entries[0].producer_tags == ["luml.ai::a:v1"]
    assert entries[0].payload == {"x": 1}
    assert {entry.producer for entry in entries} == {"luml.ai"}
    assert {entry.producer_version for entry in entries} == {"9.9"}
    assert first.startswith("luml.ai~c~~c~a~c~v1~~et~~")
    assert f"meta_artifacts/{first}/a.json" in names
    assert names.count("meta.json") == 1
    assert len(meta) == 2


def test_builder_without_metadata_writes_empty_meta(tmp_path: Path) -> None:
    path = tmp_path / "model.luml"
    _builder().save(str(path))

    assert Reader(str(path)).metadata == []


def test_custom_meta_callback_is_not_overwritten() -> None:
    builder = PyfuncBuilder(
        SKlearnPyFunc, model_name="m", create_meta_callback=lambda file: None
    )

    with pytest.raises(ValueError, match="custom metadata callback"):
        builder.add_metadata("luml.ai::a:v1", {})
