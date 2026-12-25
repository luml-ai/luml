import json
import tempfile
from collections.abc import Mapping
from contextlib import nullcontext, suppress
from pathlib import Path
from typing import Any, Literal

import cloudpickle
import numpy as np
import torch
from fnnx.extras.pydantic_models.manifest import NDJSON
from torch import nn
from torch._subclasses.fake_tensor import FakeTensorMode

from luml._constants import FNNX_PRODUCER_NAME
from luml.artifacts.model import ModelReference
from luml.experiments._distributions import histogram
from luml.integrations.torch.packaging._templates.pyfunc import (
    TorchFunc,
    run_model,
    tensor_outputs,
)
from luml.utils.imports import get_version
from luml.utils.packaging import PyfuncBuilder, add_dependencies
from luml.utils.time import get_epoch


def _sample(inputs: Any) -> tuple[dict[str, torch.Tensor], str]:  # noqa: ANN401
    if isinstance(inputs, Mapping):
        values, style = dict(inputs), "mapping"
    elif isinstance(inputs, tuple):
        values, style = {f"input_{i}": value for i, value in enumerate(inputs)}, "tuple"
    else:
        values, style = {"input": inputs}, "single"
    if not values or not all(isinstance(name, str) and name for name in values):
        raise ValueError("inputs must have nonempty string names")
    tensors = {}
    for name, value in values.items():
        if not isinstance(value, torch.Tensor | np.ndarray):
            raise TypeError("inputs must be tensors or numpy arrays")
        tensor = torch.as_tensor(value).detach().to("cpu").clone()
        if tensor.ndim == 0 or tensor.shape[0] == 0:
            raise ValueError("inputs must have a nonempty batch dimension")
        tensors[name] = tensor
    if len({value.shape[0] for value in tensors.values()}) != 1:
        raise ValueError("inputs must have the same batch size")
    return tensors, style


def _add_tensor(
    builder: PyfuncBuilder, name: str, tensor: torch.Tensor, *, output: bool
) -> None:
    if tensor.ndim == 0:
        raise ValueError("inputs and outputs must have a batch dimension")
    if tensor.dtype == torch.bool:
        dtype = "bool"
    elif tensor.is_floating_point():
        dtype = "float"
    elif tensor.dtype in (
        torch.uint8,
        torch.int8,
        torch.int16,
        torch.int32,
        torch.int64,
    ):
        dtype = "int"
    else:
        raise TypeError(f"unsupported tensor dtype: {tensor.dtype}")
    add = builder.add_output if output else builder.add_input
    add(
        NDJSON(
            name=name,
            content_type="NDJSON",
            dtype=f"Array[{dtype}]",
            shape=["batch", *tensor.shape[1:]],
        )
    )


def _check_other_device(path: str, sample: dict, style: str) -> None:
    devices = ("cuda", "meta") if torch.cuda.is_available() else ("meta",)
    for device in devices:
        try:
            # fake tensors validate devices even where meta kernels accept a mismatch
            with (
                FakeTensorMode(allow_non_fake_inputs=True)
                if device == "meta"
                else nullcontext()
            ):
                _run_copy(path, sample, style, device)
            return
        except torch.cuda.OutOfMemoryError:
            if device == "cuda":
                continue
        except Exception as exc:
            message = str(exc).lower()
            if "device" in message and any(
                term in message
                for term in (
                    "expected device",
                    "same device",
                    "device mismatch",
                    "found two different devices",
                )
            ):
                raise ValueError(
                    "model creates tensors on a fixed device; create tensors on the "
                    "device of the input or of a parameter"
                ) from exc
            if device == "cuda":
                raise
            # unsupported and data-dependent meta operations are inconclusive


def _run_copy(path: str, sample: dict, style: str, device: str) -> dict:
    model = torch.load(path, map_location=device, weights_only=False)
    model.eval()
    with torch.inference_mode():
        return tensor_outputs(
            run_model(
                model,
                {name: value.to(device).clone() for name, value in sample.items()},
                style,
            )
        )


def _export(path: str, sample: dict, style: str, outputs: dict, target: str) -> None:
    model = torch.load(path, map_location="cpu", weights_only=False)
    if any(module.training for module in model.modules()):
        raise ValueError(
            "format='exported' requires the model and every submodule "
            "to be in eval mode"
        )
    batch = next(iter(sample.values())).shape[0]
    second = {name: torch.cat((value, value[:1])) for name, value in sample.items()}
    # export cannot generalize a dimension whose example size is one
    # The original sample is also used for the fixed-shape preview graph.
    example = second if batch == 1 else {name: x.clone() for name, x in sample.items()}
    dimension = torch.export.Dim("batch", min=1)
    shapes = {name: {0: dimension} for name in example}
    try:
        program = torch.export.export(
            model,
            () if style == "mapping" else tuple(example.values()),
            kwargs=example if style == "mapping" else None,
            dynamic_shapes=shapes if style == "mapping" else tuple(shapes.values()),
        )
        exported = program.module()
        with torch.inference_mode():
            for values, expected in (
                (sample, outputs),
                (second, tensor_outputs(run_model(model, second, style))),
            ):
                actual = tensor_outputs(run_model(exported, values, style))
                if actual.keys() != expected.keys():
                    raise ValueError(
                        "exported output names differ from the original model"
                    )
                for name in expected:
                    torch.testing.assert_close(actual[name], expected[name])
        # keep example shapes without bundling the sample values
        for value in example.values():
            value.zero_()
        torch.export.save(program, target)
    except Exception as exc:
        raise ValueError(
            "model export failed: requires a dynamic batch dimension and matching "
            "outputs on two batch sizes"
        ) from exc


