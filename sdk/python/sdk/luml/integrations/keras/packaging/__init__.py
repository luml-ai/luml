import json
import tempfile
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any, Literal
from zipfile import ZipFile

import cloudpickle
import keras
import numpy as np
from fnnx.extras.builder import PyfuncBuilder
from fnnx.extras.pydantic_models.manifest import NDJSON

from luml._constants import FNNX_PRODUCER_NAME
from luml.artifacts.model import ModelReference
from luml.integrations.keras.packaging._templates.pyfunc import (
    KerasFunc,
    load_model,
    named_arrays,
    run_model,
)
from luml.utils.imports import get_version
from luml.utils.packaging import add_dependencies
from luml.utils.time import get_epoch


def _custom_names(config: object) -> Iterator[str]:
    if isinstance(config, list):
        for item in config:
            yield from _custom_names(item)
    elif isinstance(config, dict):
        if {"module", "class_name", "registered_name"} <= config.keys():
            module = config["module"] or ""
            if module != "keras" and not module.startswith("keras."):
                if config["class_name"] == "function":
                    yield config["config"]
                else:
                    yield config["registered_name"]
        for key, value in config.items():
            if key != "compile_config":
                yield from _custom_names(value)


def _unique_objects(candidates: Iterable[Callable]) -> dict[str, Callable | None]:
    objects = {}
    for value in candidates:
        name = keras.saving.get_registered_name(value)
        if objects.setdefault(name, value) is not value:
            # a single config key cannot represent distinct objects
            objects[name] = None
    return objects


def _tensor_spec(name: str, array: np.ndarray) -> NDJSON:
    if array.ndim == 0 or array.shape[0] == 0:
        raise ValueError("inputs and outputs must have a nonempty batch dimension")
    dtype = {"b": "bool", "i": "int", "u": "int", "f": "float"}.get(array.dtype.kind)
    if array.dtype.name == "bfloat16":
        dtype = "float"
    if dtype is None:
        raise TypeError(f"unsupported tensor dtype: {array.dtype}")
    return NDJSON(
        name=name,
        content_type="NDJSON",
        dtype=f"Array[{dtype}]",
        shape=["batch", *array.shape[1:]],
    )


def save_keras(
    model: keras.Model,
    inputs: Any,  # noqa: ANN401
    custom_objects: dict[str, Any] | None = None,
    path: str | None = None,
    *,
    dependencies: Literal["default", "all"] | list[str] = "default",
    extra_dependencies: list[str] | None = None,
    extra_code_modules: list[str] | Literal["auto"] | None = "auto",
    manifest_model_name: str | None = None,
    manifest_model_version: str | None = None,
    manifest_model_description: str | None = None,
    manifest_extra_producer_tags: list[str] | None = None,
) -> ModelReference:
    """Package a Keras 3 model for inference on its current backend.

    Pass a batched example tensor or array, a list, tuple or mapping of them.
    Supply custom classes or functions in ``custom_objects`` if they cannot be
    inferred from the registry or model. Only load artifacts you trust, as
    custom objects and Lambda layers can execute Python code.
    """
    if not isinstance(model, keras.Model):
        raise TypeError("model must be a Keras 3 model")
    backend = keras.backend.backend()
    if backend not in ("tensorflow", "torch", "jax"):
        raise ValueError(f"unsupported Keras backend: {backend}")
    sample = named_arrays(inputs, "input")
    style = "mapping" if isinstance(inputs, Mapping) else "single"
    if isinstance(inputs, list | tuple):
        style = "list" if isinstance(inputs, list) else "tuple"
    builder = PyfuncBuilder(
        KerasFunc,
        model_name=manifest_model_name,
        model_version=manifest_model_version,
        model_description=manifest_model_description,
    )
    builder.set_producer_info(
        name=FNNX_PRODUCER_NAME,
        version=get_version("luml"),
        tags=[
            FNNX_PRODUCER_NAME + "::keras:v1",
            FNNX_PRODUCER_NAME + "::kind_tabular:v1",
            *(manifest_extra_producer_tags or []),
        ],
    )
    for name, value in sample.items():
        builder.add_input(_tensor_spec(name, value))
    if len({value.shape[0] for value in sample.values()}) != 1:
        raise ValueError("inputs must have the same batch size")
    builder.set_extra_values(
        {
            "backend": backend,
            "input_style": style,
            "input_dtypes": {name: str(value.dtype) for name, value in sample.items()},
        }
    )
    with tempfile.TemporaryDirectory() as directory:
        model_path = str(Path(directory) / "model.keras")
        objects_path = str(Path(directory) / "custom_objects.pkl")
        model.save(model_path)
        with ZipFile(model_path) as archive:
            names = set(_custom_names(json.loads(archive.read("config.json"))))
        layers = model._flatten_layers()
        candidates = _unique_objects(
            value
            for layer in layers
            for value in vars(layer).values()
            if callable(value) and hasattr(value, "__name__")
        )
        candidates.update(_unique_objects(type(layer) for layer in layers))
        objects = {}
        custom_objects = custom_objects or {}
        for name in sorted(names):
            obj = custom_objects.get(name) or keras.saving.get_registered_object(
                name, module_objects=candidates
            )
            if obj is None:
                raise ValueError(f"Cannot resolve {name!r}. Pass it in custom_objects.")
            objects[name] = obj
        with open(objects_path, "wb") as file:
            cloudpickle.dump(objects, file)
        copy = load_model(model_path, objects_path)
        outputs = run_model(copy, sample, style)
        for name, value in outputs.items():
            builder.add_output(_tensor_spec(name, value))
        packages = ["keras", backend, "cloudpickle", "numpy"]
        # keras imports jax.experimental.sparse, which requires scipy
        if backend == "jax":
            packages.append("scipy")
        add_dependencies(
            builder,
            dependencies,
            extra_dependencies,
            extra_code_modules,
            default_packages=packages,
        )
        builder.add_file(model_path, target_path="model.keras")
        builder.add_file(objects_path, target_path="custom_objects.pkl")
        path = path or f"keras_model_{get_epoch()}.luml"
        builder.save(path)
    return ModelReference(path)
