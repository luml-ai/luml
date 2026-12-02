---
title: migration_check.py
sidebar_position: 5
description: "Finding the MLflow calls of an existing project that LUML does not keep, before relying on them"
---

Migration check: find the MLflow calls of a project that LUML does not keep.

The plugin moves existing MLflow logging to LUML, but it is not a complete
MLflow backend. Calls that have no place in LUML log a warning and carry on,
which is easy to miss in the output of a long training job.

`LUML_MLFLOW_ON_UNSUPPORTED=raise` turns each of those warnings into an
`MlflowException`. Run a project once with it against `luml://local`, and
every call the plugin would drop stops the script with a message that names
it. Two cases stop the script in either mode: the model registry, and a run
started before `mlflow.set_experiment`.

The script goes through the calls a typical project makes and prints what
happens to each one, with what to use instead.

```python
import os

# Set before the first MLflow call: the plugin reads its settings on first use
os.environ["LUML_MLFLOW_ON_UNSUPPORTED"] = "raise"

from collections.abc import Callable  # noqa: E402

import mlflow  # noqa: E402
import mlflow.sklearn  # noqa: E402
from mlflow.exceptions import MlflowException  # noqa: E402
from sklearn.datasets import load_breast_cancer  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402

TRACKING_URI = "luml://local"
EXPERIMENT = "migration_check"


def check(what: str, call: Callable[[], object], instead: str) -> None:
    try:
        call()
    except MlflowException as error:
        print(f"NOT KEPT  {what}\n          {error.message}\n          -> {instead}")
    else:
        print(f"kept      {what}")


def check_default_experiment() -> None:
    def start_run_without_experiment() -> None:
        with mlflow.start_run():
            pass

    check(
        "start_run before set_experiment",
        start_run_without_experiment,
        "call mlflow.set_experiment(...) first",
    )


def check_calls_inside_a_run() -> None:
    data = load_breast_cancer(as_frame=True)
    model = LogisticRegression(max_iter=5000).fit(data.data, data.target)
    dataset = mlflow.data.from_pandas(data.data.head(), name="breast_cancer")

    mlflow.set_experiment(EXPERIMENT)
    with mlflow.start_run(run_name="check") as run:
        check("log_param", lambda: mlflow.log_param("C", 1.0), "")
        check("log_metric", lambda: mlflow.log_metric("accuracy", 0.95), "")
        check(
            "log_model",
            lambda: mlflow.sklearn.log_model(
                model, name="classifier", input_example=data.data.head()
            ),
            "",
        )
        check(
            "tag with a value",
            lambda: mlflow.set_tag("team", "growth"),
            "",
        )
        check(
            "log_input (dataset)",
            lambda: mlflow.log_input(dataset),
            "save the dataset with the SDK's save_tabular_dataset",
        )
        check(
            "tag in the luml.* namespace",
            lambda: mlflow.set_tag("luml.owner", "me"),
            "use another prefix; the plugin reserves this one",
        )
        check(
            "log_model(registered_model_name=...)",
            lambda: mlflow.sklearn.log_model(
                model, name="registered", registered_model_name="churn"
            ),
            "remove the argument; version the uploaded model in a LUML track",
        )
        check(
            "register_model",
            lambda: mlflow.register_model(
                f"runs:/{run.info.run_id}/classifier", "churn"
            ),
            "remove the call; version the uploaded model in a LUML track",
        )


if __name__ == "__main__":
    mlflow.set_tracking_uri(TRACKING_URI)
    check_default_experiment()
    check_calls_inside_a_run()
```
