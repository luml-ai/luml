import re
import tempfile
import warnings
from pathlib import Path
from typing import Literal

import onnx
import onnxruntime
from fnnx.extras.builder import OnnxBuilder
from fnnx.extras.pydantic_models.manifest import NDJSON

from luml._constants import FNNX_PRODUCER_NAME
from luml.artifacts.model import ModelReference
from luml.utils.deps import find_dependencies
from luml.utils.imports import get_version
from luml.utils.packaging import accelerator_tags, add_dependencies, strip_local_version
from luml.utils.time import get_epoch


def _tensor_spec(value: onnx.ValueInfoProto, name: str | None = None) -> NDJSON:
    tensor = value.type.tensor_type
    dtypes: dict[int, str] = {
        onnx.TensorProto.FLOAT: "float32",
        onnx.TensorProto.DOUBLE: "float64",
        onnx.TensorProto.INT32: "int32",
        onnx.TensorProto.INT64: "int64",
        onnx.TensorProto.BOOL: "bool",
        onnx.TensorProto.STRING: "string",
    }
    if not value.type.HasField("tensor_type") or tensor.elem_type not in dtypes:
        raise ValueError(f"unsupported ONNX type for `{value.name}`")
    if not tensor.HasField("shape"):
        raise ValueError(f"ONNX tensor `{value.name}` must declare its rank")
    return NDJSON(
        name=name or value.name,
        content_type="NDJSON",
        dtype=f"Array[{dtypes[tensor.elem_type]}]",
        shape=[
            # exporters also write a dynamic dimension as a negative size
            dim.dim_value
            if dim.HasField("dim_value") and dim.dim_value >= 0
            else dim.dim_param or "?"
            for dim in tensor.shape.dim
        ],
    )


def _check_loads(model_path: str, runtime_version: str) -> None:
    # onnx can write a newer IR version or opset than the pinned runtime reads
    options = onnxruntime.SessionOptions()
    options.graph_optimization_level = (
        onnxruntime.GraphOptimizationLevel.ORT_DISABLE_ALL
    )
    try:
        onnxruntime.InferenceSession(
            model_path, options, providers=["CPUExecutionProvider"]
        )
    except Exception as error:
        raise ValueError(
            f"onnxruntime=={runtime_version}, which the artifact pins, cannot "
            f"load the model: {error}"
        ) from error


def _validate_cuda_runtime(runtime_version: str, cuda_runtime: str) -> None:
    # https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html
    release = tuple(int(part) for part in runtime_version.split(".")[:2])
    expected = None
    if (1, 21) <= release < (1, 27):
        expected = "12.8"
    elif (1, 27) <= release < (1, 33):
        expected = "13.0"
    elif release >= (1, 33):
        warnings.warn(
            f"The CUDA build of onnxruntime-gpu=={runtime_version} is not known "
            f"to this version of luml; CUDA runtime {cuda_runtime!r} is "
            "declared unchecked",
            stacklevel=3,
        )
        return
    if cuda_runtime != expected:
        raise ValueError(
            f"CUDA runtime {cuda_runtime!r} is not the documented PyPI build "
            f"for onnxruntime-gpu=={runtime_version}; "
            f"expected {expected or 'ONNX Runtime 1.21 or later'}"
        )


def save_onnx(
    model: str | Path | onnx.ModelProto,
    path: str | None = None,
    *,
    cuda_runtime: str | None = None,
    dependencies: Literal["default", "all"] | list[str] = "default",
    extra_dependencies: list[str] | None = None,
    extra_code_modules: list[str] | Literal["auto"] | None = None,
    manifest_model_name: str | None = None,
    manifest_model_version: str | None = None,
    manifest_model_description: str | None = None,
    manifest_extra_producer_tags: list[str] | None = None,
) -> ModelReference:
    """Package an ONNX file or ModelProto as a portable fnnx pipeline.

    Tensor names, element types and dimensions come from the graph. External
    tensor files are bundled. No Python source or conversion is required.
    The environment always declares CPU and CUDA inference dependencies,
    including CUDA and cuDNN runtime libraries. Pass ``cuda_runtime`` to add
    CUDA accelerator tags; it must match the documented default PyPI build
    for the installed ONNX Runtime version. A version newer than the ones
    known here is declared unchecked, with a warning.
    ``dependencies`` and ``extra_dependencies`` customize the other packages;
    ONNX Runtime is always pinned separately for each accelerator.
    The installed ONNX Runtime must load the model, because the artifact
    pins that version. A negative dimension is declared as dynamic. An output
    that has the name of an input is declared as ``<name>_output``.
    ``extra_code_modules`` exists for ``tracker.log_model`` and must be empty.
    """
    if not isinstance(model, str | Path | onnx.ModelProto):
        raise TypeError("model must be an ONNX file path or onnx.ModelProto")
    runtime_version = strip_local_version(get_version("onnxruntime"))
    tags = accelerator_tags(cuda_runtime)
    if cuda_runtime is not None:
        _validate_cuda_runtime(runtime_version, cuda_runtime)
    if dependencies == "all":
        dependencies, _ = find_dependencies()
    runtime_package = re.compile(r"(?i)^onnxruntime(?:[-_.]gpu)?(?=[\s\[<>=!~;]|$)")
    if dependencies != "default":
        dependencies = [
            dep for dep in dependencies if not runtime_package.match(dep.lstrip())
        ]
    extra_dependencies = [
        dep
        for dep in extra_dependencies or []
        if not runtime_package.match(dep.lstrip())
    ]
    with tempfile.TemporaryDirectory() as directory:
        if isinstance(model, onnx.ModelProto):
            model_path = str(Path(directory) / "model.onnx")
            Path(model_path).write_bytes(model.SerializeToString())
        else:
            model_path = str(model)
        builder = OnnxBuilder(
            model_path,
            model_name=manifest_model_name,
            model_version=manifest_model_version,
            model_description=manifest_model_description,
        )
        builder.set_producer_info(
            name=FNNX_PRODUCER_NAME,
            version=get_version("luml"),
            tags=[
                FNNX_PRODUCER_NAME + "::onnx:v1",
                FNNX_PRODUCER_NAME + "::kind_tabular:v1",
                *tags,
                *(manifest_extra_producer_tags or []),
            ],
        )
        graph = onnx.load_model(model_path, load_external_data=False).graph
        initializers = {tensor.name for tensor in graph.initializer}
        names = {value.name for value in [*graph.input, *graph.output]}
        declared: set[str] = set()
        for value in graph.input:
            if value.name not in initializers:
                builder.add_input(_tensor_spec(value))
                declared.add(value.name)
        for value in graph.output:
            # outputs bind by position, and an artifact's names are unique
            name = value.name
            while name in declared or (name != value.name and name in names):
                name += "_output"
            builder.add_output(_tensor_spec(value, name))
            declared.add(name)
        add_dependencies(
            builder,
            dependencies,
            extra_dependencies,
            extra_code_modules,
            default_packages=["numpy"],
        )
        builder.add_runtime_dependency(
            f"onnxruntime=={runtime_version}", accelerator=["cpu"]
        )
        builder.add_runtime_dependency(
            f"onnxruntime-gpu[cuda,cudnn]=={runtime_version}", accelerator=["cuda"]
        )
        _check_loads(model_path, runtime_version)
        path = path or f"onnx_model_{get_epoch()}.luml"
        builder.save(path)
    return ModelReference(path)
