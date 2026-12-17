import json
import sqlite3
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path, PureWindowsPath

from luml.artifacts._base import DiskReference
from luml.experiments.backends import SQLiteBackend
from luml.experiments.backends._snapshot_summaries import (
    EVAL_JSON_COLUMNS,
    trace_summaries,
)
from luml.experiments.backends.metric_store import (
    MAX_BUCKET_LEVEL,
    MAX_RETURNED_BUCKETS,
    choose_bucket_level,
    fetch_metric_buckets,
    fetch_metric_catalog,
)
from luml.experiments.backends.migration_runner import ExperimentSchema
from luml.inspect._artifacts import Artifact, Source
from luml.inspect._results import (
    DEFAULT_LIMIT,
    Page,
    Row,
    bounded,
    check_limit,
    content,
    page,
)
from luml.inspect._source import (
    DEFAULT_DB,
    begin_read,
    database,
    experiment_dir,
    has_table,
    metric_reader,
    store_connection,
)


def _select(
    conn: sqlite3.Connection,
    table: str,
    order: str,
    limit: int,
    where: str = "",
    args: tuple[str, ...] = (),
    columns: str = "*",
) -> Page:
    check_limit(limit)
    sql = f"FROM {table} {where}"
    total = conn.execute(f"SELECT count(*) {sql}", args).fetchone()[0]
    rows = conn.execute(
        f"SELECT {columns} {sql} ORDER BY {order} LIMIT ?", (*args, limit)
    )
    return {"items": [dict(row) for row in rows], "omitted": max(0, total - limit)}


def _records(db: str | Path, limit: int, run: str | None = None) -> Page:
    with store_connection(Path(db).expanduser() / "meta.db") as conn:
        begin_read(conn)
        records = _select(
            conn,
            "experiments",
            "created_at DESC, id",
            limit,
            "WHERE id=?" if run else "",
            (run,) if run else (),
            "id, name, created_at, status, tags, group_id, description, duration",
        )
    for record in records["items"]:
        record["tags"] = bounded(json.loads(record["tags"] or "[]"), limit)
    return records


def list_experiments(
    *, db: str | Path = DEFAULT_DB, limit: int = DEFAULT_LIMIT
) -> Page:
    return _records(db, limit)


def show(
    source: Source, *, db: str | Path = DEFAULT_DB, limit: int = DEFAULT_LIMIT
) -> Row:
    check_limit(limit)
    if experiment_dir(source, db) is None:
        artifact = Artifact(source)
        manifest = artifact.manifest
        payload = manifest.get("payload")
        tags = manifest.get("tags", manifest.get("producer_tags", []))
        if isinstance(payload, dict):
            tags = payload.get("tags", tags)
        return {
            "kind": artifact.kind,
            "name": manifest.get("name"),
            "description": manifest.get("description"),
            "size": artifact.size,
            "tags": bounded(tags, limit),
        }
    records = _records(db, limit, str(source))["items"]
    if not records:
        raise ValueError(f"Experiment {source!r} not found")
    with database(source, db) as (conn, schema):
        return {
            "kind": "experiment",
            **records[0],
            "params": page(_params(conn), limit),
            "metrics": page(_metrics(conn, schema), limit),
        }


def _params(conn: sqlite3.Connection) -> list[Row]:
    return [
        {"key": key, "value": SQLiteBackend._convert_static_param_value(value, kind)}
        for key, value, kind in conn.execute(
            "SELECT key, value, value_type FROM static_params ORDER BY key"
        )
    ]


def params(
    source: Source, *, db: str | Path = DEFAULT_DB, limit: int = DEFAULT_LIMIT
) -> Page:
    with database(source, db) as (conn, _):
        return page(_params(conn), limit)


