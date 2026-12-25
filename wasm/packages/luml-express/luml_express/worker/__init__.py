import inspect
import re
import sys
import traceback
from collections.abc import Awaitable, Callable
from typing import Any

import pandas as pd

from luml_express.forecasting import ForecastingPipeline
from luml_express.tabular import TabularModel
from luml_express.worker.prompt_optimization import (
    prompt_optimization_predict,
    prompt_optimization_train,
)
from luml_express.worker.store import Store
from luml_express.worker.utils import success

if sys.platform == "emscripten":
    from pyodide.ffi import jsnull
else:
    jsnull = None

type Response = dict[str, Any]


def _tabular_frame(
    data: dict[str, list[Any]], columns: list[str] | None = None
) -> pd.DataFrame:
    frame = pd.DataFrame(data, columns=columns)
    for name, values in frame.select_dtypes(include=object).items():
        # The CSV parser sends only integers outside JS's safe range as strings
        # in numeric columns. Keep mixed text columns and their leading zeros.
        if all(
            not isinstance(value, str)
            or (re.fullmatch(r"[+-]?[0-9]+", value) and abs(int(value)) >= 2**53)
            for value in values
        ):
            frame[name] = pd.Series(
                [int(value) if isinstance(value, str) else value for value in values],
                dtype=object,
            )
    return frame


def tabular_train(
    task: str,
    data: dict[str, list[Any]],
    target: str,
    columns: list[str] | None = None,
    **options: Any,
) -> Response:
    model = TabularModel.fit(_tabular_frame(data, columns), target, task, **options)
    artifact = model.save()
    _, _, training = model.predictor._require_fitted()
    holdout = model.predictor._eval_indices
    rows = holdout[:100] if holdout is not None else slice(100)
    features = pd.DataFrame(
        training.X[rows], columns=list(training.schema.column_names)
    )
    preview = features.to_dict(orient="list")
    preview[target] = training.y[rows].tolist()
    preview["<=PREDICTED=>"] = model.predict(features).tolist()
    return success(
        model_id=Store.save(model),
        importances=model.importances,
        train_metrics=model.train_metrics,
        test_metrics=model.test_metrics,
        predicted_data_type="test" if holdout is not None else "train",
        predicted_data=preview,
        model=artifact,
    )


def tabular_predict(model_id: str, data: dict[str, list[Any]]) -> Response:
    model = Store.get(model_id)
    if not isinstance(model, TabularModel):
        raise ValueError(f"Model {model_id} is not a tabular model")
    return success(predictions=model.predict(_tabular_frame(data)).tolist())


def forecasting_train(
    data: dict[str, Any], date_col: str, target_col: str, **options: Any
) -> Response:
    pipeline = ForecastingPipeline.fit(
        pd.DataFrame(data), date_col, target_col, **options
    )
    artifact = pipeline.save()
    return success(
        model_id=Store.save(pipeline),
        train_metrics=pipeline.train_metrics,
        test_metrics=pipeline.test_metrics,
        model_config=pipeline.model_config(),
        chart=pipeline.chart,
        model=artifact,
    )


def forecasting_predict(
    model_id: str, history: object, horizon: int, future: object | None = None
) -> Response:
    pipeline = Store.get(model_id)
    if not isinstance(pipeline, ForecastingPipeline):
        raise ValueError(f"Model {model_id} is not a forecasting model")
    return success(forecast=pipeline.predict(history, horizon, future))


def deallocate(model_id: str) -> Response:
    Store.delete(model_id)
    return success()


routes: dict[str, Callable[..., Response | Awaitable[Response] | None]] = {
    "/tabular/train": tabular_train,
    "/tabular/predict": tabular_predict,
    "/tabular/deallocate": deallocate,
    "/forecasting/train": forecasting_train,
    "/forecasting/predict": forecasting_predict,
    "/forecasting/deallocate": deallocate,
    "/prompt_optimization/train": prompt_optimization_train,
    "/prompt_optimization/predict": prompt_optimization_predict,
    "/store/deallocate": Store.delete,
}


def _normalize_nulls(value: Any) -> Any:
    if value is jsnull:
        return None
    if isinstance(value, list):
        return [_normalize_nulls(item) for item in value]
    if isinstance(value, dict):
        return {key: _normalize_nulls(item) for key, item in value.items()}
    return value


async def invoke(route: str, payload: Any, debug: bool = False) -> Response | None:
    try:
        if route not in routes:
            raise ValueError(f"Route {route} not found")
        result = routes[route](**_normalize_nulls(payload.to_py()))
        return await result if inspect.isawaitable(result) else result
    except Exception as error:
        if debug:
            raise
        return {
            "status": "error",
            "error_type": type(error).__name__,
            "error_message": str(error),
            "traceback": traceback.format_exc(),
        }
    except KeyboardInterrupt:
        if debug:
            raise KeyboardInterrupt("Execution interrupted by user")
        return {
            "status": "error",
            "error_type": "KeyboardInterrupt",
            "error_message": "Execution interrupted by user",
        }
