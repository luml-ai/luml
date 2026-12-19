import io
import json
import tarfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from luml_express.tabular import TabularModel
from luml_express.worker import Store, tabular_train


def test_multiclass_profile_uses_falcon_schema_and_label_order() -> None:
    x = np.arange(90)
    labels = np.array(["zebra", "ant", "fox"])
    data = pd.DataFrame(
        {"x": x, "label": labels[x % 3], "category": x % 3, "value": x**2},
        dtype=object,
    )
    data.loc[0, "label"] = None
    model = TabularModel.fit(data, target="label", task="tabular_classification")
    with tarfile.open(fileobj=io.BytesIO(model.save())) as archive:
        manifest = archive.extractfile("manifest.json")
        profile = archive.extractfile("reference_profile.json")
        assert manifest is not None and profile is not None
        schema = json.load(manifest)["schema"]
        reference = json.load(profile)

    assert schema["target"] == {"name": "label", "kind": "classification"}
    features = reference["feature_summaries"]
    assert features["categorical_features"]["category"]["position"] == 2
    assert list(features["numerical_features"]) == ["x", "value"]
    assert reference["pca_profile"]["pca"]["feature_names"] == ["x", "value"]
    for summary in features["numerical_features"].values():
        assert sum(summary["frequencies"]) == 89
        assert sum(summary["probabilities"]) == pytest.approx(1.0)
    probabilities = reference["probability_summary"]
    assert probabilities["classes"] == ["ant", "fox", "zebra"]
    assert "positive_class" not in probabilities
    expected = model.predictor.predict_proba(data.iloc[1:]).mean(axis=0)
    for i, label in enumerate(probabilities["classes"]):
        summary = probabilities["per_class"][label]
        assert summary["count"] == 89
        assert summary["mean"] == pytest.approx(expected[i], abs=1e-6)


def test_missing_target_does_not_store_a_model() -> None:
    before = Store._store.copy()
    with pytest.raises(ValueError, match="missing target"):
        tabular_train("tabular_regression", {"x": [1, 2]}, "missing")
    assert Store._store == before


def test_ambiguous_feature_names_are_rejected() -> None:
    data = pd.DataFrame([[1, 2, 3]], columns=["x", "x", "y"])
    with pytest.raises(ValueError, match="unique"):
        TabularModel.fit(data, "y", "tabular_regression")


def test_failed_export_preserves_existing_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = pd.DataFrame({"x": range(60), "target": range(60)})
    model = TabularModel.fit(data, "target", "tabular_regression")
    path = tmp_path / "existing.luml"
    path.write_bytes(b"previous artifact")
    write_bytes = Path.write_bytes

    def fail_write(self: Path, content: bytes) -> int:
        if self.suffix == ".luml":
            write_bytes(self, content[:16])
            raise OSError("disk full")
        return write_bytes(self, content)

    monkeypatch.setattr(Path, "write_bytes", fail_write)
    with pytest.raises(OSError, match="disk full"):
        model.save(path)
    assert path.read_bytes() == b"previous artifact"