def _metrics(conn: sqlite3.Connection, schema: ExperimentSchema) -> list[Row]:
    with metric_reader(conn, schema) as (reader, metric_schema):
        # Only the last value needs a point lookup. Weight each bucket by its
        # summable count, including partially filled and sparse buckets.
        rows = reader.execute(
            """
            SELECT k.key, min(b.first_step) first_step, max(b.last_step) last_step,
                   sum(b.count) count, min(b.min) min, max(b.max) max,
                   sum(b.sum) / sum(b.finite_count) mean,
                   (SELECT value FROM metric_points WHERE metric_id=b.metric_id
                    ORDER BY step DESC LIMIT 1) final
            FROM metric_buckets b JOIN metric_keys k ON k.id=b.metric_id
            WHERE b.level=? GROUP BY b.metric_id ORDER BY k.key
        """,
            (metric_schema.bucket_max_level,),
        )
        return [dict(row) for row in rows]


def metrics(
    source: Source, *, db: str | Path = DEFAULT_DB, limit: int = DEFAULT_LIMIT
) -> Page:
    with database(source, db) as (conn, schema):
        return page(_metrics(conn, schema), limit)


def history(
    source: Source,
    key: str,
    *,
    level: int | None = None,
    db: str | Path = DEFAULT_DB,
    limit: int = DEFAULT_LIMIT,
) -> Row:
    """Group steps in buckets of width 4**level, by default fitting the full history."""
    check_limit(limit)
    with (
        database(source, db) as (conn, schema),
        metric_reader(conn, schema, key) as (reader, metric_schema),
    ):
        if level is None:
            catalog = fetch_metric_catalog(reader, metric_schema)
            metric = next((m for m in catalog.metrics if m.key == key), None)
            if metric is None:
                raise ValueError(f"Unknown metric {key!r}")
            target = min(limit, MAX_RETURNED_BUCKETS)
            first, last = metric.first_step, metric.last_step
            level = min(choose_bucket_level(first, last, target), MAX_BUCKET_LEVEL)
            while (
                level < MAX_BUCKET_LEVEL
                and last // 4**level - first // 4**level >= target
            ):
                level += 1
        result = fetch_metric_buckets(reader, metric_schema, key, level)
    if result.first_step is None:
        raise ValueError(f"Unknown metric {key!r}")
    rows = [
        {
            **asdict(b),
            "mean": b.sum / b.finite_count
            if b.sum is not None and b.finite_count
            else None,
        }
        for b in result.buckets
    ]
    return {
        "key": key,
        "level": level,
        "first_step": result.first_step,
        "last_step": result.last_step,
        **page(rows, limit),
    }


def compare(
    sources: Sequence[Source],
    *,
    db: str | Path = DEFAULT_DB,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Page]:
    """Align the union of parameter and metric keys across the requested runs."""
    check_limit(limit)
    if isinstance(sources, str) or len(sources) < 2:
        raise ValueError("Compare requires at least two experiments")
    runs: dict[str, Row] = {}
    for source in sources:
        name = source.path if isinstance(source, DiskReference) else str(source)
        with database(source, db) as (conn, schema):
            summaries: dict[str, Row] = {}
            for metric in _metrics(conn, schema):
                key = metric.pop("key")
                summaries[key] = metric
            runs[name] = {
                "params": {p["key"]: p["value"] for p in _params(conn)},
                "metrics": summaries,
            }
    result: dict[str, Page] = {}
    for field in ("params", "metrics"):
        keys = sorted({key for run in runs.values() for key in run[field]})
        result[field] = page(
            [
                {
                    "key": key,
                    "values": {name: run[field].get(key) for name, run in runs.items()},
                }
                for key in keys[:limit]
            ],
            limit,
            len(keys),
        )
    return result


def traces(
    source: Source, *, db: str | Path = DEFAULT_DB, limit: int = DEFAULT_LIMIT
) -> Page:
    with database(source, db) as (conn, _):
        table = "snapshot_trace_summaries"
        if not has_table(conn, table):
            table = f"({trace_summaries()})"
        result = _select(conn, table, "created_at DESC, trace_id", limit)
        for row in result["items"]:
            row["evals"] = _select(
                conn,
                "eval_traces_bridge",
                "eval_dataset_id, eval_id",
                limit,
                "WHERE trace_id=?",
                (row["trace_id"],),
                "eval_dataset_id, eval_id",
            )
        return result


