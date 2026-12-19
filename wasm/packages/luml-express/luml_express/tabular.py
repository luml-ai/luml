from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Self

import numpy as np
import onnx
import pandas as pd
from falcon import AutoML, Predictor
from falcon.addons.sklearn.preprocessing.missing_values import MISSING_STRING_TOKENS
from falcon.constants import DEFAULT_PRODUCER_NAME
from falcon.presets import get_run_config
from falcon.tabular.splitting import resolve_evaluation_strategy
from falcon.types import ColumnTypes, DatasetSchema
from fnnx.extras.builder import OnnxBuilder
from fnnx.extras.pydantic_models.manifest import NDJSON
from luml.artifacts.model import TABULAR_KIND_TAG
from luml.utils.packaging import TABULAR_MONITORING_TAG, embed_reference_profile_bytes
from luml.utils.reference_profile import build_reference_profile
from sklearn.model_selection import GroupKFold

from luml_express._artifacts import build_artifact, performance_card, save_artifact
from luml_express.constants import (
    PRODUCER,
    REFERENCE_PROFILE_TAG,
    TABULAR_CLASSIFICATION,
    TABULAR_REGRESSION,
)

_CLASSIFICATION_METRICS = {
    "BACC": "Balanced accuracy",
    "PRECISION": "Precision",
    "RECALL": "Recall",
    "F1": "F1 score",
}
_REGRESSION_METRICS = {
    "MSE": "Mean Squared Error",
    "RMSE": "Root Mean Squared Error",
    "MAE": "Mean Absolute Error",
    "R2": "R² Score",
}


def _normalize_numbers(data: pd.DataFrame) -> pd.DataFrame:
    # JavaScript drops the decimal point on whole numbers. Falcon stringifies
    # categorical values, so 1 and 1.0 must agree even in a one-row prediction.
    frame = data.copy(deep=False)
    for name in data.select_dtypes(include=np.floating):
        frame[name] = pd.Series(
            [
                int(value) if isinstance(value, float) and value.is_integer() else value
                for value in data[name]
            ],
            index=data.index,
            dtype=object,
        )
    return frame


def _encode_numeric_categories(
    model: onnx.ModelProto, schema: DatasetSchema, features: np.ndarray
) -> None:
    # Exported categorical inputs are strings. Accept both spellings when a
    # caller passes the original decimal CSV values directly to the runtime.
    graph = model.graph
    names = set(schema.column_names)
    for name, kind, column in zip(
        schema.column_names, schema.column_types, features.T, strict=True
    ):
        if kind != ColumnTypes.CAT_LOW_CARD:
            continue
        values = pd.unique(column)
        mapping = {
            f"{value}.0": str(value)
            for value in values
            if pd.api.types.is_integer(value)
        }
        if not mapping:
            continue
        for value in (*values, *MISSING_STRING_TOKENS):
            mapping[str(value)] = str(value)
        encoded = f"luml/category/{name}"
        while encoded in names:
            encoded += "_"
        names.add(encoded)
        for node in graph.node:
            for index, source in enumerate(node.input):
                if source == name:
                    node.input[index] = encoded
        encoder = onnx.helper.make_node(
            "LabelEncoder",
            [name],
            [encoded],
            domain="ai.onnx.ml",
            keys_strings=list(mapping),
            values_strings=list(mapping.values()),
        )
        graph.node.insert(0, encoder)


