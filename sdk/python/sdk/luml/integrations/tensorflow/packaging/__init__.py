import tempfile
from collections.abc import Mapping, Sequence
from copy import deepcopy
from itertools import chain
from pathlib import Path
from typing import Any, Literal

import tensorflow as tf
from fnnx.extras.pydantic_models.manifest import NDJSON

from luml._constants import FNNX_PRODUCER_NAME
from luml.artifacts.model import ModelReference
from luml.integrations.tensorflow.packaging._templates.pyfunc import TensorFlowFunc
from luml.utils.deps import find_dependencies
from luml.utils.imports import get_version
from luml.utils.packaging import Dependency, PyfuncBuilder, add_dependencies
from luml.utils.time import get_epoch


def _tensor_spec(name: str, spec: tf.TensorSpec) -> NDJSON:
    if spec.shape.rank is None:
        raise ValueError(f"Tensor {name!r} must have a known rank")
    return NDJSON(
        name=name,
        content_type="NDJSON",
        dtype=f"Array[{spec.dtype.name}]",
        shape=[
            size if size is not None else "batch" if i == 0 else "?"
            for i, size in enumerate(spec.shape)
        ],
    )


def _batched(value: tf.Tensor) -> tf.TensorSpec:
    if not value.shape.rank or not value.shape[0]:
        raise ValueError("inputs must have a nonempty batch dimension")
    return tf.TensorSpec([None, *value.shape[1:]], value.dtype)


def _check_tensors(specs: dict, tensors: dict) -> None:
    if tensors.keys() != specs.keys():
        raise ValueError(f"Expected tensors named {list(specs)}, got {list(tensors)}")
    for name, spec in specs.items():
        if not spec.is_compatible_with(tensors[name]):
            raise ValueError(
                f"Tensor {name!r} must have shape {spec.shape} and dtype {spec.dtype}"
            )


