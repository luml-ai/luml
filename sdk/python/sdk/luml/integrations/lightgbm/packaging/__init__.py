import os
import tempfile
from typing import Any, Literal, Union
from warnings import warn

import lightgbm as lgb
import pandas as pd
from fnnx.extras.builder import PyfuncBuilder
from lightgbm import Booster
from lightgbm.sklearn import LGBMModel
from pydantic import BaseModel

from luml._constants import FNNX_PRODUCER_NAME
from luml.artifacts.model import ModelReference
from luml.integrations.lightgbm.packaging._templates.pyfunc import LightGBMFunc
from luml.integrations.sklearn.packaging import save_sklearn
from luml.utils.imports import (
    get_version,
)
from luml.utils.packaging import (
    add_dependencies,
    add_native_io,
    add_unified_inputs,
    add_unified_output,
    is_sklearn_estimator,
    normalize_inputs,
)
from luml.utils.time import get_epoch


class _LGBMDataInputSchema(BaseModel):
    data: list[list[float]] | list[float]
    data_format: Literal["dense", "csr"] = "dense"

    # sparse (CSR)
    indices: list[int] | None = None
    indptr: list[int] | None = None
    shape: tuple[int, int] | None = None


class _LGBMPredictConfigSchema(BaseModel):
    start_iteration: int = 0
    num_iteration: int | None = None
    raw_score: bool = False
    pred_leaf: bool = False
    pred_contrib: bool = False
    validate_features: bool = False


class _LGBMInputSchema(BaseModel):
    dataset: _LGBMDataInputSchema
    predict_config: _LGBMPredictConfigSchema | None = None


class _LGBMOutputSchema(BaseModel):
    predictions: list[float] | list[list[float]] | list[list[list[float]]]


def _add_io(
    builder: PyfuncBuilder,
    estimator: Booster,
    inputs: Any,  # noqa: ANN401
    input_format: Literal["unified", "native"] = "unified",
) -> None:
    x, input_order, categorical_features = normalize_inputs(inputs, input_format)

    builder.set_extra_values(
        {
            "input_order": input_order,
            "input_format": input_format,
            **(
                {"categorical_features": categorical_features}
                if categorical_features
                else {}
            ),
        }
    )

    if input_format == "native":
        add_native_io(
            builder,
            _LGBMInputSchema,
            _LGBMOutputSchema,
            "lightgbm_output",
        )
        return

    add_unified_inputs(builder, inputs, input_order, categorical_features)
    add_unified_output(builder, estimator, x)


def _get_default_tags() -> list[str]:
    return [
        FNNX_PRODUCER_NAME + "::lightgbm:v1",
        FNNX_PRODUCER_NAME + "::kind_tabular:v1",
    ]


def save_lightgbm(  # noqa: C901
    estimator: "Union[Booster, lgb.LGBMModel]",  # noqa: UP007
    inputs: Any,  # noqa: ANN401
    path: str | None = None,
    input_format: Literal["unified", "native"] = "unified",
    dependencies: Literal["default"] | Literal["all"] | list[str] = "default",
    extra_dependencies: list[str] | None = None,
    extra_code_modules: list[str] | Literal["auto"] | None = None,
    manifest_model_name: str | None = None,
    manifest_model_version: str | None = None,
    manifest_model_description: str | None = None,
    manifest_extra_producer_tags: list[str] | None = None,
) -> ModelReference:
    """Save a LightGBM model as a Luml model.

    Args:
        estimator: The LightGBM model to save (Booster or LGBMModel).
        inputs: Example input data for the model.
        path: Path where the model will be saved. Auto-generated if None.
        input_format: Input format for inference:
            - "unified": per-feature NDJSON inputs (default).
            - "native": single JSON payload with dataset structure and optional
              predict config; supports both dense row data and CSR sparse matrices.
        dependencies: Dependency management strategy ("default", "all", or list).
        extra_dependencies: Additional pip dependencies to include.
        extra_code_modules: Local code modules to package ("auto" or list).
        manifest_model_name: Optional name for the model in manifest.
        manifest_model_version: Optional version for the model in manifest.
        manifest_model_description: Optional description for the model.
        manifest_extra_producer_tags: Additional producer tags for model lineage.

    Returns:
        ModelReference: Reference to the saved model."""
    path = path or f"lgbm_model_{get_epoch()}.luml"

    if is_sklearn_estimator(estimator, LGBMModel):
        warn(
            "Detected LGBM scikit-learn estimator. Delegating to save_sklearn().",
            UserWarning,
            stacklevel=2,
        )

        lgb_dep = f"lightgbm=={get_version('lightgbm')}"

        if extra_dependencies is None:
            extra_dependencies = [lgb_dep]
        else:
            extra_dependencies = list(extra_dependencies)
            if not any("lightgbm" in dep.lower() for dep in extra_dependencies):
                extra_dependencies.append(lgb_dep)

        return save_sklearn(
            estimator=estimator,  # ty: ignore[invalid-argument-type]
            inputs=inputs,
            path=path,
            dependencies=dependencies,
            extra_dependencies=extra_dependencies,
            extra_code_modules=extra_code_modules,
            manifest_model_name=manifest_model_name,
            manifest_model_version=manifest_model_version,
            manifest_model_description=manifest_model_description,
        )

    if not isinstance(estimator, lgb.Booster):
        raise TypeError(
            f"Provided model must be a LightGBM Booster or LGBModel, "
            f"got {type(estimator)}"
        )

    if inputs is None:
        raise ValueError(
            "inputs is required for LightGBM Booster. "
            "Please provide example input data (numpy array or DataFrame)."
        )

    builder = PyfuncBuilder(
        LightGBMFunc,
        model_name=manifest_model_name,
        model_description=manifest_model_description,
        model_version=manifest_model_version,
    )

    builder.set_producer_info(
        name=FNNX_PRODUCER_NAME,
        version=get_version("luml"),
        tags=_get_default_tags() + (manifest_extra_producer_tags or []),
    )

    model_filename = "model.json"

    with tempfile.NamedTemporaryFile(delete=False, suffix=".json") as tmp_file:
        tmp_model_path = tmp_file.name

    try:
        estimator.save_model(tmp_model_path)
        builder.add_file(tmp_model_path, target_path=model_filename)

        _add_io(builder, estimator, inputs, input_format=input_format)

        needs_pandas = isinstance(inputs, pd.DataFrame)

        add_dependencies(
            builder,
            dependencies,
            extra_dependencies,
            extra_code_modules,
            default_packages=["lightgbm", "numpy", "scipy"]
            + (["pandas"] if needs_pandas else []),
        )

        builder.save(path)
    finally:
        os.remove(tmp_model_path)

    return ModelReference(path)