@dataclass
class TabularModel:
    predictor: Predictor
    importances: list[dict[str, str | float]]
    train_metrics: dict[str, float]
    test_metrics: dict[str, float]

    @classmethod
    def fit(cls, data: pd.DataFrame, target: str, task: str) -> Self:
        """Fit a tabular_classification or tabular_regression model."""
        supported = (TABULAR_CLASSIFICATION, TABULAR_REGRESSION)
        if task not in supported:
            raise ValueError(f"Invalid task {task}. Supported tasks are {supported}")
        if not data.columns.is_unique:
            raise ValueError("Training columns must have unique names")
        if target not in data:
            raise ValueError(f"Training data is missing target column {target!r}")
        strategy = resolve_evaluation_strategy(int(data[target].count()))
        if task == TABULAR_REGRESSION and strategy == "cv":
            # Unshuffled GroupKFold breaks equal-size ties differently on WASM.
            config = get_run_config(task, "fast")
            strategy = GroupKFold(
                n_splits=config.oof_folds,
                shuffle=True,
                random_state=config.random_state,
            )
        predictor = AutoML(
            task=task,
            train_data=_normalize_numbers(data),
            target=target,
            save_model=False,
            preset="fast",
            eval_strategy=strategy,
        )
        metrics = predictor._performance_metrics
        evaluation = "eval" if predictor._eval_indices is not None else "eval_cv"
        return cls(
            predictor,
            predictor.feature_importance(),
            metrics["train"],
            metrics[evaluation],
        )

    def predict(self, data: pd.DataFrame) -> np.ndarray:
        return self.predictor.predict(_normalize_numbers(data))

    def _reference_profile(self) -> dict[str, Any]:
        _, _, training = self.predictor._require_fitted()
        schema = training.schema
        # Falcon can treat low-cardinality numbers as categories.
        features = pd.DataFrame(training.X, columns=list(schema.column_names))
        for name, kind in zip(schema.column_names, schema.column_types, strict=True):
            if kind == ColumnTypes.NUMERIC_REGULAR:
                features[name] = pd.to_numeric(features[name])
        classes = self.predictor.classes_
        profile = build_reference_profile(
            features,
            schema.target_kind,
            self.predict,
            predict_proba=self.predictor.predict_proba if classes is not None else None,
            class_names=[str(label) for label in classes]
            if classes is not None
            else None,
        )
        if "probability_summary" in profile:
            profile["probability_summary"]["name"] = "probabilities"
        return profile

    def save(self, path: str | Path | None = None) -> bytes:
        """Return the deployable artifact and optionally write it to disk."""
        pipeline, _, training = self.predictor._require_fitted()
        task = self.predictor.task
        exported = pipeline.save(schema=training.schema)
        _encode_numeric_categories(exported.model_proto, training.schema, training.X)
        evaluation = (
            "eval_holdout" if self.predictor._eval_indices is not None else "eval_cv"
        )
        exported.metadata_container["producer_tags"].append(
            f"falcon.beastbyte.ai::{task}_metrics:v1"
        )
        exported.metadata_payload["metrics"] = {
            "performance": {"train": self.train_metrics, evaluation: self.test_metrics},
            "permutation_feature_importance_train": {"importances": self.importances},
        }

        labels = (
            _CLASSIFICATION_METRICS
            if task == TABULAR_CLASSIFICATION
            else _REGRESSION_METRICS
        )
        card = performance_card(labels, self.test_metrics, self.train_metrics)
        top = {
            str(item["feature_name"]): round(float(item["scaled_importance"]) * 100)
            for item in self.importances[:5]
        }
        if top:
            title = "Top 1 feature" if len(top) == 1 else f"Top {len(top)} features"
            card.write_heading(f"{title} (%)", 2).write_bar_chart(top)

        with TemporaryDirectory() as directory:
            onnx = Path(directory) / "model.onnx"
            onnx.write_bytes(exported.model_proto.SerializeToString())
            builder = OnnxBuilder(str(onnx))
            builder.set_producer_info(
                name=DEFAULT_PRODUCER_NAME,
                version=exported.metadata_container["producer_version"],
                tags=[
                    f"{DEFAULT_PRODUCER_NAME}::{task}:v1",
                    f"falcon.beastbyte.ai::{task}:v1",
                    f"{PRODUCER}::{task}:v1",
                    REFERENCE_PROFILE_TAG,
                    TABULAR_KIND_TAG,
                    TABULAR_MONITORING_TAG,
                ],
            )
            for field in exported.inputs:
                builder.add_input(NDJSON(content_type="NDJSON", **asdict(field)))
            for field in exported.outputs:
                builder.add_output(NDJSON(content_type="NDJSON", **asdict(field)))
            builder.add_fnnx_runtime_dependency(core=True)
            artifact = build_artifact(builder, card)

        artifact = embed_reference_profile_bytes(
            artifact,
            self._reference_profile(),
            schema=training.schema.to_dict(),
            additional_metadata=[exported.metadata_container],
        )
        return save_artifact(artifact, path)
