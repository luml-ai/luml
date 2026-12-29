import io
import json
import tarfile
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np
import onnx
import optuna
import pandas as pd
import pytest
from fnnx.extras.reader import Reader
from luml.utils.packaging import REFERENCE_PROFILE_TAG, read_reference_profile

from luml_express.constants import (
    PRODUCER,
    TABULAR_CLASSIFICATION,
    TABULAR_REGRESSION,
)
from luml_express.tabular import TabularModel, _BEST_SEARCH, _TunedPortfolio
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
    tmp_path: Path, task: str, size: int, evaluation: str, preview: str
) -> None:
    classification = task == TABULAR_CLASSIFICATION
    data, target = _dataset(classification, size)
    result = tabular_train(task, data, target)

    model_id = result["model_id"]
    try:
        model = Store.get(model_id)
        assert isinstance(model, TabularModel)
        assert model.predictor.preset == "balanced"
        assert model.predictor.config.time_limit is None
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
    assert "schema" not in manifest
    assert all("::" in tag for tag in tags)
    assert REFERENCE_PROFILE_TAG not in tags
    assert f"falcon.beastbyte.ai::{task}:v1" in tags
    assert f"{PRODUCER}::{task}:v1" in tags
    operation = json.loads(members["variant_config.json"])["nodes"][0]["op_instance_id"]
    onnx.checker.check_model(members[f"ops_artifacts/{operation}/model.onnx"])

    path = tmp_path / "model.luml"
    path.write_bytes(result["model"])
    entries = Reader(str(path)).metadata
    assert len(entries) == 3
    by_tag = {tag: entry for entry in entries for tag in entry.producer_tags}
    assert REFERENCE_PROFILE_TAG in by_tag
    assert "dataforce.studio::model_card:v1" in by_tag
    metrics = by_tag[f"falcon.beastbyte.ai::{task}_metrics:v1"].payload["metrics"]
    assert metrics["performance"]["train"] == result["train_metrics"]
    assert metrics["performance"][evaluation] == result["test_metrics"]
    assert "SC_SCORE" in result["test_metrics"]
    assert (
        metrics["permutation_feature_importance_train"]["importances"]
        == result["importances"]
    )
    assert {item["feature_name"] for item in result["importances"]} == set(features)

    profile = read_reference_profile(str(path))
    assert profile is not None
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


@pytest.mark.parametrize("task", [TABULAR_CLASSIFICATION, TABULAR_REGRESSION])
def test_best_tunes_before_ensembling(task: str) -> None:
    data, target = _dataset(task == TABULAR_CLASSIFICATION, 80)
    data["site"] = [index % 4 for index in range(80)]
    study = optuna.create_study(
        direction="maximize", sampler=optuna.samplers.TPESampler(seed=42)
    )
    with (
        patch("luml_express.tabular._BEST_SEARCH", replace(_BEST_SEARCH, n_trials=2)),
        patch("optuna.create_study", return_value=study),
        patch.object(study, "optimize", wraps=study.optimize) as search,
        patch("falcon.tabular.training.monotonic", return_value=0),
    ):
        model = TabularModel.fit(
            pd.DataFrame(data),
            target,
            task,
            preset="best",
            time_limit=600,
            groups=["site"],
        )

    search.assert_called_once()
    assert search.call_args.kwargs["timeout"] == 420
    assert len(study.trials[0].intermediate_values) == 4
    assert study.trials[0].params != study.trials[1].params
    assert model.predictor.config.oof_folds == 10
    candidates = model.predictor.leaderboard()["candidate"].tolist()
    assert (
        candidates[0] == f"hpo_hist_gradient_boosting_trial_{study.best_trial.number}"
    )
    assert "linear_default" in candidates
    assert "hist_gradient_boosting_default" not in candidates
    assert "schema" not in json.loads(_artifact_members(model.save())["manifest.json"])


def test_empty_study_keeps_the_portfolio_but_search_errors_propagate() -> None:
    data = np.arange(30, dtype=float)
    source = _TunedPortfolio()
    with patch.object(optuna.Study, "optimize") as search:
        candidates = source.get_candidates(
            TABULAR_REGRESSION, X=data[:, None], y=data, time_limit=0.01
        )
        assert any(c.name == "hist_gradient_boosting_default" for c in candidates)
        search.side_effect = RuntimeError("Search failed")
        with pytest.raises(RuntimeError, match="Search failed"):
            source.get_candidates(TABULAR_REGRESSION, X=data[:, None], y=data)


def test_invalid_tabular_task_is_rejected() -> None:
    with pytest.raises(ValueError, match="Invalid task"):
        tabular_train("forecasting", {}, "target")


