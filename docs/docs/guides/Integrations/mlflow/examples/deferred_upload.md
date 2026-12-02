---
title: deferred_upload.py
sidebar_position: 3
description: "Turning the automatic upload off, picking the best run and uploading it from Python with `sync`, `sync_experiment` and `status`"
---

Deferred upload: decide in code which runs go to LUML.

By default every run is uploaded when it finishes. With
`LUML_MLFLOW_AUTOSYNC=0` runs wait in the local store, and the script
uploads them itself with the three functions of `luml_mlflow`:

* `status(run_id)` reads the upload state of a run without uploading;
* `sync(run_id)` uploads one run;
* `sync_experiment(name)` uploads every waiting run of an MLflow experiment.

Each returns a `SyncResult`, and none of them raises when LUML refuses the
upload: the reason is in `error` or `skipped_reason`. The same functions
serve a run whose automatic upload failed, for example because the network
was down when training ended.

The command line does the same without code: `luml-mlflow sync --run <id>`,
`luml-mlflow sync --experiment <name>`, `luml-mlflow status --run <id>`.

```python
import os

# The plugin reads its settings on first use, so set them before the first
# MLflow call. In a job the variable usually comes from the environment
os.environ["LUML_MLFLOW_AUTOSYNC"] = "0"

import luml_mlflow  # noqa: E402
import mlflow  # noqa: E402
import mlflow.sklearn  # noqa: E402
from luml_mlflow import SyncResult  # noqa: E402
from sklearn.datasets import load_breast_cancer  # noqa: E402
from sklearn.ensemble import GradientBoostingClassifier  # noqa: E402
from sklearn.model_selection import train_test_split  # noqa: E402

TRACKING_URI = "luml://My organization/Research"
EXPERIMENT = "breast_cancer_sweep"

LEARNING_RATES = [0.01, 0.1, 0.3]


def train_sweep() -> None:
    data = load_breast_cancer(as_frame=True)
    x_train, x_test, y_train, y_test = train_test_split(
        data.data, data.target, test_size=0.25, random_state=0
    )

    mlflow.set_tracking_uri(TRACKING_URI)
    mlflow.set_experiment(EXPERIMENT)

    for learning_rate in LEARNING_RATES:
        with mlflow.start_run(run_name=f"gbm_lr{learning_rate}"):
            mlflow.log_param("learning_rate", learning_rate)
            model = GradientBoostingClassifier(
                learning_rate=learning_rate, random_state=0
            ).fit(x_train, y_train)
            mlflow.log_metric("accuracy", model.score(x_test, y_test))
            mlflow.sklearn.log_model(
                model, name="classifier", input_example=x_test.head()
            )


def report(result: SyncResult) -> None:
    if result.skipped_reason:
        print(f"{result.run_id}: skipped ({result.skipped_reason})")
    elif result.error:
        print(f"{result.run_id}: failed ({result.error.strip()})")
    else:
        print(f"{result.run_id}: {result.status} -> {result.artifact_urls}")


def upload_best() -> str:
    (best,) = mlflow.search_runs(
        experiment_names=[EXPERIMENT],
        order_by=["metrics.accuracy DESC"],
        max_results=1,
        output_format="list",
    )
    print(f"best run: {best.info.run_name}")

    # Nothing has been uploaded so far
    print(f"before: {luml_mlflow.status(best.info.run_id).status}")

    report(luml_mlflow.sync(best.info.run_id))
    return best.info.run_id


def upload_the_rest(already_uploaded: str) -> None:
    # Runs that are already uploaded are skipped, so the best run is not sent
    # twice. ``force=True`` would upload it again
    for result in luml_mlflow.sync_experiment(EXPERIMENT):
        if result.run_id != already_uploaded:
            report(result)


def retry_failed() -> None:
    runs = mlflow.search_runs(experiment_names=[EXPERIMENT], output_format="list")
    for run in runs:
        if luml_mlflow.status(run.info.run_id).status == "failed":
            report(luml_mlflow.sync(run.info.run_id))


if __name__ == "__main__":
    train_sweep()
    best_run_id = upload_best()
    upload_the_rest(best_run_id)
    retry_failed()
```
