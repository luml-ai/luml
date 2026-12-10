import inspect
import json
import shutil
import tempfile
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from functools import _lru_cache_wrapper, lru_cache, partial
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Literal

import cloudpickle
import numpy as np
from fnnx.extras.builder import PyfuncBuilder
from fnnx.extras.pydantic_models.manifest import JSON, NDJSON, Var
from fnnx.variants.pyfunc import Context, PyFunc
from pydantic import BaseModel

from luml._constants import FNNX_PRODUCER_NAME
from luml.artifacts.model import ModelReference
from luml.integrations.function.packaging._templates.pyfunc import FunctionFunc
from luml.utils.imports import get_version
from luml.utils.packaging import add_dependencies
from luml.utils.time import get_epoch

try:
    import pandas as pd
except ImportError:  # pragma: no cover - optional dependency
    pd = None


class _FunctionPickler(cloudpickle.CloudPickler):
    # cache wrappers otherwise pickle by qualified name
    dispatch_table = {
        **cloudpickle.CloudPickler.dispatch_table,
        _lru_cache_wrapper: lambda function: (
            lru_cache(**function.cache_parameters()),
            (function.__wrapped__,),
        ),
    }


def _json_schema(value: Any) -> dict:  # noqa: ANN401
    if isinstance(value, BaseModel):
        return type(value).model_json_schema(mode="serialization", by_alias=False)
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise TypeError("JSON object keys must be strings")
        return {
            "type": "object",
            "properties": {key: _json_schema(item) for key, item in value.items()},
            "required": list(value),
        }
    if isinstance(value, list):
        schemas = list(
            {
                json.dumps(_json_schema(item), sort_keys=True): _json_schema(item)
                for item in value
            }.values()
        )
        return {"type": "array", "items": {"anyOf": schemas} if schemas else {}}
    for cls, dtype in (
        (bool, "boolean"),
        (int, "integer"),
        (float, "number"),
        (str, "string"),
    ):
        if isinstance(value, cls):
            return {"type": dtype}
    if value is None:
        return {"type": "null"}
    raise TypeError(f"Expected a JSON value, got {type(value).__name__}")


def _add_value(builder: PyfuncBuilder, name: str, value: Any, *, output: bool) -> None:  # noqa: ANN401
    if not isinstance(name, str) or not name:
        raise ValueError("input and output names must be nonempty strings")
    add = builder.add_output if output else builder.add_input
    array = None
    if isinstance(value, np.ndarray | list | tuple):
        with suppress(ValueError):
            array = np.asarray(
                value.tolist() if isinstance(value, np.ndarray) else value
            )
    if array is not None and array.dtype.kind in "biufUS":
        if array.ndim == 0:
            raise ValueError("array inputs and outputs must have a batch dimension")
        dtype = (
            "bool"
            if array.dtype.kind == "b"
            else "int"
            if array.dtype.kind in "iu"
            else "float"
            if array.dtype.kind == "f"
            else "str"
        )
        add(
            NDJSON(
                name=name,
                content_type="NDJSON",
                dtype=f"Array[{dtype}]",
                shape=["batch", *array.shape[1:]],
            )
        )
    else:
        dtype = f"ext::{'output' if output else 'input'}_{name}"
        builder.define_dtype(dtype, _json_schema(value))
        add(JSON(name=name, content_type="JSON", dtype=dtype))


