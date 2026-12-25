import json
import tempfile
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal
from zipfile import ZipFile

import cloudpickle
import keras
import numpy as np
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
from luml.utils.packaging import (
    Dependency,
    PyfuncBuilder,
    add_dependencies,
    strip_local_version,
)
from luml.utils.time import get_epoch

# the default PyPI builds of these backends run on CPU only
_CUDA_EXTRAS = {"tensorflow": "and-cuda", "jax": "cuda12"}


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


def _resolve_objects(
    model: keras.Model, names: set[str], custom_objects: dict[str, Any]
) -> tuple[dict[str, Any], bool]:
    """Return the objects to load with, and whether one replaces the model's own."""
    layers = model._flatten_layers()
    candidates = _unique_objects(
        value
        for layer in layers
        for value in vars(layer).values()
        if callable(value) and hasattr(value, "__name__")
    )
    candidates.update(_unique_objects(type(layer) for layer in layers))
    # custom code may look up names that the model config does not show
    objects = dict(custom_objects)
    replaced = False
    for name in sorted(names):
        found = keras.saving.get_registered_object(name, module_objects=candidates)
        obj = custom_objects.get(name, found)
        if obj is None:
            raise ValueError(f"Cannot resolve {name!r}. Pass it in custom_objects.")
        objects[name] = obj
        replaced = replaced or (found is not None and obj is not found)
    return objects, replaced


def _dump_objects(objects: dict[str, Any], path: str) -> None:
    try:
        data = cloudpickle.dumps(objects)
    except Exception as error:
        failed = []
        for name, value in objects.items():
            try:
                cloudpickle.dumps(value)
            except Exception:
                failed.append(name)
        raise ValueError(f"Cannot pickle custom_objects: {failed}") from error
    Path(path).write_bytes(data)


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


def _same_outputs(actual: dict, expected: dict) -> bool:
    if actual.keys() != expected.keys():
        return False
    for name, value in expected.items():
        other = actual[name]
        if other.shape != value.shape or other.dtype != value.dtype:
            return False
        if value.dtype.kind == "f" or value.dtype.name == "bfloat16":
            if not np.allclose(
                other.astype(np.float64),
                value.astype(np.float64),
                rtol=1e-3,
                atol=1e-5,
                equal_nan=True,
            ):
                return False
        elif not np.array_equal(other, value):
            return False
    return True


def _check_copy(model: keras.Model, sample: dict, style: str, outputs: dict) -> None:
    def run() -> dict:
        return run_model(model, {k: v.copy() for k, v in sample.items()}, style)

    # an inference call may still advance random seeds or custom state
    state = [(v, keras.ops.copy(v.value)) for v in model.non_trainable_variables]
    try:
        expected = run()
        if _same_outputs(outputs, expected):
            return
        # a model that is random at inference cannot be compared by its outputs;
        # the seeds must stay advanced here, or the second run repeats the first
        if not _same_outputs(run(), expected):
            return
    finally:
        for variable, value in state:
            variable.assign(value)
    raise ValueError(
        "The reloaded model does not reproduce the outputs of the original on the "
        "sample inputs. A custom object may share a name with a Keras built-in: "
        "rename it or register it with keras.saving.register_keras_serializable(). "
        "Also check that the model is built and that get_config() of each custom "
        "layer returns all of its arguments."
    )


def save_keras(
    model: keras.Model,
    inputs: Any,  # noqa: ANN401
    custom_objects: dict[str, Any] | None = None,
    path: str | None = None,
    *,
    dependencies: Literal["default", "all"] | Sequence[str | Dependency] = "default",
    extra_dependencies: Sequence[str | Dependency] | None = None,
    extra_code_modules: list[str] | Literal["auto"] | None = "auto",
    manifest_model_name: str | None = None,
    manifest_model_version: str | None = None,
    manifest_model_description: str | None = None,
    manifest_extra_producer_tags: list[str] | None = None,
) -> ModelReference:
    """Package a Keras 3 model for inference on its current backend.

    Pass a batched example tensor or array, a list, tuple or mapping of them.
    Supply custom classes or functions in ``custom_objects`` if they cannot be
    inferred from the registry or model. The reloaded copy must reproduce the
    outputs of ``model`` on the sample, unless ``custom_objects`` replaces an
    object the model uses. The default dependencies add the CUDA 12 build of
    TensorFlow or JAX in CUDA environments. With other ``dependencies``, declare
    ``tensorflow[and-cuda]`` or ``jax[cuda12]`` yourself. Only load
    artifacts you trust, as custom objects and Lambda layers can execute Python code.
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
        objects, replaced = _resolve_objects(model, names, custom_objects or {})
        _dump_objects(objects, objects_path)
        copy = load_model(model_path, objects_path)
        outputs = run_model(copy, sample, style)
        # an explicit replacement may change the outputs on purpose
        if not replaced:
            _check_copy(model, sample, style, outputs)
        for name, value in outputs.items():
            builder.add_output(_tensor_spec(name, value))
        packages = ["keras", backend, "cloudpickle", "numpy"]
        # keras imports jax.experimental.sparse, which requires scipy
        if backend == "jax":
            packages.append("scipy")
        extra_dependencies = list(extra_dependencies or [])
        if dependencies == "default" and backend in _CUDA_EXTRAS:
            version = strip_local_version(get_version(backend))
            extra_dependencies.append(
                Dependency(
                    f"{backend}[{_CUDA_EXTRAS[backend]}]=={version}",
                    accelerators=["cuda"],
                )
            )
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
