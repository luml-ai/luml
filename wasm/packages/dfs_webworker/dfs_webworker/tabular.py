from typing import Any

import pandas as pd
from falcon import AutoML

from dfs_webworker.constants import (
    PRODUCER,
    REFERENCE_PROFILE_TAG,
    TABULAR_CLASSIFICATION,
    TABULAR_REGRESSION,
)
from dfs_webworker.profiling import (
    build_tabular_reference_profile,
    embed_reference_profile,
)
from dfs_webworker.store import Store
from dfs_webworker.utils import success


def tabular_train(task: str, data: dict[str, list[Any]], target: str) -> dict[str, Any]:
    supported_tasks = (TABULAR_CLASSIFICATION, TABULAR_REGRESSION)
    if task not in supported_tasks:
        raise ValueError(f"Invalid task {task}. Supported tasks are {supported_tasks}")

    model = AutoML(
        task=task,
        train_data=pd.DataFrame(data),
        target=target,
        save_model=False,
        preset="fast",
    )
    pipeline, _, training = model._require_fitted()
    feature_names = list(training.schema.column_names)
    importances = model.feature_importance()
    metrics = model._performance_metrics
    holdout = model._eval_indices
    test_metrics = metrics["eval" if holdout is not None else "eval_cv"]

    # Predictor.save omits the extra tags and feature importances used by the registry.
    serializer = pipeline.save(
        schema=training.schema,
        producer_extra_tags=[
            f"falcon.beastbyte.ai::{task}:v1",
            f"{PRODUCER}::{task}:v1",
            REFERENCE_PROFILE_TAG,
        ],
    )
    serializer.metadata_container["producer_tags"].append(
        f"falcon.beastbyte.ai::{task}_metrics:v1"
    )
    serializer.metadata_payload["metrics"] = {
        "performance": {
            "train": metrics["train"],
            "eval_holdout" if holdout is not None else "eval_cv": test_metrics,
        },
        "permutation_feature_importance_train": {"importances": importances},
    }
    profile = build_tabular_reference_profile(data, feature_names, task, model.predict)
    artifact = embed_reference_profile(serializer.serialize(), profile)

    rows = holdout[:100] if holdout is not None else slice(100)
    features = training.X[rows]
    predicted_data = {
        name: features[:, i].tolist() for i, name in enumerate(feature_names)
    }
    predicted_data[target] = training.y[rows].tolist()
    predicted_data["<=PREDICTED=>"] = model.predict(features).tolist()

    return success(
        model_id=Store.save(model),
        importances=importances,
        train_metrics=metrics["train"],
        test_metrics=test_metrics,
        predicted_data_type="test" if holdout is not None else "train",
        predicted_data=predicted_data,
        model=artifact,
    )


def tabular_predict(model_id: str, data: dict[str, list[Any]]) -> dict[str, Any]:
    model = Store.get(model_id)
    predictions = model.predict(pd.DataFrame(data))
    return success(predictions=predictions.tolist())


def tabular_deallocate(model_id: str) -> dict[str, Any]:
    Store.delete(model_id)
    return success()
