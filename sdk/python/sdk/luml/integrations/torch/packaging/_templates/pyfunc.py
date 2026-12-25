import threading
from collections.abc import Mapping
from typing import Any

import numpy as np
import torch
from fnnx.utils import to_thread
from fnnx.variants.pyfunc import PyFunc


def resolve_device(context: Any) -> str:  # noqa: ANN401
    accelerator = context.accelerator
    device = (
        accelerator
        if isinstance(accelerator, str)
        else getattr(accelerator, "accelerator", None)
    )
    if device not in ("cpu", "cuda"):
        raise ValueError("accelerator must be exactly 'cpu' or 'cuda'")
    if device == "cuda" and not torch.cuda.is_available():
        raise ValueError("CUDA was requested but CUDA is not available")
    return device


def tensor_outputs(outputs: Any) -> dict[str, torch.Tensor]:  # noqa: ANN401
    if isinstance(outputs, Mapping):
        result = dict(outputs)
    elif isinstance(outputs, tuple):
        result = {f"output_{i}": value for i, value in enumerate(outputs)}
    else:
        result = {"output": outputs}
    if not result or not all(
        isinstance(name, str) and name and isinstance(value, torch.Tensor)
        for name, value in result.items()
    ):
        raise TypeError(
            "model outputs must be a tensor, tuple of tensors, or mapping of tensors"
        )
    return result


def run_model(model: Any, tensors: dict, input_style: str) -> Any:  # noqa: ANN401
    if input_style == "mapping":
        return model(**tensors)
    return model(*tensors.values())


class TorchFunc(PyFunc):
    def warmup(self) -> None:
        self.device = resolve_device(self.fnnx_context)
        self.input_style = self.fnnx_context.get_value("input_style")
        self.input_dtypes = self.fnnx_context.get_value("input_dtypes")
        model_format = self.fnnx_context.get_value("format")
        path = self.fnnx_context.get_filepath(
            "model.pt" if model_format == "module" else "model.pt2"
        )
        if path is None:
            raise ValueError("packaged torch model not found in fnnx context")
        if model_format == "module":
            self.model = torch.load(path, map_location=self.device, weights_only=False)
            self.model.eval()
        else:
            from torch.export.passes import move_to_device_pass

            program = torch.export.load(path)
            self.model = move_to_device_pass(program, self.device).module()
        self._lock = threading.Lock()

    def compute(self, inputs: dict, dynamic_attributes: dict) -> dict:
        with self._lock, torch.inference_mode():
            tensors = {
                name: torch.as_tensor(
                    np.asarray(inputs[name]),
                    dtype=getattr(torch, dtype),
                    device=self.device,
                )
                for name, dtype in self.input_dtypes.items()
            }
            outputs = run_model(self.model, tensors, self.input_style)
            result = {}
            for name, value in tensor_outputs(outputs).items():
                value = value.detach().to("cpu", copy=True)
                if value.is_floating_point() and value.dtype not in (
                    torch.float16,
                    torch.float32,
                    torch.float64,
                ):
                    value = value.float()
                result[name] = value.numpy()
            return result

    async def compute_async(self, inputs: dict, dynamic_attributes: dict) -> dict:
        return await to_thread(
            self.fnnx_context.executor, self.compute, inputs, dynamic_attributes
        )
