import asyncio
import io
import json
import subprocess
import sys
import tarfile
import zipfile
from dataclasses import replace
from itertools import count
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import httpx2
import numpy as np
import pandas as pd
import pytest
import synth
from falcon.runtime import Runtime
from fnnx.runtime import Runtime as FnnxRuntime
from luml.utils.packaging import (
    REFERENCE_PROFILE_TAG,
    ordered_meta_files,
    read_reference_profile,
    reference_profile_member,
)

from luml_express.forecasting import ForecastingPipeline
from luml_express.tabular import TabularModel, _BEST_SEARCH
from luml_express.worker import Store, invoke


def _contents(artifact: bytes) -> tuple[list[str], dict[str, Any] | None, str]:
    with tarfile.open(fileobj=io.BytesIO(artifact)) as archive:
        files = {}
        for member in archive:
            if member.isfile():
                stream = archive.extractfile(member)
                assert stream is not None
                assert member.name not in files
                files[member.name] = stream.read()
    manifest = json.loads(files["manifest.json"])
    assert "schema" not in manifest
    tags = manifest["producer_tags"]
    assert b"pyfnx" not in files["env.json"]
    assert "reference_profile.json" not in files
    assert "reference_profile:v1" not in tags and REFERENCE_PROFILE_TAG not in tags
    entries = [
        entry
        for name in ordered_meta_files(files)
        for entry in json.loads(files[name])
        if REFERENCE_PROFILE_TAG in entry["producer_tags"]
    ]
    profile = None
    if entries:
        (entry,) = entries
        assert entry["producer"] == "luml.ai" and entry["payload"] == {}
        profile = json.loads(files[reference_profile_member(entry["id"])])
    (card,) = [
        content
        for name, content in files.items()
        if name.startswith("meta_artifacts/dataforce.studio~c~~c~model_card~c~v1~~et~~")
        and name.endswith("/model_card.zip")
    ]
    with zipfile.ZipFile(io.BytesIO(card)) as bundle:
        html = bundle.read("index.html").decode()
    assert 'data-luml-theme="auto"' in html
    assert "Model performance" in html and "Total score" in html
    assert "<svg" in html and "<script src=" not in html
    return tags, profile, html


def _worker_artifact(route: str, data: pd.DataFrame, **options: str) -> bytes:
    payload = {"data": data.to_dict(orient="list"), **options}
    result = asyncio.run(invoke(route, SimpleNamespace(to_py=lambda: payload)))
    assert result is not None and result["status"] == "success", result
    Store.delete(result["model_id"])
    return result["model"]


@pytest.mark.parametrize("classification", [True, False])
def test_tabular_artifact_matches_worker(tmp_path: Path, classification: bool) -> None:
    x = np.arange(60)
    y = np.where(x < 30, "low", "high") if classification else x * 2
    data = pd.DataFrame({"<x>": x, "code": x % 2, "y": y})
    task = "tabular_classification" if classification else "tabular_regression"
    model = TabularModel.fit(data, target="y", task=task)
    path = tmp_path / "model.luml"
    artifact = model.save(path)
    assert path.read_bytes() == artifact
    tags, profile, card = _contents(artifact)
    assert read_reference_profile(str(path)) == profile
    worker = _worker_artifact("/tabular/train", data, target="y", task=task)
    assert _contents(worker) == (tags, profile, card)

    assert "luml.ai::kind_tabular:v1" in tags
    assert "luml.ai::tabular_monitoring:v1" in tags
    assert profile is not None
    assert profile["output_summary"]["name"] == "y_pred"
    features = profile["feature_summaries"]
    assert list(features["numerical_features"]) == ["<x>"]
    assert features["categorical_features"]["code"]["categories"] == ["0", "1"]
    assert "Eval" in card and "Training" in card
    assert 'class="gauge"' in card and card.count('class="metric"') == 4
    assert "Top 2 features" in card and "&lt;x&gt;" in card and "<x>" not in card

    runtime = Runtime(str(path))
    inputs = data.drop(columns="y")
    predicted = model.predict(inputs)
    if classification:
        assert "Balanced accuracy" in card and "F1 score" in card
        assert np.array_equal(runtime.predict(inputs), predicted)
        probabilities = profile["probability_summary"]
        assert probabilities["name"] == "probabilities"
        assert probabilities["classes"] == ["high", "low"]
        proba = runtime.predict_proba(inputs)
        for i, label in enumerate(probabilities["classes"]):
            assert probabilities["per_class"][label]["mean"] == pytest.approx(
                proba[:, i].mean(), abs=1e-5
            )
        scores = profile["output_summaries"]["numerical_outputs"]["y_score"]
        assert scores["mean"] == pytest.approx(proba.max(axis=1).mean(), abs=1e-5)
    else:
        assert "Mean Squared Error" in card and "R² Score" in card
        assert np.allclose(runtime.predict(inputs), predicted, atol=1e-4)
        assert "probability_summary" not in profile


