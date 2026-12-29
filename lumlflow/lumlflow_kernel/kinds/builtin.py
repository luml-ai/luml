"""The kinds every flow starts with.

Every serde library here imports lazily, inside the method that needs it, so a
flow that never returns a frame never pays for pyarrow — and the kernel keeps
its stdlib-only import rule. Matchers ask `sys.modules` before they ask
`isinstance`: a value of pandas' `DataFrame` cannot exist unless the cell that
made it imported pandas, so a matcher never has to import a library to rule it
out.

Serialization is deterministic on purpose. Content hashes decide whether
downstream cells rerun (early cutoff compares them per output), so a format
that stamped a timestamp into the bytes — a zip archive, say — would report a
change on every rematerialization of an unchanged value.
"""

from __future__ import annotations

import json
import pickle
import sys
from itertools import groupby
from pathlib import Path, PurePath
from typing import Any

from lumlflow_kernel.cas import hash_bytes
from lumlflow_kernel.kinds import preview
from lumlflow_kernel.kinds.preview import Block
from lumlflow_kernel.tracker import ExperimentRef

FRAME = "frame"
FILE = "file"
CHECKPOINT = "checkpoint"
EXPERIMENT = "experiment"
METRIC = "metric"
EVAL = "eval"
PLOT = "plot"
NOTE = "note"
PICKLE = "pickle"

_PICKLE_PROTOCOL = 4
_PLOT_DPI = 72
_VEGA_MARKS = ("mark", "marks", "layer")
_FRAME_FLAVOR_METADATA = b"lumlflow.frame_flavor"


def asset_types() -> list[Any]:
    return [
        FileKind(),
        PlotKind(),
        FrameKind(),
        CheckpointKind(),
        ExperimentKind(),
        MetricKind(),
        EvalKind(),
        NoteKind(),
        PickleKind(),
    ]


class FileKind:
    kind = FILE
    priority = 20
    python_types = ("pathlib.Path",)

    def matches(self, value: Any) -> bool:
        return isinstance(value, PurePath)

    def serialize(self, value: Any) -> bytes | Path:
        return Path(value)

    def deserialize(self, source: Path) -> Any:
        return source

    def preview(self, value: Any) -> list[Block]:
        path = Path(value)
        size = path.stat().st_size if path.exists() else 0
        return [preview.file(path.name, size, _content_type(path))]


class FrameKind:
    kind = FRAME
    priority = 40
    python_types = ("pandas.DataFrame", "polars.DataFrame")

    def matches(self, value: Any) -> bool:
        return _frame_flavor(value) is not None

    def serialize(self, value: Any) -> bytes | Path:
        pa = _import_pyarrow()
        flavor = _frame_flavor(value)
        if flavor is None:
            raise TypeError("a frame value must be a pandas or polars DataFrame")
        table = _arrow_table(value, pa)
        metadata = dict(table.schema.metadata or {})
        metadata[_FRAME_FLAVOR_METADATA] = flavor.encode("ascii")
        table = table.replace_schema_metadata(metadata)
        sink = pa.BufferOutputStream()
        with pa.ipc.new_file(sink, table.schema) as writer:
            writer.write_table(table)
        return sink.getvalue().to_pybytes()

    def deserialize(self, source: Path) -> Any:
        pa = _import_pyarrow()
        with pa.OSFile(str(source), "rb") as handle:
            table = pa.ipc.open_file(handle).read_all()
        flavor = (table.schema.metadata or {}).get(_FRAME_FLAVOR_METADATA)
        if flavor == b"polars":
            import polars

            return polars.from_arrow(table)
        if flavor == b"pandas":
            return table.to_pandas()
        if "pandas" in sys.modules or _importable("pandas"):
            return table.to_pandas()
        if "polars" in sys.modules or _importable("polars"):
            import polars

            return polars.from_arrow(table)
        return table

    def preview(self, value: Any) -> list[Block]:
        columns, dtypes = _frame_schema(value)
        rows = _frame_rows(value, 0, preview.HEAD_ROWS)
        return [preview.table(columns, dtypes, rows, len(value))]

    def page(self, value: Any, query: dict[str, Any]) -> dict[str, Any]:
        offset = max(int(query.get("offset", 0)), 0)
        limit = max(min(int(query.get("limit", 100)), 1000), 1)
        columns, dtypes = _frame_schema(value)
        return preview.page(
            columns,
            dtypes,
            _frame_rows(value, offset, limit),
            len(value),
            offset,
        )