def save_torch(
    model: nn.Module,
    inputs: Any,  # noqa: ANN401
    path: str | None = None,
    *,
    format: Literal["module", "exported"] = "module",  # noqa: A002
    dependencies: Literal["default", "all"] | list[str] = "default",
    extra_dependencies: list[str] | None = None,
    extra_code_modules: list[str] | Literal["auto"] | None = "auto",
    manifest_model_name: str | None = None,
    manifest_model_version: str | None = None,
    manifest_model_description: str | None = None,
    manifest_extra_producer_tags: list[str] | None = None,
) -> ModelReference:
    """Package a PyTorch module for CPU or CUDA inference without changing it.

    ``inputs`` is a sample tensor/array, a tuple of positional tensors/arrays,
    or a mapping of keyword arguments. Inputs and outputs have a batch dimension.
    Local module source is bundled by default; script and notebook classes travel
    by value. ``format='exported'`` requires eval mode and verifies a dynamic batch
    on two sizes. Both formats pin the installed torch public version exactly.
    The host selects ``cpu`` or ``cuda``; the artifact records no training device.
    """
    if format not in ("module", "exported"):
        raise ValueError("format must be 'module' or 'exported'")
    if not isinstance(model, nn.Module):
        raise TypeError("model must be a torch.nn.Module")
    from torch._dynamo.eval_frame import OptimizedModule

    while isinstance(
        model, nn.DataParallel | nn.parallel.DistributedDataParallel | OptimizedModule
    ):
        model = model._orig_mod if isinstance(model, OptimizedModule) else model.module
    if isinstance(model, torch.jit.ScriptModule):
        raise TypeError(
            "TorchScript ScriptModule is not supported; pass an eager torch.nn.Module"
        )
    sample, style = _sample(inputs)
    builder = PyfuncBuilder(
        TorchFunc,
        model_name=manifest_model_name,
        model_version=manifest_model_version,
        model_description=manifest_model_description,
    )
    builder.set_producer_info(
        name=FNNX_PRODUCER_NAME,
        version=get_version("luml"),
        tags=[
            FNNX_PRODUCER_NAME + "::torch:v1",
            FNNX_PRODUCER_NAME + "::kind_tabular:v1",
            *(manifest_extra_producer_tags or []),
        ],
    )
    for name, value in sample.items():
        _add_tensor(builder, name, value, output=False)
    add_dependencies(
        builder,
        dependencies,
        extra_dependencies,
        extra_code_modules if format == "module" else None,
        default_packages=["torch", "cloudpickle", "numpy"],
    )
    builder.set_extra_values(
        {
            "format": format,
            "input_style": style,
            "input_dtypes": {
                name: str(value.dtype).removeprefix("torch.")
                for name, value in sample.items()
            },
        }
    )
    with tempfile.TemporaryDirectory() as directory:
        module_path = str(Path(directory) / "model.pt")
        torch.save(model, module_path, pickle_module=cloudpickle)
        try:
            outputs = _run_copy(module_path, sample, style, "cpu")
        except Exception as exc:
            raise ValueError("model must run on CPU with the sample inputs") from exc
        _check_other_device(module_path, sample, style)
        for name, value in outputs.items():
            _add_tensor(builder, name, value, output=True)
        if format == "exported":
            exported_path = str(Path(directory) / "model.pt2")
            _export(module_path, sample, style, outputs, exported_path)
            builder.add_file(exported_path, target_path="model.pt2")
        else:
            builder.add_file(module_path, target_path="model.pt")
        layers = []
        initialized = (
            (name, p)
            for name, p in model.named_parameters()
            if not nn.parameter.is_lazy(p)
        )
        for name, parameter in initialized:
            tensor = parameter.detach().cpu().to_dense()
            tensor = tensor.abs() if tensor.is_complex() else tensor
            values = tensor.to(dtype=torch.float64, copy=True).numpy()
            bins = histogram(values)
            values = (
                values[np.isfinite(values)]
                if bins.nan_count or bins.inf_count
                else values
            )
            # Scale before squaring so finite extremes still give JSON numbers.
            scale = max(abs(bins.min or 0), abs(bins.max or 0)) or 1
            values /= scale
            layers.append(
                {
                    "name": name,
                    "shape": list(parameter.shape),
                    "parameters": parameter.numel(),
                    "mean": float(values.mean() * scale) if values.size else None,
                    "std": float(values.std() * scale) if values.size else None,
                    "min": bins.min,
                    "max": bins.max,
                    "counts": bins.counts,
                }
            )
        builder.add_metadata(
            FNNX_PRODUCER_NAME + "::weights_summary:v1",
            {},
            files={
                "weights_summary.json": json.dumps({"layers": layers}, allow_nan=False)
            },
        )
        # Graph capture is optional, even when dynamic export succeeded.
        with suppress(Exception):
            from luml.integrations.torch.packaging._graph import capture_graph

            graph = capture_graph(module_path, sample, style, outputs)
            builder.add_metadata(
                FNNX_PRODUCER_NAME + "::model_graph:v1",
                {},
                files={"model_graph.json": json.dumps(graph)},
            )
        path = path or f"torch_model_{get_epoch()}.luml"
        builder.save(path)
    return ModelReference(path)