def test_integral_decimal_categories_and_labels_match_integers(tmp_path: Path) -> None:
    x = np.arange(120)
    data = pd.DataFrame({"x": x, "code": x % 2, "y": x % 2})
    decimals = data.astype({"code": float, "y": float})
    task = "tabular_classification"
    model = TabularModel.fit(decimals, target="y", task=task)
    integer_model = TabularModel.fit(data, target="y", task=task)
    path = tmp_path / "model.luml"
    assert _contents(model.save(path)) == _contents(integer_model.save())
    runtime = Runtime(str(path))
    for frame in (data, decimals):
        features = frame.drop(columns="y")
        expected = data["y"].astype(str).tolist()
        assert model.predict(features).tolist() == expected
        assert runtime.predict(features).tolist() == expected


def test_classification_card_reports_balanced_accuracy() -> None:
    x = np.arange(60)
    data = pd.DataFrame({"x": x, "code": x % 2, "y": np.where(x < 15, "low", "high")})
    model = TabularModel.fit(
        data, target="y", task="tabular_classification", preset="fast"
    )
    assert model.test_metrics["BACC"] != model.test_metrics["ACC"]
    _, _, card = _contents(model.save())
    accuracy = card.split("Balanced accuracy")[1].split("</article>")[0]
    assert f"<b>{model.test_metrics['BACC']:.4g}</b>" in accuracy


def test_forecasting_artifact_matches_worker(tmp_path: Path) -> None:
    data = pd.DataFrame({"date": synth.dates(36), "sales": synth.trend(36)})
    model = ForecastingPipeline.fit(data, date_col="date", target_col="sales")
    path = tmp_path / "model.luml"
    artifact = model.save(path)
    assert path.read_bytes() == artifact
    tags, profile, card = _contents(artifact)
    worker = _worker_artifact(
        "/forecasting/train", data, date_col="date", target_col="sales"
    )
    assert _contents(worker) == (tags, profile, card)
    assert tags == ["dataforce.studio::forecasting:v1"]
    assert profile is None
    assert card.count('class="metric"') == 4 and 'class="gauge"' not in card
    assert '<span class="tag">target</span>' in card and "<dl>" in card
    for label in (
        "Mean Absolute % Error",
        "Model configuration",
        "month",
        "Average",
        "Minimum history",
        "Known-future columns",
        "sales",
        "target",
        "Order",
        "Seasonal",
        "Trend",
        "Forecast",
        "Train",
        "Test fit",
        "Lower",
        "Upper",
    ):
        assert label in card


@pytest.mark.parametrize(
    ("module", "unrelated"),
    [
        ("tabular", "statsmodels"),
        ("forecasting", "falcon"),
        ("prompt_optimization", "pandas"),
    ],
)
def test_python_training_does_not_load_worker(module: str, unrelated: str) -> None:
    subprocess.run(
        [
            sys.executable,
            "-c",
            f"import sys, luml_express.{module}\n"
            f"assert not {{'luml_express.worker', 'optuna', "
            f"'{unrelated}'}}.intersection(sys.modules)",
        ],
        check=True,
    )