def save_tensorflow(  # noqa: C901
    model: Any,  # noqa: ANN401
    inputs: Any = None,  # noqa: ANN401
    signature: str = "serving_default",
    path: str | None = None,
    *,
    function: tf.types.experimental.PolymorphicFunction | None = None,
    dependencies: Literal["default", "all"] | Sequence[str | Dependency] = "default",
    extra_dependencies: Sequence[str | Dependency] | None = None,
    extra_code_modules: list[str] | Literal["auto"] | None = None,
    manifest_model_name: str | None = None,
    manifest_model_version: str | None = None,
    manifest_model_description: str | None = None,
    manifest_extra_producer_tags: list[str] | None = None,
) -> ModelReference:
    """Package one signature of a TensorFlow trackable or SavedModel directory.

    If the signature is missing, pass a batched example tensor or array, a
    sequence of examples or a mapping by input name. The model's __call__ or
    the supplied tf.function is traced with a dynamic batch dimension and
    served as serving_default. Only load SavedModels from trusted sources.
    """
    if extra_code_modules:
        raise ValueError("SavedModels do not support extra_code_modules")
    if not isinstance(signature, str) or not signature:
        raise ValueError("signature must be a nonempty string")
    if isinstance(model, str | Path):
        model = tf.saved_model.load(str(model))
    elif isinstance(model, tf.Module):
        # isolate lazy attributes and trace caches, sharing existing weights
        modules = (model, *model.submodules)
        memo = {
            id(value): value
            for module in modules
            for value in tf.nest.flatten(vars(module))
            if not isinstance(value, tf.__internal__.tracking.TrackableReference)
        }
        if function is not None:
            memo[id(function)] = function
        for module in modules:
            memo[id(module)] = object.__new__(type(module))
        # rebind instance functions with their original tracing options
        for key, value in memo.items():
            if not isinstance(value, tf.types.experimental.PolymorphicFunction):
                continue
            method = value.python_function
            owner = getattr(method, "__self__", None)
            if isinstance(owner, tf.Module) and id(owner) in memo:
                memo[key] = value._clone(method.__get__(memo[id(owner)]))
        for module in modules:
            vars(memo[id(module)]).update(deepcopy(vars(module), memo))
        export = memo[id(model)]
        function = memo.get(id(function), function)
        name = getattr(function, "__name__", None)
        if name and getattr(model, name, None) is function:
            function = getattr(export, name)
        model = export
    missing = f"No signature {signature!r} found. Pass inputs to trace a function."
    available = getattr(model, "signatures", None)
    selected = available.get(signature) if available is not None else None
    if available is not None and selected is None and inputs is None:
        raise ValueError(missing)
    sample = {}
    if inputs is not None:
        if isinstance(inputs, Mapping):
            sample = {name: tf.convert_to_tensor(x) for name, x in inputs.items()}
        else:
            args = inputs if isinstance(inputs, list | tuple) else (inputs,)
            sample = [tf.convert_to_tensor(x) for x in args]
        if available is None and signature == "serving_default":
            # SavedModel implicitly serves a single typed function
            children = tf.train.TrackableView.children(model, save_type="savedmodel")
            candidates = [
                child
                for child in children.values()
                if isinstance(child, tf.types.experimental.ConcreteFunction)
                or (
                    isinstance(child, tf.types.experimental.PolymorphicFunction)
                    and child.input_signature is not None
                )
            ]
            if len(candidates) == 1:
                selected = candidates[0]
                if isinstance(selected, tf.types.experimental.PolymorphicFunction):
                    selected = selected.get_concrete_function()
        if selected is None:
            if function is None and callable(model):
                function = model.__call__
            trace = getattr(function, "get_concrete_function", None)
            if trace is None:
                raise ValueError(
                    "Pass a tf.function or define __call__ as a tf.function"
                )
            if isinstance(sample, dict):
                selected = trace(**{key: _batched(x) for key, x in sample.items()})
            else:
                selected = trace(*[_batched(x) for x in sample])
            signature = "serving_default"
        if isinstance(sample, list):
            positional, _ = selected.structured_input_signature
            if positional:
                names = [s.name for s in positional if isinstance(s, tf.TensorSpec)]
                sample = dict(zip(names, sample, strict=True))

    with tempfile.TemporaryDirectory() as directory:
        signatures = {signature: selected} if selected is not None else None
        tf.saved_model.save(model, directory, signatures=signatures)
        restored = tf.saved_model.load(directory)
        if signature not in restored.signatures:
            raise ValueError(missing)
        serve = restored.signatures[signature]
        graph = serve.graph.as_graph_def()
        nodes = chain(graph.node, *(fn.node_def for fn in graph.library.function))
        if any(
            node.op in {"EagerPyFunc", "PyFunc", "PyFuncStateless"} for node in nodes
        ):
            raise ValueError(
                "tf.py_function and tf.numpy_function cannot be packaged: "
                "SavedModel does not save Python callbacks."
            )
        _, input_specs = serve.structured_input_signature
        output_specs = serve.structured_outputs
        if inputs is not None:
            if isinstance(sample, list):
                sample = dict(zip(input_specs, sample, strict=True))
            _check_tensors(input_specs, sample)
            _check_tensors(output_specs, serve(**sample))

        builder = PyfuncBuilder(
            TensorFlowFunc,
            model_name=manifest_model_name,
            model_version=manifest_model_version,
            model_description=manifest_model_description,
        )
        builder.set_producer_info(
            name=FNNX_PRODUCER_NAME,
            version=get_version("luml"),
            tags=[
                FNNX_PRODUCER_NAME + "::tensorflow:v1",
                FNNX_PRODUCER_NAME + "::kind_tabular:v1",
                *(manifest_extra_producer_tags or []),
            ],
        )
        for name, spec in input_specs.items():
            builder.add_input(_tensor_spec(name, spec))
        for name, spec in output_specs.items():
            builder.add_output(_tensor_spec(name, spec))
        builder.set_extra_values({"signature": signature})
        if dependencies == "all":
            packages, _ = find_dependencies()
            dependencies = [
                dep
                for dep in packages
                if dep.partition("==")[0].lower().replace("_", "-")
                not in {"tensorflow", "tensorflow-cpu"}
            ]
            dependencies.append(f"tensorflow=={tf.__version__}")
        add_dependencies(
            builder,
            dependencies,
            extra_dependencies,
            None,
            default_packages=["tensorflow", "numpy"],
        )
        builder.add_file(directory, target_path="model")
        path = path or f"tensorflow_model_{get_epoch()}.luml"
        builder.save(path)
    return ModelReference(path)
