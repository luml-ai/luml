---
title: local_runs.py
sidebar_position: 2
description: "Trying the plugin without an account: runs kept in the local store, compared with `mlflow.search_runs` and opened in Flow"
---

Local runs: try the plugin without a LUML account.

`luml://local` keeps every run on disk and never uploads it, so no API key
is needed. The runs go to the store that Flow reads, `~/.luml/experiments`
by default (`LUML_BACKEND_STORE_URI` changes the path), so they are opened
with `lumlflow ui` once `pip install lumlflow` has installed Flow.

The script trains three candidates, then compares them with the usual
`mlflow.search_runs`: reading runs back works through the plugin as well.

A local run cannot be uploaded later with `luml-mlflow sync`, because it has
no orbit to go to. Upload it from Flow, or log to an orbit with the automatic
upload turned off, as `deferred_upload.py` does.

```python
import mlflow
import mlflow.sklearn
from sklearn.datasets import load_breast_cancer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import cross_val_score

TRACKING_URI = "luml://local"
EXPERIMENT = "breast_cancer_local"

# Regularization strengths to compare
CANDIDATES = [0.01, 0.1, 1.0]


def train_candidates() -> None:
    data = load_breast_cancer(as_frame=True)

    mlflow.set_tracking_uri(TRACKING_URI)
    mlflow.set_experiment(EXPERIMENT)

    for strength in CANDIDATES:
        with mlflow.start_run(run_name=f"logreg_c{strength}"):
            mlflow.log_param("C", strength)

            model = LogisticRegression(C=strength, max_iter=5000)
            scores = cross_val_score(model, data.data, data.target, cv=5)

            # One metric value per fold: Flow draws them as a chart
            for fold, score in enumerate(scores):
                mlflow.log_metric("fold_accuracy", score, step=fold)
            mlflow.log_metric("accuracy", scores.mean())

            # A tag with the value "true" becomes a tag of the LUML experiment
            if strength == CANDIDATES[-1]:
                mlflow.set_tag("baseline", "true")


def compare() -> None:
    runs = mlflow.search_runs(
        experiment_names=[EXPERIMENT],
        order_by=["metrics.accuracy DESC"],
        output_format="list",
    )
    for run in runs:
        accuracy = run.data.metrics["accuracy"]
        print(f"{run.info.run_name}: accuracy {accuracy:.4f} ({run.info.run_id})")


if __name__ == "__main__":
    train_candidates()
    compare()
```
