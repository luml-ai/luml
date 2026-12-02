---
title: quickstart.py
sidebar_position: 1
description: "Logging a scikit-learn run with parameters, metrics, a model and a file, and uploading it to an orbit when the run finishes"
---

Quickstart: log a scikit-learn run with MLflow and upload it to a LUML orbit.

The script is plain MLflow code. The only LUML-specific line is the tracking
URI, which names the organization and the orbit the run is uploaded to.

When the `with` block ends, the run is uploaded to a collection named after
the MLflow experiment. A run that logged one model becomes a LUML model with
the run's parameters and metrics embedded in it, and the file logged with
`log_artifact` becomes an attachment. The upload is best-effort: a failure
is recorded on the run and the script carries on, so the last lines print
what happened.

Set `LUML_API_KEY` before running. Without a key the run stays in the local
store, and `luml-mlflow sync --run <run_id>` uploads it later.

```python
import tempfile
from pathlib import Path

import luml_mlflow
import mlflow
import mlflow.sklearn
from sklearn.datasets import load_breast_cancer
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, f1_score
from sklearn.model_selection import train_test_split

# Organization and orbit, by name or id. Names are written as they are, spaces
# included
TRACKING_URI = "luml://My organization/Research"
EXPERIMENT = "breast_cancer"

PARAMS = {"n_estimators": 200, "max_depth": 6, "random_state": 0}


def train() -> str:
    data = load_breast_cancer(as_frame=True)
    x_train, x_test, y_train, y_test = train_test_split(
        data.data, data.target, test_size=0.25, random_state=0
    )

    mlflow.set_tracking_uri(TRACKING_URI)
    # The plugin has no default experiment: name one before the first run
    mlflow.set_experiment(EXPERIMENT)

    with mlflow.start_run(run_name="random_forest") as run:
        mlflow.log_params(PARAMS)

        model = RandomForestClassifier(**PARAMS).fit(x_train, y_train)
        predictions = model.predict(x_test)
        mlflow.log_metric("accuracy", accuracy_score(y_test, predictions))
        mlflow.log_metric("f1", f1_score(y_test, predictions))

        # The input example gives the LUML model its column names
        mlflow.sklearn.log_model(model, name="classifier", input_example=x_test.head())

        # Any other file of the run becomes an attachment
        with tempfile.TemporaryDirectory() as folder:
            report = Path(folder) / "features.txt"
            report.write_text("\n".join(data.feature_names))
            mlflow.log_artifact(str(report))

    return run.info.run_id


if __name__ == "__main__":
    run_id = train()

    # An MLflow run id is also the id of its LUML experiment
    result = luml_mlflow.status(run_id)
    print(f"run {run_id}: {result.status}")
    for url in result.artifact_urls:
        print(f"  {url}")
    if result.error:
        print(f"  upload failed: {result.error}")
```