class CheckpointKind:
    """A state dict: names to tensors.

    Pickled at protocol 4 rather than written as an archive — `.npz` and
    friends stamp their zip entries with the wall clock, which would change the
    content hash of an unchanged checkpoint on every run.
    """

    kind = CHECKPOINT
    priority = 50
    python_types = ("dict[str, numpy.ndarray]", "dict[str, torch.Tensor]")

    def matches(self, value: Any) -> bool:
        if not isinstance(value, dict) or not value:
            return False
        if not all(isinstance(name, str) for name in value):
            return False
        if not all(_is_tensor(entry) for entry in value.values()):
            return False
        # Checkpoint outranks metric, and a numpy or torch *scalar* carries
        # `shape` and `dtype` too — so `{"auc": roc_auc_score(...)}` would be
        # read as a state dict and lose its numbers to a pickle blob. A real
        # state dict always holds at least one array.
        return any(getattr(entry, "shape", ()) != () for entry in value.values())

    def serialize(self, value: Any) -> bytes | Path:
        return pickle.dumps(value, protocol=_PICKLE_PROTOCOL)

    def deserialize(self, source: Path) -> Any:
        return pickle.loads(source.read_bytes())

    def preview(self, value: Any) -> list[Block]:
        return [
            preview.kv(
                {
                    name: f"{getattr(entry, 'dtype', '?')} {tuple(entry.shape)}"
                    for name, entry in value.items()
                }
            )
        ]


class ExperimentKind:
    kind = EXPERIMENT
    priority = 55
    python_types = ("lumlflow_kernel.tracker.ExperimentRef",)

    def matches(self, value: Any) -> bool:
        return isinstance(value, ExperimentRef)

    def serialize(self, value: Any) -> bytes | Path:
        ref = _experiment_ref(value)
        return _dumps(
            {
                "experiment_id": ref.experiment_id,
                "group": ref.group,
                "store": str(ref.store),
                "snapshot": ref.snapshot,
                **({"panels": ref.panels} if ref.panels else {}),
            },
            sort_keys=False,
        )

    def deserialize(self, source: Path) -> ExperimentRef:
        payload = json.loads(source.read_bytes())
        try:
            snapshot = dict(payload["snapshot"])
            history = dict(snapshot.get("history") or {})
            return ExperimentRef(
                experiment_id=str(payload["experiment_id"]),
                group=str(payload["group"]),
                store=Path(str(payload["store"])),
                panels=tuple((kind, key) for kind, key in payload.get("panels", ())),
                snapshot={
                    "params": dict(snapshot["params"]),
                    "metrics": dict(snapshot["metrics"]),
                    **({"history": history} if history else {}),
                },
            )
        except (KeyError, TypeError, ValueError) as failure:
            raise TypeError("stored experiment reference is invalid") from failure

    def preview(self, value: Any) -> list[Block]:
        ref = _experiment_ref(value)
        snapshot = ref.snapshot
        history = snapshot.get("history") or {}
        metrics = snapshot.get("metrics") or {}
        blocks: list[Block] = []
        if params := snapshot.get("params"):
            blocks.extend([preview.markdown("**params**"), preview.kv(params)])
        panels = ref.panels or tuple(("metric", key) for key in metrics)
        for kind, group in groupby(panels, key=lambda panel: panel[0]):
            if kind in ("media", "distribution"):
                blocks.extend(
                    {
                        "block": kind,
                        "experiment_id": ref.experiment_id,
                        "store": str(ref.store),
                        "key": key,
                    }
                    for _, key in group
                )
                continue
            # System metrics have positions but aren't part of the cell's copy.
            names = [key for _, key in group if key in metrics]
            if names:
                blocks.append(preview.markdown("**metrics**"))
                blocks.extend(
                    preview.series(key, history[key]) for key in names if key in history
                )
                once = {key: metrics[key] for key in names if key not in history}
                if once:
                    blocks.append(preview.metric(once))
        return blocks or [preview.markdown("*this run recorded nothing*")]

    def content_hash(self, value: Any) -> str:
        return hash_bytes(_dumps(_experiment_ref(value).snapshot))


