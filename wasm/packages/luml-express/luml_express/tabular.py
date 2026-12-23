from dataclasses import asdict, dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Self

import numpy as np
import numpy.typing as npt
import onnx
import pandas as pd
from falcon import Predictor, RunConfig
from falcon.addons.sklearn.preprocessing.missing_values import MISSING_STRING_TOKENS
from falcon.config import HPOSource, PortfolioSource
from falcon.constants import DEFAULT_PRODUCER_NAME
from falcon.predictor import _TrainingData
from falcon.tabular.candidates import EstimatorSpec
from falcon.tabular.ingestion import ingest_data_with_row_selection
from falcon.tabular.pipelines import SimpleTabularPipeline
from falcon.tabular.splitting import (
    holdout_indices,
    resolve_evaluation_strategy,
    resolve_groups,
)
from falcon.tabular.training import CandidateLearner
from falcon.types import ColumnTypes, DatasetSchema
from fnnx.extras.builder import OnnxBuilder
from fnnx.extras.pydantic_models.manifest import NDJSON
from luml.artifacts.model import TABULAR_KIND_TAG
from luml.utils.packaging import TABULAR_MONITORING_TAG
from luml.utils.reference_profile import build_reference_profile
from sklearn.model_selection import GroupKFold

from luml_express._artifacts import build_artifact, save_artifact
from luml_express._cards import tabular_card
from luml_express.constants import (
    PRODUCER,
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


_BEST_SEARCH = HPOSource(
    family="hist_gradient_boosting", n_trials=60, time_budget_fraction=0.7
)


class _TunedPortfolio:
    def get_candidates(self, task: str, **options: Any) -> tuple[EstimatorSpec, ...]:
        portfolio = PortfolioSource().get_candidates(task, **options)
        try:
            (winner,) = _BEST_SEARCH.get_candidates(task, **options)
        except RuntimeError as error:
            # Optuna can time out before trial zero starts on very short budgets.
            if (
                str(error)
                != f"HPO produced no successful `{_BEST_SEARCH.family}` trials"
            ):
                raise
            return portfolio

        # Trial zero already evaluated the default. Fit the winner first even
        # when the remaining budget only allows a single candidate.
        return (winner,) + tuple(
            spec for spec in portfolio if spec.name != "hist_gradient_boosting_default"
        )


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


class _RegressionLearner(CandidateLearner):
    def fit(
        self,
        X: npt.NDArray[np.float32],
        y: npt.NDArray[np.object_],
        schema: DatasetSchema,
        *,
        groups: npt.ArrayLike | None = None,
    ) -> None:
        # Falcon chooses the inner strategy on the remaining rows after holdout.
        # Unshuffled GroupKFold breaks equal-size ties differently on WASM.
        needs_splits = self.config.eval_strategy == "cv" or self.config.ensemble_enabled
        if (
            groups is not None
            and needs_splits
            and resolve_evaluation_strategy(len(X)) == "cv"
        ):
            n_groups = len(np.unique(groups))
            if n_groups < 2:
                raise ValueError(
                    "At least two distinct groups are required to split the data"
                )
            splitter = GroupKFold(
                n_splits=min(self.config.oof_folds, n_groups),
                shuffle=True,
                random_state=self.config.random_state,
            )
            self.evaluation_splits = tuple(splitter.split(X, y, groups))

        # Ridge fits in the input dtype. Float32 reductions differ across BLAS
        # implementations even when the folds and encoded values are identical.
        features = X.astype(np.float64) if self.config.ensemble_enabled else X
        super().fit(features, y, schema, groups=groups)


def _fit_regression(
    predictor: Predictor,
    data: pd.DataFrame,
    target: str,
    group_by: npt.NDArray[np.intp] | None,
) -> None:
    # Predictor.fit fixes the learner class, so use Falcon's pipeline directly.
    config = predictor.config
    X, y, schema, rows, count = ingest_data_with_row_selection(
        data, predictor.task, target=target
    )
    groups = resolve_groups(
        X,
        schema.column_names,
        group_by,
        source_row_indices=rows,
        source_row_count=count,
    )
    if config.eval_strategy == "holdout":
        fit, test = holdout_indices(
            X, y, predictor.task, groups, random_state=config.random_state
        )
    else:
        fit, test = np.arange(len(X), dtype=np.int64), None

    fit_schema = replace(schema, dimensions=(len(fit), schema.n_features))
    pipeline = SimpleTabularPipeline(
        task=predictor.task,
        dataset_size=fit_schema.dimensions,
        schema=fit_schema,
        learner=_RegressionLearner,
        impute_missing=config.impute_missing,
        learner_kwargs={"config": config},
    )
    pipeline.fit(X[fit], y[fit], fit_schema, groups=groups[fit])
    learner = pipeline.steps[1]
    assert isinstance(learner, _RegressionLearner)
    predictor._pipeline = pipeline
    predictor._learner = learner
    predictor._training_data = _TrainingData(X, y, schema, groups)
    predictor._fit_indices = fit
    predictor._eval_indices = test
    predictor._target = target
    predictor._collect_fit_metrics(test is None)


@dataclass
class TabularModel:
    predictor: Predictor
    importances: list[dict[str, str | float]]
    train_metrics: dict[str, float]
    test_metrics: dict[str, float]

    @classmethod
    def fit(
        cls,
        data: pd.DataFrame,
        target: str,
        task: str,
        *,
        preset: str = "balanced",
        time_limit: float | None = None,
        groups: list[str] | None = None,
    ) -> Self:
        """Fit a tabular_classification or tabular_regression model.

        Best tunes gradient boosting with Optuna within an approximate time_limit
        in seconds. Fast and balanced run without a limit. Rows matching on all
        groups stay together in each split. Group columns are excluded from features.
        """
        supported = (TABULAR_CLASSIFICATION, TABULAR_REGRESSION)
        if task not in supported:
            raise ValueError(f"Invalid task {task}. Supported tasks are {supported}")
        if preset not in ("fast", "balanced", "best"):
            raise ValueError("Invalid preset. Choose fast, balanced or best")
        if preset == "best" and time_limit is None:
            raise ValueError("The best preset requires a time_limit in seconds")
        if preset != "best" and time_limit is not None:
            raise ValueError("Only the best preset accepts a time_limit")
        if not data.columns.is_unique:
            raise ValueError("Training columns must have unique names")
        if target not in data:
            raise ValueError(f"Training data is missing target column {target!r}")
        if groups is not None and (
            not isinstance(groups, list)
            or not all(isinstance(name, str) for name in groups)
        ):
            raise ValueError("groups must be a list of column names")
        group_by = None
        if groups:
            if len(set(groups)) != len(groups):
                raise ValueError("Group columns must be unique")
            for name in groups:
                if name == target:
                    raise ValueError("The target cannot be a group column")
                if name not in data:
                    raise ValueError(f"Training data is missing group column {name!r}")
            group_by = pd.MultiIndex.from_frame(data[groups]).factorize()[0]
            data = data.drop(columns=groups)

        predictor = Predictor(
            task=task,
            preset=preset,
            config=RunConfig(candidate_sources=(_TunedPortfolio(),))
            if preset == "best"
            else None,
            time_limit=time_limit,
            eval_strategy=resolve_evaluation_strategy(int(data[target].count())),
        )
        data = _normalize_numbers(data)
        if task == TABULAR_REGRESSION:
            _fit_regression(predictor, data, target, group_by)
        else:
            predictor.fit(data, target=target, group_by=group_by)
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
        card = tabular_card(
            labels, self.test_metrics, self.train_metrics, self.importances
        )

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
                    TABULAR_KIND_TAG,
                    TABULAR_MONITORING_TAG,
                ],
            )
            for field in exported.inputs:
                builder.add_input(NDJSON(content_type="NDJSON", **asdict(field)))
            for field in exported.outputs:
                builder.add_output(NDJSON(content_type="NDJSON", **asdict(field)))
            builder.add_fnnx_runtime_dependency(core=True)
            artifact = build_artifact(
                builder,
                card,
                metrics=exported.metadata_container,
                reference_profile=self._reference_profile(),
            )
        return save_artifact(artifact, path)
