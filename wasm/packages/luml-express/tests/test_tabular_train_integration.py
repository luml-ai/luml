import io
import json
import tarfile
from typing import Any

import numpy as np
import onnx
import pytest
from luml.utils.packaging import REFERENCE_PROFILE_FILENAME

from luml_express.constants import (
    PRODUCER,
    REFERENCE_PROFILE_TAG,
    TABULAR_CLASSIFICATION,
    TABULAR_REGRESSION,
)
from luml_express.tabular import TabularModel
from luml_express.worker import deallocate, tabular_predict, tabular_train
from luml_express.worker.store import Store


def _dataset(classification: bool, n: int) -> tuple[dict[str, list[Any]], str]:
    rng = np.random.default_rng(0)
    age = rng.integers(18, 65, size=n)
    bmi = rng.normal(30.0, 6.0, size=n)
    sex = rng.choice(["female", "male"], size=n)
    target = (age > 40).astype(int) if classification else age * 120.0 + bmi * 40.0
    return {
        "age": age.tolist(),
        "bmi": bmi.tolist(),
        "sex": sex.tolist(),
        "target": target.tolist(),
    }, "target"


def _artifact_members(model: bytes) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(model), mode="r") as tar:
        for member in tar.getmembers():
            if member.isreg():
                extracted = tar.extractfile(member)
                assert extracted is not None
                out[member.name] = extracted.read()
    return out


@pytest.mark.parametrize(
    ("task", "size", "evaluation", "preview"),
    [
        (TABULAR_REGRESSION, 80, "eval_cv", "train"),
        (TABULAR_CLASSIFICATION, 80, "eval_cv", "train"),
        (TABULAR_REGRESSION, 2500, "eval_holdout", "test"),
    ],
)
def test_tabular_training_and_export(
    task: str, size: int, evaluation: str, preview: str
) -> None:
    classification = task == TABULAR_CLASSIFICATION
    data, target = _dataset(classification, size)
    result = tabular_train(task, data, target)

    model_id = result["model_id"]
    try:
        model = Store.get(model_id)
        assert isinstance(model, TabularModel)
        assert model.predictor.preset == "fast"
        assert result["predicted_data_type"] == preview
        rows = result["predicted_data"]
        assert len(rows[target]) == min(size, 100)
        features = {key: rows[key] for key in ("age", "bmi", "sex")}
        assert (
            tabular_predict(model_id, features)["predictions"] == rows["<=PREDICTED=>"]
        )
    finally:
        deallocate(model_id)
    with pytest.raises(KeyError):
        tabular_predict(model_id, data)

    members = _artifact_members(result["model"])
    manifest = json.loads(members["manifest.json"])
    tags = manifest["producer_tags"]
    assert REFERENCE_PROFILE_TAG in tags
    assert f"falcon.beastbyte.ai::{task}:v1" in tags
    assert f"{PRODUCER}::{task}:v1" in tags
    operation = json.loads(members["variant_config.json"])["nodes"][0]["op_instance_id"]
    onnx.checker.check_model(members[f"ops_artifacts/{operation}/model.onnx"])

    metadata = json.loads(members["meta.json"])[0]
    assert f"falcon.beastbyte.ai::{task}_metrics:v1" in metadata["producer_tags"]
    metrics = metadata["payload"]["metrics"]
    assert metrics["performance"]["train"] == result["train_metrics"]
    assert metrics["performance"][evaluation] == result["test_metrics"]
    assert "SC_SCORE" in result["test_metrics"]
    assert (
        metrics["permutation_feature_importance_train"]["importances"]
        == result["importances"]
    )
    assert {item["feature_name"] for item in result["importances"]} == set(features)

    profile = json.loads(members[REFERENCE_PROFILE_FILENAME])  # plain JSON
    assert profile["profile_status"] == "ready"
    assert profile["task_type"] == (
        "classification" if classification else "regression"
    )
    assert profile["output_summary"]["type"] == (
        "categorical" if classification else "numerical"
    )
    assert set(profile["feature_summaries"]["numerical_features"]) == {"age", "bmi"}
    outputs = profile["output_summaries"]
    if classification:
        assert "categorical_outputs" in outputs
    else:
        assert "numerical_outputs" in outputs
    assert profile["pca_profile"]["pca"]["feature_names"] == ["age", "bmi"]


def test_invalid_tabular_task_is_rejected() -> None:
    with pytest.raises(ValueError, match="Invalid task"):
        tabular_train("forecasting", {}, "target")