def _annotations(
    conn: sqlite3.Connection, table: str, where: str, args: tuple[str, str], limit: int
) -> Page:
    if not has_table(conn, table):
        return {"items": [], "omitted": 0}
    result = _select(conn, table, "created_at, id", limit, where, args)
    for row in result["items"]:
        row["value"] = SQLiteBackend._convert_static_param_value(
            row["value"], row["value_type"]
        )
    return result


def trace(
    source: Source,
    trace_id: str,
    *,
    db: str | Path = DEFAULT_DB,
    limit: int = DEFAULT_LIMIT,
) -> Row:
    with database(source, db) as (conn, _):
        spans = _select(
            conn,
            "spans",
            "start_time_unix_nano, span_id",
            limit,
            "WHERE trace_id=?",
            (trace_id,),
        )
        if not spans["items"]:
            raise ValueError(f"Unknown trace {trace_id!r}")
        for span in spans["items"]:
            for column in ("attributes", "events", "links"):
                if span[column] is not None:
                    span[column] = bounded(json.loads(span[column]), limit)
            span["annotations"] = _annotations(
                conn,
                "span_annotations",
                "WHERE trace_id=? AND span_id=?",
                (trace_id, span["span_id"]),
                limit,
            )
    return {"trace_id": trace_id, **spans}


def evals(
    source: Source,
    *,
    dataset: str | None = None,
    db: str | Path = DEFAULT_DB,
    limit: int = DEFAULT_LIMIT,
) -> Page:
    with database(source, db) as (conn, _):
        samples = _select(
            conn,
            "evals",
            "dataset_id, id",
            limit,
            "WHERE dataset_id=?" if dataset is not None else "",
            (dataset,) if dataset is not None else (),
        )
        for sample in samples["items"]:
            for column in EVAL_JSON_COLUMNS:
                if sample[column] is not None:
                    sample[column] = bounded(json.loads(sample[column]), limit)
            ids = (sample["dataset_id"], sample["id"])
            sample["annotations"] = _annotations(
                conn,
                "eval_annotations",
                "WHERE dataset_id=? AND eval_id=?",
                ids,
                limit,
            )
            sample["traces"] = _select(
                conn,
                "eval_traces_bridge",
                "trace_id",
                limit,
                "WHERE eval_dataset_id=? AND eval_id=?",
                ids,
                "trace_id",
            )
        return samples


def attachments(
    source: Source, *, db: str | Path = DEFAULT_DB, limit: int = DEFAULT_LIMIT
) -> Page:
    with database(source, db) as (conn, _):
        result = _select(conn, "attachments", "name", limit)
        for row in result["items"]:
            row.setdefault("size", None)
        return result


def _check_attachment_path(name: str) -> None:
    path = PureWindowsPath(name)
    if not path.parts or path.anchor or ".." in path.parts or "\x00" in name:
        raise ValueError("Invalid attachment path")


def attachment(
    source: Source, name: str, *, db: str | Path = DEFAULT_DB
) -> dict[str, str]:
    _check_attachment_path(name)
    directory = experiment_dir(source, db)
    if directory is not None:
        root = directory / "attachments"
        target = (root / name).resolve()
        if root.is_symlink() or not target.is_relative_to(root) or not target.is_file():
            raise ValueError(f"Attachment {name!r} not found within experiment")
        return content(target.read_bytes())
    artifact = Artifact(source)
    data = artifact.attachment(Path(name).as_posix())
    if data is None:
        with database(source, db) as (conn, _):
            row = conn.execute(
                "SELECT file_path FROM attachments WHERE name=?", (name,)
            ).fetchone()
        if row and isinstance(row[0], str):
            _check_attachment_path(row[0])
            data = artifact.attachment(PureWindowsPath(row[0]).as_posix())
    if data is None:
        raise ValueError(f"Attachment {name!r} not found")
    return content(data)
