import os
import sys
import threading
from collections.abc import Mapping
from contextlib import nullcontext, suppress
from typing import Any

import cloudpickle
import numpy as np
from fnnx.variants.pyfunc import SyncPyFunc

_load_lock = threading.RLock()


def resolve_device(context: Any) -> str:  # noqa: ANN401
    accelerator = context.accelerator
    device = (
        accelerator
        if isinstance(accelerator, str)
        else getattr(accelerator, "accelerator", None)
    )
    if device not in ("cpu", "cuda"):
        raise ValueError("accelerator must be exactly 'cpu' or 'cuda'")
    return device


def configure_device(backend: str, device: str) -> None:
    error = (
        "CUDA requested but unavailable in this environment. "
        f"Install the GPU build of {backend} and make a GPU visible."
    )
    if backend == "tensorflow":
        import tensorflow as tf

        # an already initialized TensorFlow rejects these settings; the model is
        # still placed by the keras.device scope around loading and inference
        if device == "cpu":
            with suppress(RuntimeError):
                tf.config.set_visible_devices([], "GPU")
        else:
            gpus = tf.config.get_visible_devices("GPU")
            if not gpus:
                raise ValueError(error)
            for gpu in gpus:
                with suppress(RuntimeError):
                    tf.config.experimental.set_memory_growth(gpu, True)
    elif backend == "torch" and device == "cuda":
        import torch

        if not torch.cuda.is_available():
            raise ValueError(error)
    elif backend == "jax" and device == "cuda":
        import jax

        try:
            gpus = jax.devices("gpu")
        except RuntimeError as exc:
            raise ValueError(error) from exc
        if not gpus:
            raise ValueError(error)


def load_model(path: str, objects_path: str) -> Any:  # noqa: ANN401
    import keras

    with open(objects_path, "rb") as file:
        custom_objects = cloudpickle.load(file)
    # keras merges the global registry last when deserializing nested layers
    with _load_lock, keras.saving.custom_object_scope(custom_objects):
        registry = keras.saving.get_custom_objects()
        previous = {key: registry[key] for key in custom_objects if key in registry}
        try:
            registry.update({key: custom_objects[key] for key in previous})
            return keras.saving.load_model(
                path, custom_objects=custom_objects, compile=False, safe_mode=False
            )
        finally:
            registry.update(previous)


def named_arrays(values: Any, prefix: str) -> dict[str, np.ndarray]:  # noqa: ANN401
    import keras

    if isinstance(values, Mapping):
        items = dict(values)
    elif isinstance(values, list | tuple):
        items = {f"{prefix}_{i}": value for i, value in enumerate(values)}
    else:
        items = {prefix: values}
    if not items or not all(isinstance(name, str) and name for name in items):
        raise ValueError(f"{prefix}s must have nonempty string names")
    arrays = {}
    for name, value in items.items():
        if not isinstance(value, np.ndarray) and not keras.ops.is_tensor(value):
            raise TypeError(f"{prefix}s must be tensors or numpy arrays")
        arrays[name] = keras.ops.convert_to_numpy(value).copy()
    return arrays


def run_model(model: Any, inputs: dict, style: str) -> dict:  # noqa: ANN401
    import keras

    scope = nullcontext()
    if keras.backend.backend() == "torch":
        import torch

        scope = torch.no_grad()
    with scope:
        if style == "single":
            sample = inputs["input"]
        elif style == "tuple":
            sample = tuple(inputs.values())
        elif style == "list":
            sample = list(inputs.values())
        else:
            sample = inputs
        return named_arrays(model(sample, training=False), "output")


class KerasFunc(SyncPyFunc):
    def warmup(self) -> None:
        context = self.fnnx_context
        device = resolve_device(context)
        backend = context.get_value("backend")
        if backend not in ("tensorflow", "torch", "jax"):
            raise ValueError(f"unsupported Keras backend: {backend}")
        if "keras" in sys.modules:
            current = sys.modules["keras"].backend.backend()
            if current != backend:
                raise ValueError(
                    f"Keras already imported with backend {current}, "
                    f"expected {backend}. "
                    "Load the model in a fresh process."
                )
        os.environ["KERAS_BACKEND"] = backend
        configure_device(backend, device)
        import keras

        self.device = "gpu:0" if device == "cuda" else "cpu"
        self.style = context.get_value("input_style")
        self.dtypes = context.get_value("input_dtypes")
        self._lock = threading.Lock()
        with keras.device(self.device):
            self.model = load_model(
                context.get_filepath("model.keras"),
                context.get_filepath("custom_objects.pkl"),
            )

    def compute(self, inputs: dict, dynamic_attributes: dict) -> dict:
        import keras

        with self._lock, keras.device(self.device):
            sample = {
                name: np.asarray(inputs[name], dtype=dtype)
                for name, dtype in self.dtypes.items()
            }
            return run_model(self.model, sample, self.style)
