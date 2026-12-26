"""Summarize arrays and model parameters without importing a training framework."""

import math
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

_BINS = 64
# Arrays are read in pieces of this many values.
_CHUNK = 1 << 20


@dataclass
class Histogram:
    min: float | None
    max: float | None
    counts: list[int]
    nan_count: int
    inf_count: int


def _stored(values: Any) -> tuple[Any, int]:  # noqa: ANN401
    """The values to read, and how many zeros a sparse tensor holds without storing."""
    tf = sys.modules.get("tensorflow")
    if tf is not None and isinstance(values, tf.IndexedSlices):
        if values.dense_shape is None:
            return tf.convert_to_tensor(values).numpy(), 0
        # Embedding gradients can repeat an index in one batch: such rows add up.
        rows, positions = tf.unique(values.indices)
        stored = tf.math.unsorted_segment_sum(
            values.values, positions, tf.size(rows)
        ).numpy()
        return stored, math.prod(int(n) for n in values.dense_shape) - stored.size
    if hasattr(values, "detach"):
        values = values.detach().cpu()
        if getattr(values, "is_sparse", False):
            values = values.coalesce()
            stored = values.values()
            return stored, values.numel() - stored.numel()
        if str(getattr(values, "layout", "torch.strided")) != "torch.strided":
            values = values.to_dense()
        return values, 0
    return (values.numpy() if hasattr(values, "numpy") else values), 0


def _pieces(values: Any) -> Iterator[Any]:  # noqa: ANN401
    """Float64 copies of at most `_CHUNK` values, so that no tensor is copied whole."""
    import numpy as np

    if hasattr(values, "detach"):
        if values.is_complex():
            raise TypeError("Expected an array of real numbers")
        flat = values.reshape(-1)
        for start in range(0, flat.shape[0], _CHUNK):
            piece = flat[start : start + _CHUNK]
            if str(piece.dtype) == "torch.bfloat16":
                piece = piece.float()
            yield np.array(piece.numpy(), dtype=np.float64)
        return
    array = np.asarray(values)
    if array.dtype.kind in "cUSmM":
        raise TypeError("Expected an array of real numbers")
    flat = array.reshape(-1)
    for start in range(0, flat.size, _CHUNK):
        yield np.array(flat[start : start + _CHUNK], dtype=np.float64)


def _extent(parts: list[tuple[Any, int]]) -> tuple[int, float, float, int, int]:
    """The count and range of the finite values, then the NaN and infinity counts."""
    import numpy as np

    finite = sum(count for _, count in parts)
    low, high = (0.0, 0.0) if finite else (math.inf, -math.inf)
    nan_count = inf_count = 0
    for values, _ in parts:
        for piece in _pieces(values):
            nans = int(np.count_nonzero(np.isnan(piece)))
            infs = int(np.count_nonzero(np.isinf(piece)))
            nan_count += nans
            inf_count += infs
            if nans or infs:
                piece = piece[np.isfinite(piece)]
            if piece.size:
                finite += piece.size
                low = min(low, float(piece.min()))
                high = max(high, float(piece.max()))
    return finite, low, high, nan_count, inf_count


def histogram(*tensors: object) -> Histogram:
    import numpy as np

    parts = [_stored(tensor) for tensor in tensors]
    finite, low, high, nan_count, inf_count = _extent(parts)
    if not finite:
        return Histogram(None, None, [0] * _BINS, nan_count, inf_count)
    if low == high:
        return Histogram(low, high, [finite], nan_count, inf_count)

    # Normalize the copies so even adjacent floats have distinct bin edges.
    # Halving first keeps opposite extremes from overflowing the span.
    halve = not math.isfinite(high - low)
    lower, upper = (low * 0.5, high * 0.5) if halve else (low, high)

    def binned(piece: Any) -> Any:  # noqa: ANN401
        if nan_count or inf_count:
            piece = piece[np.isfinite(piece)]
        if halve:
            piece *= 0.5
        piece -= lower
        piece /= upper - lower
        return np.histogram(piece, bins=_BINS, range=(0, 1))[0]

    counts = np.zeros(_BINS, dtype=np.int64)
    for values, _ in parts:
        for piece in _pieces(values):
            counts += binned(piece)
    counts += binned(np.zeros(1)) * sum(count for _, count in parts)
    return Histogram(low, high, counts.tolist(), nan_count, inf_count)


def moments(bins: Histogram, *tensors: object) -> tuple[float | None, float | None]:
    """Mean and standard deviation of the finite values that `bins` counts."""
    import numpy as np

    finite = sum(bins.counts)
    if not finite:
        return None, None
    parts = [_stored(tensor) for tensor in tensors]
    # Scale before squaring so finite extremes still give JSON numbers.
    scale = max(abs(bins.min or 0), abs(bins.max or 0)) or 1

    def scaled() -> Iterator[Any]:
        for values, _ in parts:
            for piece in _pieces(values):
                if bins.nan_count or bins.inf_count:
                    piece = piece[np.isfinite(piece)]
                piece /= scale
                yield piece

    mean = sum(float(piece.sum()) for piece in scaled()) / finite
    zeros = sum(count for _, count in parts)
    spread = sum(float(((piece - mean) ** 2).sum()) for piece in scaled())
    spread += zeros * mean**2
    return mean * scale, math.sqrt(spread / finite) * scale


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