class MetricKind:
    kind = METRIC
    priority = 60
    python_types = ("dict[str, float]",)

    def matches(self, value: Any) -> bool:
        if not isinstance(value, dict) or not value:
            return False
        return all(isinstance(name, str) for name in value) and all(
            _is_number(entry) for entry in value.values()
        )

    def serialize(self, value: Any) -> bytes | Path:
        return _dumps(dict(value))

    def deserialize(self, source: Path) -> Any:
        return json.loads(source.read_bytes())

    def preview(self, value: Any) -> list[Block]:
        return [preview.metric(dict(value))]


class EvalKind:
    kind = EVAL
    priority = 70
    python_types = ("list[dict]",)

    def matches(self, value: Any) -> bool:
        if not isinstance(value, list) or not value:
            return False
        if not all(isinstance(row, dict) for row in value):
            return False
        keys = set(value[0])
        # JSON would turn non-string keys into strings on the way back
        if not keys or not all(isinstance(key, str) for key in keys):
            return False
        if any(set(row) != keys for row in value):
            return False
        if not all(_is_scalar(entry) for row in value for entry in row.values()):
            return False
        return any(
            all(_is_number(row[key]) or isinstance(row[key], bool) for row in value)
            for key in keys
        )

    def serialize(self, value: Any) -> bytes | Path:
        return _dumps([dict(row) for row in value])

    def deserialize(self, source: Path) -> Any:
        return json.loads(source.read_bytes())

    def preview(self, value: Any) -> list[Block]:
        columns = list(value[0])
        rows = [[row.get(column) for column in columns] for row in value]
        blocks = [
            preview.table(
                columns, [""] * len(columns), rows[: preview.HEAD_ROWS], len(value)
            )
        ]
        aggregates = _aggregates(value, columns)
        if aggregates:
            blocks.append(preview.metric(aggregates))
        return blocks

    def page(self, value: Any, query: dict[str, Any]) -> dict[str, Any]:
        offset = max(int(query.get("offset", 0)), 0)
        limit = max(min(int(query.get("limit", 100)), 1000), 1)
        columns = list(value[0])
        window = value[offset : offset + limit]
        rows = [[row.get(column) for column in columns] for row in window]
        return preview.page(columns, [""] * len(columns), rows, len(value), offset)


class PlotKind:
    kind = PLOT
    priority = 30
    python_types = ("matplotlib.figure.Figure", "dict (vega spec)")

    def matches(self, value: Any) -> bool:
        return _is_figure(value) or _is_vega(value)

    def serialize(self, value: Any) -> bytes | Path:
        return _png(value) if _is_figure(value) else _dumps(value)

    def deserialize(self, source: Path) -> Any:
        data = source.read_bytes()
        return json.loads(data) if data[:1] in (b"{", b"[") else data

    def preview(self, value: Any) -> list[Block]:
        if _is_figure(value):
            return [preview.image("image/png", _png(value))]
        return [preview.markdown(f"```json\n{json.dumps(value, indent=2)}\n```")]


class NoteKind:
    kind = NOTE
    priority = 80
    python_types = ("str",)

    def matches(self, value: Any) -> bool:
        return isinstance(value, str)

    def serialize(self, value: Any) -> bytes | Path:
        return value.encode("utf-8")

    def deserialize(self, source: Path) -> Any:
        return source.read_bytes().decode("utf-8")

    def preview(self, value: Any) -> list[Block]:
        return [preview.markdown(value)]


class PickleKind:
    kind = PICKLE
    priority = 1000
    python_types = ("object",)

    def matches(self, value: Any) -> bool:
        return True

    def serialize(self, value: Any) -> bytes | Path:
        pickler = _pickler()
        return pickler.dumps(value, protocol=_PICKLE_PROTOCOL)

    def deserialize(self, source: Path) -> Any:
        return pickle.loads(source.read_bytes())

    def preview(self, value: Any) -> list[Block]:
        if _is_curve(value):
            return [preview.series("values", value)]
        return [
            preview.kv(
                {
                    "type": type(value).__name__,
                    "value": repr(value),
                    "serialized with": _pickler().__name__,
                }
            )
        ]


