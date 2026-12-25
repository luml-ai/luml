"""Summarize arrays and model parameters without importing a training framework."""

import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

_BINS = 64


@dataclass
class Histogram:
    min: float | None
    max: float | None
    counts: list[int]
    nan_count: int
    inf_count: int


def _tensor_values(values: Any) -> object:  # noqa: ANN401
    # Embedding gradients can be sparse, with repeated indices in one batch.
    tf = sys.modules.get("tensorflow")
    if tf is not None and isinstance(values, tf.IndexedSlices):
        values = tf.convert_to_tensor(values)
    if hasattr(values, "detach"):
        values = values.detach().cpu()
        if getattr(values, "is_sparse", False):
            values = values.to_dense()
        if str(getattr(values, "dtype", None)) == "torch.bfloat16":
            values = values.float()
    return values.numpy() if hasattr(values, "numpy") else values


def histogram(*tensors: object) -> Histogram:
    import numpy as np

    values = np.concatenate([_tensor_values(t) for t in tensors], axis=None)
    if values.dtype.kind in "cUSmM":
        raise TypeError("Expected an array of real numbers")
    values = values.astype(np.float64, copy=False)
    nan_count = int(np.count_nonzero(np.isnan(values)))
    inf_count = int(np.count_nonzero(np.isinf(values)))
    if nan_count or inf_count:
        values = values[np.isfinite(values)]
    if not values.size:
        return Histogram(None, None, [0] * _BINS, nan_count, inf_count)
    low, high = float(values.min()), float(values.max())
    if low == high:
        counts = [values.size]
    else:
        # Normalize the copy so even adjacent floats have distinct bin edges.
        # Halving first keeps opposite extremes from overflowing the span.
        lower, upper = low, high
        if not np.isfinite(upper - lower):
            values *= 0.5
            lower, upper = low * 0.5, high * 0.5
        values -= lower
        values /= upper - lower
        counts = np.histogram(values, bins=_BINS, range=(0, 1))[0].tolist()
    return Histogram(low, high, counts, nan_count, inf_count)


def _keras_layers(model: Any, prefix: str = "") -> Iterator[tuple[str, list]]:  # noqa: ANN401
    for layer in model.layers:
        name = prefix + layer.name
        if getattr(layer, "layers", None):
            yield from _keras_layers(layer, name + ".")
        elif layer.weights:
            yield name, layer.weights


def model_histograms(
    model: Any,  # noqa: ANN401
    layers: Iterable[str] | None,
    gradients: Iterable[object] | None,
) -> dict[str, Histogram]:
    return {
        key: histogram(*tensors)
        for key, tensors in model_distribution_tensors(model, layers, gradients)
    }


def model_distribution_tensors(
    model: Any,  # noqa: ANN401
    layers: Iterable[str] | None,
    gradients: Iterable[object] | None,
) -> Iterator[tuple[str, list]]:
    selected = None if layers is None else set(layers)
    supplied = {}
    if hasattr(model, "layers") and hasattr(model, "trainable_variables"):
        # TensorFlow's GradientTape returns gradients separately from the variables.
        if gradients is not None:
            supplied = dict(
                zip(map(id, model.trainable_variables), gradients, strict=True)
            )
        parameters = dict(_keras_layers(model))
    elif hasattr(model, "named_parameters"):
        if gradients is not None:
            raise ValueError("PyTorch gradients are read directly from parameters")
        parameters = {}
        for path, parameter in model.named_parameters():
            name = path.rpartition(".")[0] or type(model).__name__
            parameters.setdefault(name, []).append(parameter)
    else:
        raise TypeError("Expected a PyTorch or Keras model")

    for name, weights in parameters.items():
        if selected is not None and name not in selected:
            continue
        yield f"weights/{name}", weights
        grads = [
            supplied[id(w)]
            if id(w) in supplied
            else getattr(getattr(w, "value", w), "grad", None)
            for w in weights
        ]
        available = [g for g in grads if g is not None]
        if available:
            yield f"gradients/{name}", available