@pytest.mark.pyodide
def test_worker_matches_python(tmp_path: Path) -> None:
    script = Path(__file__).resolve().parents[3] / "tests" / "pyodide.mjs"
    subprocess.run(["node", script, tmp_path], check=True)
    prompt = FnnxRuntime(str(tmp_path / "prompt_optimization.luml"))
    with patch("httpx2.AsyncClient.post") as post:
        post.return_value = httpx2.Response(
            200,
            request=httpx2.Request("POST", "https://api.openai.com"),
            json={"choices": [{"message": {"content": '{"result":"ok"}'}}]},
        )
        reply = prompt.compute({"in": {"text": "predict"}}, {"api_key": "rotated"})
        assert reply == {"out": {"result": "ok"}}
        assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer rotated"
        assert post.call_args.kwargs["json"]["model"] == "gpt-6-luna"

    for task, target in (
        ("tabular_classification", "y"),
        ("tabular_regression", "charges"),
    ):
        data = pd.read_csv(tmp_path / f"{task}.csv")
        model = TabularModel.fit(data, target=target, task=task)
        browser = (tmp_path / f"{task}.luml").read_bytes()
        contents = _contents(browser)
        assert contents == _contents(model.save()), task
        predictions = json.loads((tmp_path / f"{task}.json").read_text())
        assert predictions == model.predict(data.drop(columns=target)).tolist()
        if task == "tabular_classification":
            _, profile, _ = contents
            assert profile is not None
            features = profile["feature_summaries"]
            assert features["numerical_features"]["x"]["missing"] == 1
            assert features["categorical_features"]["day"]["categories"] == sorted(
                data["day"].unique()
            )
            assert profile["pca_profile"]["pca"]["n_components"] == 1

    typed = TabularModel.fit(
        pd.read_csv(tmp_path / "typed.csv"),
        target="y",
        task="tabular_classification",
        preset="fast",
    )
    assert _contents((tmp_path / "typed.luml").read_bytes()) == _contents(typed.save())

    grouped = TabularModel.fit(
        pd.read_csv(tmp_path / "grouped.csv"),
        target="y",
        task="tabular_classification",
        preset="fast",
        groups=["day", "code"],
    )
    assert _contents((tmp_path / "grouped.luml").read_bytes()) == _contents(
        grouped.save()
    )

    for name in ("holdout", "identifiers"):
        model = TabularModel.fit(
            pd.read_csv(tmp_path / f"{name}.csv"),
            target="y",
            task="tabular_regression",
            groups=["site"],
        )
        assert _contents((tmp_path / f"{name}.luml").read_bytes()) == _contents(
            model.save()
        ), name

    for limit, candidates in ((5, 1), (50, 4)):
        with (
            patch(
                "luml_express.tabular._BEST_SEARCH", replace(_BEST_SEARCH, n_trials=1)
            ),
            patch("falcon.tabular.training.monotonic", return_value=0),
            patch("falcon.tabular.candidates.monotonic", side_effect=count()),
        ):
            model = TabularModel.fit(
                pd.read_csv(tmp_path / "best.csv"),
                target="y",
                task="tabular_regression",
                groups=["site"],
                preset="best",
                time_limit=limit,
            )
        assert len(model.predictor.leaderboard()) == candidates
        assert _contents((tmp_path / f"best-{limit}.luml").read_bytes()) == _contents(
            model.save()
        ), limit

    for name, target, known in (
        ("forecasting", "y", []),
        ("retail", "sales", ["marketing_spend"]),
    ):
        data = pd.read_csv(tmp_path / f"{name}.csv")
        pipeline = ForecastingPipeline.fit(
            data, "date", target, aux_cols=known, known_future_cols=known
        )
        browser = (tmp_path / f"{name}.luml").read_bytes()
        assert _contents(browser) == _contents(pipeline.save()), name


def test_performance_card_handles_missing_metrics_and_no_importances() -> None:
    from luml_express._cards import tabular_card

    card = tabular_card(
        {"R2": "R² Score"},
        {"SC_SCORE": -0.5, "R2": None},
        {"R2": float("nan")},
        [],
    ).build()
    assert "<b>-50%</b>" in card
    assert 'stroke-dasharray="0 100"' in card
    assert card.count("<b>—</b>") == 2
    assert "<aside>" not in card