def _pickler() -> Any:
    try:
        import cloudpickle

        return cloudpickle
    except ImportError:
        return pickle


def _png(figure: Any) -> bytes:
    import io

    buffer = io.BytesIO()
    # `Software` carries the matplotlib version into the PNG; dropping it keeps
    # the same figure hashing the same across upgrades.
    figure.savefig(buffer, format="png", dpi=_PLOT_DPI, metadata={"Software": None})
    return buffer.getvalue()


def _dumps(value: Any, *, sort_keys: bool = True) -> bytes:
    return json.dumps(
        value, sort_keys=sort_keys, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def _frame_flavor(value: Any) -> str | None:
    for name in ("pandas", "polars"):
        module = sys.modules.get(name)
        frame_type = getattr(module, "DataFrame", None) if module else None
        if frame_type is not None and isinstance(value, frame_type):
            return name
    return None


def _import_pyarrow() -> Any:
    try:
        import pyarrow
    except ImportError as failure:
        interpreter = Path(sys.executable).absolute()
        raise RuntimeError(
            "could not import `pyarrow` in the workspace environment "
            f"at `{interpreter}`; install `pyarrow` there before running "
            f"a frame cell ({failure})"
        ) from None
    return pyarrow


def _arrow_table(value: Any, pyarrow: Any) -> Any:
    if _frame_flavor(value) == "polars":
        return value.to_arrow()
    return pyarrow.Table.from_pandas(value)


def _frame_schema(value: Any) -> tuple[list[str], list[str]]:
    columns = [str(column) for column in value.columns]
    dtypes = [str(dtype) for dtype in value.dtypes]
    return columns, dtypes


def _frame_rows(value: Any, offset: int, limit: int) -> list[list[Any]]:
    if _frame_flavor(value) == "polars":
        return [list(row) for row in value.slice(offset, limit).rows()]
    window = value.iloc[offset : offset + limit]
    return [list(row) for row in window.itertuples(index=False, name=None)]


def _aggregates(rows: list[dict[str, Any]], columns: list[str]) -> dict[str, Any]:
    means = {}
    for column in columns:
        values = [row[column] for row in rows if _is_number(row[column])]
        if len(values) == len(rows):
            means[f"mean {column}"] = sum(values) / len(values)
    return means


def _experiment_ref(value: Any) -> ExperimentRef:
    if not isinstance(value, ExperimentRef):
        raise TypeError("an `experiment` output must return `ctx.tracker.record`")
    return value


def _is_tensor(value: Any) -> bool:
    return hasattr(value, "shape") and hasattr(value, "dtype")


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_scalar(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


def _is_curve(value: Any) -> bool:
    return (
        isinstance(value, (list, tuple))
        and bool(value)
        and all(_is_number(entry) for entry in value)
    )


def _is_figure(value: Any) -> bool:
    module = sys.modules.get("matplotlib.figure")
    figure_type = getattr(module, "Figure", None) if module else None
    return figure_type is not None and isinstance(value, figure_type)


def _is_vega(value: Any) -> bool:
    """A spec, not a dict that happens to use the words.

    Key names alone would claim `{"data": 42, "mark": 7}`, and a flat dict of
    numbers is normatively a `metric` — plot outranks metric in the registry,
    so the values have to be spec-shaped too: vega's data is an object or an
    array and its marks are named or listed, never numbers.
    """
    if not isinstance(value, dict):
        return False
    schema = value.get("$schema")
    if isinstance(schema, str) and "vega" in schema:
        return True
    if not isinstance(value.get("data"), (dict, list)):
        return False
    return any(isinstance(value.get(mark), (str, dict, list)) for mark in _VEGA_MARKS)


def _importable(name: str) -> bool:
    from importlib.util import find_spec

    try:
        return find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _content_type(path: Path) -> str:
    from mimetypes import MimeTypes

    return MimeTypes().guess_type(path.name)[0] or "application/octet-stream"