def save_function(  # noqa: C901
    predict: Callable[[dict, Any], Mapping[str, Any]] | type[PyFunc],
    inputs: Any = None,  # noqa: ANN401
    path: str | None = None,
    *,
    load: Callable[[Context], Any] | None = None,
    artifacts: Mapping[str, str] | None = None,
    env_vars: list[str] | None = None,
    kind: Literal["tabular", "llm"] | None = None,
    dependencies: Literal["default", "all"] | list[str] = "default",
    extra_dependencies: list[str] | None = None,
    extra_code_modules: list[str] | Literal["auto"] | None = None,
    manifest_model_name: str | None = None,
    manifest_model_version: str | None = None,
    manifest_model_description: str | None = None,
    manifest_extra_producer_tags: list[str] | None = None,
) -> ModelReference:
    """Package a Python function or PyFunc subclass as a portable model.

    ``predict(inputs, state)`` returns a mapping of output names to values.
    Optional ``load(context)`` creates state once during warmup; otherwise state
    is None. It also runs once while saving to infer outputs from the example.
    ``inputs`` is a DataFrame or mapping of names to numpy arrays for tabular
    data, or a JSON object/pydantic instance for a single ``payload`` input.
    Predict receives the runtime mapping, including ``payload`` for JSON data.

    Functions are pickled by value. Imported local classes still need
    ``extra_code_modules`` and third-party packages need ``extra_dependencies``.
    A PyFunc subclass keeps its usual warmup/compute contract and its whole
    source file is copied. ``load`` cannot be supplied with a PyFunc subclass.
    Environment variables declare runtime secret names; values are never read.
    Other dependency and manifest arguments follow the built-in save functions.
    """
    is_pyfunc = isinstance(predict, type) and issubclass(predict, PyFunc)
    if not callable(predict):
        raise TypeError("predict must be callable or a PyFunc subclass")
    if load is not None and (not callable(load) or is_pyfunc):
        raise TypeError("load must be callable and is only supported with functions")
    if kind not in (None, "tabular", "llm"):
        raise ValueError("kind must be 'tabular', 'llm', or None")
    if inputs is None:
        raise ValueError("inputs is required to infer the model schema")

    builder = PyfuncBuilder(
        predict if is_pyfunc else FunctionFunc,
        model_name=manifest_model_name,
        model_version=manifest_model_version,
        model_description=manifest_model_description,
    )
    tags = [FNNX_PRODUCER_NAME + "::function:v1"]
    if kind is not None:
        tags.append(FNNX_PRODUCER_NAME + f"::kind_{kind}:v1")
    builder.set_producer_info(
        name=FNNX_PRODUCER_NAME,
        version=get_version("luml"),
        tags=tags + (manifest_extra_producer_tags or []),
    )

    if pd is not None and isinstance(inputs, pd.DataFrame):
        example = {name: inputs[name].to_numpy() for name in inputs.columns}
        tabular = True
    elif (
        isinstance(inputs, Mapping)
        and inputs
        and all(isinstance(value, np.ndarray) for value in inputs.values())
    ):
        example = dict(inputs)
        tabular = True
    elif isinstance(inputs, dict | BaseModel):
        payload = (
            inputs.model_dump(mode="json", by_alias=False)
            if isinstance(inputs, BaseModel)
            else inputs
        )
        json.dumps(payload, allow_nan=False)
        example = {"payload": payload}
        tabular = False
    else:
        raise TypeError("inputs must be a DataFrame, mapping of arrays, or JSON object")
    if tabular:
        lengths = set()
        for name, value in example.items():
            if value.ndim != 1:
                raise ValueError("tabular input columns must be one-dimensional arrays")
            lengths.add(len(value))
            _add_value(builder, name, value, output=False)
        if len(lengths) != 1 or not lengths or not next(iter(lengths)):
            raise ValueError("tabular input columns must have the same nonzero length")
    else:
        builder.define_dtype("ext::payload", _json_schema(inputs))
        builder.add_input(
            JSON(name="payload", content_type="JSON", dtype="ext::payload")
        )

    add_dependencies(
        builder,
        dependencies,
        extra_dependencies,
        extra_code_modules,
        default_packages=["cloudpickle", "numpy"],
    )
    for name in env_vars or []:
        builder.add_env_var(
            Var(name=name, description="", tags=["dataforce.studio::runtime_secret:v1"])
        )

    with tempfile.TemporaryDirectory() as directory, ThreadPoolExecutor() as executor:
        files = Path(directory) / "variant_artifacts" / "extra_files"
        files.mkdir(parents=True)
        for name, source in (artifacts or {}).items():
            relative = PurePosixPath(name)
            if (
                not name
                or relative.is_absolute()
                or PureWindowsPath(name).drive
                or ".." in relative.parts
                or "\\" in name
                or name == "_luml_function.pkl"
            ):
                raise ValueError(
                    "artifact names must be relative paths and cannot use "
                    "the reserved function filename"
                )
            target = files / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            builder.add_file(str(target), target_path=name)
        context = Context(directory, {}, executor, "cpu")
        if is_pyfunc:
            instance = predict(context)
            instance.warmup()
            outputs = instance.compute(example, {})
        else:
            registered = cloudpickle.list_registry_pickle_by_value()
            modules = set()
            for function in (predict, load):
                while isinstance(function, partial | _lru_cache_wrapper):
                    function = (
                        function.func
                        if isinstance(function, partial)
                        else function.__wrapped__
                    )
                if function is not None:
                    modules.add(inspect.getmodule(function))
            added = [
                module
                for module in modules
                if module is not None and module.__name__ not in registered
            ]
            try:
                for module in added:
                    cloudpickle.register_pickle_by_value(module)
                function_path = files / "_luml_function.pkl"
                with function_path.open("wb") as file:
                    _FunctionPickler(file).dump((predict, load))
            finally:
                for module in added:
                    cloudpickle.unregister_pickle_by_value(module)
            builder.add_file(str(function_path), target_path="_luml_function.pkl")
            state = load(context) if load is not None else None
            outputs = predict(example, state)
        if not isinstance(outputs, Mapping) or not outputs:
            raise TypeError(
                "predict must return a nonempty mapping of output names to values"
            )
        for name, value in outputs.items():
            _add_value(builder, name, value, output=True)
        path = path or f"function_model_{get_epoch()}.luml"
        builder.save(path)
    return ModelReference(path)