def test_worker_preserves_integer_headers_and_oversized_categories() -> None:
    codes = [2**53 + i % 4 for i in range(120)]
    data = {
        "2023": [i % 3 for i in range(120)],
        "2024": [str(code) for code in codes],
        "amount": list(range(120)),
        "y": [str(code) for code in codes],
    }
    result = tabular_train(
        TABULAR_CLASSIFICATION,
        data,
        "y",
        columns=["amount", "2024", "2023", "y"],
        preset="fast",
    )
    try:
        rows = result["predicted_data"]
        assert list(rows)[:3] == ["amount", "2024", "2023"]
        assert rows["2024"] == codes[:100]
        assert rows["y"] == codes[:100]
        features = {name: data[name] for name in ("amount", "2024", "2023")}
        predictions = tabular_predict(result["model_id"], features)
        assert predictions["predictions"] == data["y"]
    finally:
        deallocate(result["model_id"])


@pytest.mark.parametrize(
    ("task", "preset", "time_limit"),
    [(TABULAR_CLASSIFICATION, "fast", None), (TABULAR_REGRESSION, "best", 0.1)],
)
def test_composite_groups_survive_missing_targets_and_stay_out_of_features(
    tmp_path: Path, task: str, preset: str, time_limit: float | None
) -> None:
    data, target = _dataset(task == TABULAR_CLASSIFICATION, 80)
    data["site"] = ["a", "a|b", "a", None] * 20
    data["patient"] = ["b|c", "c", "c", "c"] * 20
    data[target][3] = None
    result = tabular_train(
        task,
        data,
        target,
        groups=["site", "patient"],
        preset=preset,
        time_limit=time_limit,
    )
    model = Store.get(result["model_id"])
    deallocate(result["model_id"])
    assert isinstance(model, TabularModel)
    assert model.predictor.preset == preset
    assert model.predictor.config.time_limit == time_limit
    _, learner, training = model.predictor._require_fitted()
    keys = list(zip(data["site"], data["patient"], strict=True))
    del keys[3]
    assert len(set(training.groups)) == len(set(keys)) == 4
    assert learner.evaluation_splits is not None
    for train, test in learner.evaluation_splits:
        assert {keys[i] for i in train}.isdisjoint(keys[i] for i in test)
    features = {"age", "bmi", "sex"}
    assert set(result["predicted_data"]) == features | {target, "<=PREDICTED=>"}
    assert {item["feature_name"] for item in model.importances} == features
    assert set(training.schema.column_names) == features
    path = tmp_path / "grouped.luml"
    path.write_bytes(result["model"])
    profile = read_reference_profile(str(path))
    assert profile is not None
    assert set(profile["feature_summaries"]["categorical_features"]) == {"sex"}


def test_holdout_respects_group_columns() -> None:
    data, target = _dataset(False, 2500)
    data["site"] = [i % 20 for i in range(2500)]
    model = TabularModel.fit(
        pd.DataFrame(data), target, TABULAR_REGRESSION, preset="fast", groups=["site"]
    )
    train, test = model.predictor._fit_indices, model.predictor._eval_indices
    assert train is not None and test is not None
    sites = np.array(data["site"])
    assert set(sites[train]).isdisjoint(sites[test])


def test_empty_groups_preserve_falcon_grouping_of_duplicate_rows() -> None:
    data = pd.DataFrame({"x": [1, 2, 3] * 20, "y": range(60)})
    model = TabularModel.fit(data, "y", TABULAR_REGRESSION, groups=[])
    _, learner, training = model.predictor._require_fitted()
    assert len(set(training.groups)) == 3
    assert learner.evaluation_splits is not None
    for train, test in learner.evaluation_splits:
        assert set(data.x.iloc[train]).isdisjoint(data.x.iloc[test])


def test_single_group_after_dropping_missing_targets_cannot_be_split() -> None:
    data = pd.DataFrame({"x": range(4), "site": [1, 1, 1, 2], "y": [2, 4, 6, None]})
    with pytest.raises(ValueError, match="two distinct groups"):
        TabularModel.fit(data, "y", TABULAR_REGRESSION, groups=["site"])


@pytest.mark.parametrize(
    ("options", "error"),
    [
        ({"preset": "unknown"}, "preset"),
        ({"preset": "best"}, "time_limit"),
        ({"preset": "best", "time_limit": 0}, "time_limit"),
        ({"preset": "best", "time_limit": -1}, "time_limit"),
        ({"preset": "best", "time_limit": float("inf")}, "time_limit"),
        ({"preset": "best", "time_limit": float("nan")}, "time_limit"),
        ({"preset": "best", "time_limit": True}, "time_limit"),
        ({"preset": "best", "time_limit": "15"}, "time_limit"),
        ({"preset": "fast", "time_limit": 10}, "time_limit"),
        ({"time_limit": 10}, "time_limit"),
        ({"groups": "age"}, "groups"),
        ({"groups": ["age", 1]}, "groups"),
        ({"groups": ["age", "age"]}, "unique"),
        ({"groups": ["unknown"]}, "unknown"),
        ({"groups": ["target"]}, "target"),
        ({"groups": ["age", "bmi", "sex"]}, "feature"),
    ],
)
def test_invalid_training_options(options: dict[str, Any], error: str) -> None:
    data, target = _dataset(False, 60)
    with pytest.raises(ValueError, match=error):
        TabularModel.fit(pd.DataFrame(data), target, TABULAR_REGRESSION, **options)
