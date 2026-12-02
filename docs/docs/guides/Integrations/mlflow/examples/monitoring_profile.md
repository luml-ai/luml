---
title: monitoring_profile.py
sidebar_position: 6
description: "Adding a reference profile to a logged model, so its deployment shows drift and data quality"
---

Monitoring profile: make a model logged through MLflow ready for monitoring.

A deployed tabular model shows drift and data quality in LUML only when its
artifact holds a reference profile built from the training data. A model the
plugin converts from MLflow has none, so the profile is added to the stored
model before the run is uploaded:

1. turn the automatic upload off, so the run waits for the profile;
2. train and log the model as usual, with an input example that gives it its
   column names;
3. add the profile to the model in the local store;
4. upload the run.

Three things make the profile match the model: the training frame has the
column names of the logged signature, `predict` is passed as it is, without
casting or reshaping its result, and the two tags mark the model as a tabular
model with monitoring.

```python
import os

# Set before the first MLflow call: the plugin reads its settings on first use
os.environ["LUML_MLFLOW_AUTOSYNC"] = "0"

from pathlib import Path  # noqa: E402

import luml_mlflow  # noqa: E402
import mlflow  # noqa: E402
import mlflow.sklearn  # noqa: E402
import pandas as pd  # noqa: E402
from luml.experiments.tracker import ExperimentTracker  # noqa: E402
from luml.utils.packaging import (  # noqa: E402
    TABULAR_MONITORING_TAG,
    add_reference_profile,
)
from sklearn.datasets import load_breast_cancer  # noqa: E402
from sklearn.ensemble import RandomForestClassifier  # noqa: E402
from sklearn.model_selection import train_test_split  # noqa: E402

TRACKING_URI = "luml://My organization/Research"
EXPERIMENT = "breast_cancer_monitored"


def train() -> tuple[str, RandomForestClassifier, pd.DataFrame]:
    data = load_breast_cancer(as_frame=True)
    x_train, _, y_train, _ = train_test_split(
        data.data, data.target, test_size=0.25, random_state=0
    )

    mlflow.set_tracking_uri(TRACKING_URI)
    mlflow.set_experiment(EXPERIMENT)

    with mlflow.start_run(run_name="random_forest") as run:
        model = RandomForestClassifier(random_state=0).fit(x_train, y_train)
        mlflow.log_metric("train_accuracy", model.score(x_train, y_train))
        mlflow.sklearn.log_model(model, name="classifier", input_example=x_train.head())

    return run.info.run_id, model, x_train


def add_profile(run_id: str, model: RandomForestClassifier, x: pd.DataFrame) -> None:
    # The store the plugin writes to. The tracker needs the path written out
    # in full. An MLflow run id is also its LUML experiment id
    store = Path(
        os.environ.get("LUML_BACKEND_STORE_URI", "~/.luml/experiments")
    ).expanduser()
    tracker = ExperimentTracker(f"sqlite://{store}")
    (logged,) = tracker.get_models(run_id)

    add_reference_profile(
        str(store / logged.path),
        x,
        "classification",  # or "regression"
        model.predict,
        predict_proba=model.predict_proba,  # classification only
        output_names=["predictions"],
        class_names=["malignant", "benign"],
        additional_producer_tags=[
            TABULAR_MONITORING_TAG,
            "luml.ai::kind_tabular:v1",
        ],
    )


if __name__ == "__main__":
    run_id, model, x_train = train()
    add_profile(run_id, model, x_train)

    result = luml_mlflow.sync(run_id)
    if result.error:
        print(f"upload failed: {result.error.strip()}")
    elif result.skipped_reason:
        print(f"not uploaded: {result.skipped_reason}")
    else:
        print(f"{result.status}: {result.artifact_urls}")
```
