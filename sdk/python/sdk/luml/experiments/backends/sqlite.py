# flake8: noqa: E501
import atexit
import contextlib
import json
import logging
import re
import shutil
import sqlite3
import tarfile
import threading
import time
import uuid
import weakref
from collections.abc import Generator, Iterator
from datetime import UTC, datetime
from pathlib import Path, PureWindowsPath
from typing import Any, Literal

from luml.artifacts._base import DiskFile, _BaseFile
from luml.experiments import EvalMedia
from luml.experiments._distributions import Histogram
from luml.experiments.backends._base import Backend
from luml.experiments.backends._cursor import Cursor
from luml.experiments.backends._exceptions import (
    ExperimentReaderTooOldError,
    ExperimentWriterTooOldError,
    LegacyMetricRowsError,
    SQLiteVersionError,
)
from luml.experiments.backends._search_utils import (
    SearchEvalsUtils,
    SearchExperimentsUtils,
    SearchTracesUtils,
)
from luml.experiments.backends._snapshot import ExperimentSnapshot, snapshot_database
from luml.experiments.backends._sqlite_pagination_mixin import SQLitePaginationMixin
from luml.experiments.backends._write_buffer import (
    DEFAULT_FLUSH_INTERVAL,
    GuardedLock,
    WriteBuffer,
    check_bindable,
    defer_while_locked,
)
from luml.experiments.backends.data_types import (
    AnnotationKind,
    AnnotationRecord,
    AnnotationSummary,
    AnnotationValueType,
    AttachmentRecord,
    BatchEvalRecord,
    ColumnField,
    ColumnType,
    DistributionPanel,
    DistributionPoint,
    EvalColumns,
    EvalRecord,
    EvalTypedColumns,
    ExpectationSummaryItem,
    Experiment,
    ExperimentData,
    ExperimentMetaData,
    FeedbackSummaryItem,
    FileNode,
    Group,
    MediaItem,
    MediaPanel,
    MetricBuckets,
    MetricCatalog,
    MetricTimes,
    Model,
    PaginatedResponse,
    RunStatus,
    SpanRecord,
    TraceColumns,
    TraceDetails,
    TraceRecord,
    TraceState,
    TraceTypedColumns,
)
from luml.experiments.backends.metric_schema import BUCKET_MIN_LEVEL
from luml.experiments.backends.metric_store import (
    METRIC_POINT_SQL,
    MetricWriteHook,
    fetch_metric_buckets,
    fetch_metric_catalog,
    first_metric_time_ms,
    highest_step,
    refresh_buckets,
    rerun_step,
)
from luml.experiments.backends.migration_runner import (
    KNOWN_EXPERIMENT_REVISION,
    READ_MIGRATION_REVISION,
    ExperimentMigrationRunner,
    ExperimentSchema,
    MetaDBMigrationRunner,
    read_experiment_schema,
)
from luml.experiments.checkpoints import Checkpoint, checkpoint_size
from luml.experiments.utils import guess_span_type, metric_step
from luml.utils.tar import create_and_index_tar

try:
    import numpy as np
except ImportError:
    np = None


def _parse_timestamp(s: bytes) -> datetime:
    dt = datetime.fromisoformat(s.decode())
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _adapt_datetime(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.isoformat()


sqlite3.register_converter("TIMESTAMP", _parse_timestamp)
sqlite3.register_adapter(datetime, _adapt_datetime)

logger = logging.getLogger(__name__)
_warned_newer_revisions: set[str] = set()
# Schema revision 3 has a generated column, which older SQLite cannot parse.
MIN_SQLITE_VERSION = (3, 31, 0)

# Media and distribution IDs are one-based positions among all logged names.
# Opening a write connection flushes pending metrics first.
_NEXT_PANEL_POSITION = """(
    (SELECT count(*) FROM metric_keys) +
    (SELECT count(*) FROM media_keys) +
    (SELECT count(*) FROM distribution_keys) + 1
)"""

_LOGGED_AT_FROM_MS = "strftime('%Y-%m-%d %H:%M:%S', logged_ms / 1000, 'unixepoch')"
_HAS_POINTS = "EXISTS (SELECT 1 FROM metric_points p WHERE p.metric_id = k.id)"


def _metric_key(key: object) -> str:
    if type(key) is str and key.isascii():
        return key
    # The TEXT column stored numbers as their text before revision 3 as well.
    if isinstance(key, int | float) and not isinstance(key, bool):
        return str(key)
    if not isinstance(key, str):
        raise TypeError(f"Metric key must be a string, got {type(key).__name__}")
    # A key that cannot be bound would fail in the write hook at every flush; the
    # round trip also turns a str subclass into a plain, safely hashable str.
    try:
        return key.encode().decode()
    except UnicodeEncodeError as error:
        raise ValueError(f"Metric key must be valid UTF-8 text: {error}") from error


_connections_inherited_at_fork: list[sqlite3.Connection] = []
# A reader's open snapshot keeps SQLite from rewinding the WAL, which then grows by every
# write made meanwhile; without a limit the file keeps that size after the reader ends.
WAL_SIZE_LIMIT = 8 * 1024 * 1024


class DeletedDatabaseError(sqlite3.OperationalError):
    """The database was deleted while the caller waited for its connection."""


def _sqlite_utc_now() -> str:
    """The text SQLite's CURRENT_TIMESTAMP would produce at this moment."""
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())


def _utc_now_ms() -> int:
    return time.time_ns() // 1_000_000


def _format_size(size: int) -> str:
    for unit, divisor in (("TB", 10**12), ("GB", 10**9), ("MB", 10**6), ("KB", 1000)):
        if size >= divisor:
            return f"{size / divisor:.1f}".removesuffix(".0") + f" {unit}"
    return f"{size} B"


class _PooledConnection(sqlite3.Connection):
    write_configured = False


class ConnectionPool:
    def __init__(self, max_connections: int = 10) -> None:
        self.max_connections = max_connections
        self._connections: dict[str, _PooledConnection] = {}
        self._write_locks: dict[str, GuardedLock] = {}
        self._checkouts: dict[str, int] = {}
        self._pending_closes: set[str] = set()
        # Connections of deleted databases that threads still hold. They leave the pool
        # at once, so nothing reuses them, and close when the last holder is done.
        self._retired_checkouts: dict[sqlite3.Connection, int] = {}
        self._retired_locks: dict[sqlite3.Connection, GuardedLock] = {}
        self._lock = GuardedLock(threading.RLock(), buffer_lock=False)
        self._active_experiments: set[str] = set()
        atexit.register(ConnectionPool._close_on_exit, weakref.ref(self))

    @staticmethod
    def _close_on_exit(pool_ref: weakref.ReferenceType["ConnectionPool"]) -> None:
        if (pool := pool_ref()) is not None:
            pool.close_all()

    @contextlib.contextmanager  # ty: ignore[deprecated]
    def get_connection(
        self, db_path: str | Path, *, write: bool = False, create: bool = True
    ) -> Iterator[sqlite3.Connection]:
        """With `create=False` a missing database raises instead of being created."""
        db_path = str(db_path)

        with self._lock:
            if db_path not in self._connections:
                if len(self._connections) >= self.max_connections:
                    self._evict_inactive_connection()

                conn = _PooledConnection(
                    db_path
                    if create
                    else Path(db_path).absolute().as_uri() + "?mode=rw",
                    check_same_thread=False,
                    detect_types=sqlite3.PARSE_DECLTYPES,
                    uri=not create,
                )
                try:
                    conn.execute("PRAGMA foreign_keys = ON")
                except BaseException:
                    conn.close()
                    raise

                self._connections[db_path] = conn
                self._write_locks[db_path] = GuardedLock(
                    threading.RLock(), buffer_lock=False
                )
                self._checkouts[db_path] = 0

            conn = self._connections[db_path]
            write_lock = self._write_locks[db_path]
            self._checkouts[db_path] += 1

        try:
            # Reads take the lock too: a connection used by two threads at once mixes
            # their statements and transactions.
            with write_lock:
                if conn in self._retired_checkouts:
                    raise DeletedDatabaseError(f"{db_path} was deleted")
                try:
                    # Switching to WAL changes the database header even on a read.
                    if write and not conn.write_configured:
                        conn.execute("PRAGMA journal_mode = WAL")
                        # In WAL mode NORMAL avoids an fsync per commit. A power
                        # loss can drop recent commits without corrupting the file.
                        conn.execute("PRAGMA synchronous = NORMAL")
                        conn.execute(f"PRAGMA journal_size_limit = {WAL_SIZE_LIMIT}")
                        conn.write_configured = True
                    yield conn
                except BaseException:
                    if write:
                        conn.rollback()
                    raise
        finally:
            with self._lock:
                if conn in self._retired_checkouts:
                    self._check_in_retired_unsafe(conn)
                else:
                    self._checkouts[db_path] -= 1
                    if not self._checkouts[db_path] and db_path in self._pending_closes:
                        self._close_connection_unsafe(db_path)

    @property
    def lock(self) -> GuardedLock:
        return self._lock

    def connection_locks(self) -> list[GuardedLock]:
        """The locks guarding each connection, the meta database's first, as the lock
        order requires."""
        current = sorted(
            self._write_locks.copy().items(),
            key=lambda item: not item[0].endswith("meta.db"),
        )
        return [lock for _, lock in current] + list(self._retired_locks.copy().values())

    def remove_database(
        self, experiment_id: str, db_path: str, directory: Path
    ) -> None:
        """Closes the connection to `db_path` and removes `directory`.

        Connections open only under the pool lock, so holding it through the removal
        keeps a reader from re-creating the WAL files in a half-removed directory.
        """
        with self._lock:
            self._active_experiments.discard(experiment_id)
            self._retire_connection_unsafe(db_path)
            if directory.exists():
                shutil.rmtree(directory)

    def _retire_connection_unsafe(self, db_path: str) -> None:
        if not self._checkouts.get(db_path):
            self._close_connection_unsafe(db_path)
            return
        conn = self._connections.pop(db_path)
        self._retired_checkouts[conn] = self._checkouts.pop(db_path)
        self._retired_locks[conn] = self._write_locks.pop(db_path)
        self._pending_closes.discard(db_path)

    def _check_in_retired_unsafe(self, conn: sqlite3.Connection) -> None:
        self._retired_checkouts[conn] -= 1
        if not self._retired_checkouts[conn]:
            del self._retired_checkouts[conn]
            del self._retired_locks[conn]
            with contextlib.suppress(sqlite3.Error):
                conn.close()

    def mark_experiment_active(self, experiment_id: str) -> None:
        with self._lock:
            self._active_experiments.add(experiment_id)

    def mark_experiment_inactive(self, experiment_id: str) -> None:
        with self._lock:
            self._active_experiments.discard(experiment_id)
            exp_db_pattern = f"{experiment_id}/exp.db"
            for db_path in list(self._connections.keys()):
                normalized_path = db_path.replace("\\", "/")
                if normalized_path.endswith(exp_db_pattern):
                    self._close_connection_unsafe(db_path)

    def _evict_inactive_connection(self) -> None:
        if not self._connections:
            return

        for db_path in list(self._connections.keys()):
            normalized_path = db_path.replace("\\", "/")
            if (
                not self._checkouts[db_path]
                and not any(
                    f"{exp_id}/exp.db" in normalized_path
                    for exp_id in self._active_experiments
                )
                and not normalized_path.endswith("meta.db")
            ):
                self._close_connection_unsafe(db_path)
                return

    def _close_connection_unsafe(self, db_path: str) -> None:
        if db_path in self._connections:
            if self._checkouts[db_path]:
                self._pending_closes.add(db_path)
                return
            with contextlib.suppress(sqlite3.Error):
                self._connections[db_path].close()
            del self._connections[db_path]
            self._write_locks.pop(db_path, None)
            del self._checkouts[db_path]
            self._pending_closes.discard(db_path)

    def close_connection(self, db_path: str) -> None:
        with self._lock:
            self._close_connection_unsafe(str(db_path))

    def close_all(self) -> None:
        if defer_while_locked(self.close_all):
            return
        with self._lock:
            for db_path in list(self._connections.keys()):
                self._close_connection_unsafe(db_path)

    def reset_after_fork(self) -> None:
        # Closing a connection inherited from the parent would act on lock and WAL
        # state the parent still owns, so the child keeps them alive and never uses them.
        _connections_inherited_at_fork.extend(self._connections.values())
        _connections_inherited_at_fork.extend(self._retired_checkouts)
        self._connections = {}
        self._write_locks = {}
        self._checkouts = {}
        self._pending_closes = set()
        self._retired_checkouts = {}
        self._retired_locks = {}
        self._lock = GuardedLock(threading.RLock(), buffer_lock=False)

    def get_stats(self) -> dict[str, Any]:  # noqa: ANN401
        with self._lock:
            return {
                "total_connections": len(self._connections),
                "max_connections": self.max_connections,
                "active_experiments": len(self._active_experiments),
                "connections": list(self._connections.keys()),
                "active_experiment_ids": list(self._active_experiments),
            }


class SQLiteBackend(Backend, SQLitePaginationMixin):
    _STANDARD_EXPERIMENT_SORT_COLUMNS = {
        "name",
        "created_at",
        "status",
        "tags",
        "duration",
    }
    _EXPERIMENT_COLUMNS = [
        "id",
        "group_id",
        "name",
        "created_at",
        "status",
        "tags",
        "duration",
        "description",
        "static_params",
        "dynamic_params",
        "source",
        "metadata",
        "upload_status",
    ]

    _EVALS_STANDARD_SORT_COLUMNS: frozenset[str] = frozenset(
        {"created_at", "updated_at", "dataset_id"}
    )

    _EVALS_COLUMNS = [
        "id",
        "dataset_id",
        "inputs",
        "outputs",
        "refs",
        "scores",
        "metadata",
        "created_at",
        "updated_at",
    ]
    _EVALS_SEARCH_QUERY = """(id LIKE ?
                       OR EXISTS (SELECT 1 FROM json_each(COALESCE(inputs, '{}')) WHERE type = 'text' AND value LIKE ?)
                       OR EXISTS (SELECT 1 FROM json_each(COALESCE(outputs, '{}')) WHERE type = 'text' AND value LIKE ?)
                       OR EXISTS (SELECT 1 FROM json_each(COALESCE(refs, '{}')) WHERE type = 'text' AND value LIKE ?)
                       OR EXISTS (SELECT 1 FROM json_each(COALESCE(scores, '{}')) WHERE type = 'text' AND value LIKE ?)
                       OR EXISTS (SELECT 1 FROM json_each(COALESCE(metadata, '{}')) WHERE type = 'text' AND value LIKE ?))"""

    _SQLITE_TYPE_MAP: dict[str, ColumnType] = {
        "text": ColumnType.STRING,
        "integer": ColumnType.NUMBER,
        "real": ColumnType.NUMBER,
        "true": ColumnType.BOOLEAN,
        "false": ColumnType.BOOLEAN,
    }

    def __init__(
        self,
        config: str,
        flush_interval: float = DEFAULT_FLUSH_INTERVAL,
    ) -> None:
        """
        Metrics, spans, eval samples and eval-trace links are buffered and committed
        every `flush_interval` seconds, and before any other access to their
        experiment, at end, export and close. `flush_interval=0` commits every call.
        """
        if sqlite3.sqlite_version_info < MIN_SQLITE_VERSION:
            raise SQLiteVersionError(
                sqlite3.sqlite_version, ".".join(map(str, MIN_SQLITE_VERSION))
            )
        self.base_path = Path(config)
        self.base_path.mkdir(parents=True, exist_ok=True)
        self.meta_db_path = self.base_path / "meta.db"

        self.pool = ConnectionPool(10)
        self._migrated_experiment_dbs: set[str] = set()
        self._writable_experiment_dbs: set[str] = set()
        self._metric_writable_experiment_dbs: set[str] = set()
        self._legacy_metric_rows: dict[str, LegacyMetricRowsError] = {}
        # Tagged with the write-buffer generation and the schema and user versions
        # they were read at: another process may migrate the database meanwhile.
        self._experiment_schemas: dict[
            str, tuple[int, tuple[int, int], ExperimentSchema]
        ] = {}
        self._experiment_db_paths: dict[str, str] = {}
        self._write_buffer = WriteBuffer(
            self.pool, flush_interval, hook=MetricWriteHook()
        )

        self._initialize_meta_db()
        weakref.finalize(self, self.pool.close_all)
        weakref.finalize(self, self._write_buffer.close)

    def _ensure_experiment_initialized(
        self, experiment_id: str, *, write: bool = False, metrics: bool = False
    ) -> tuple[str, int]:
        """Returns the database path and the generation that log calls hand to the
        write buffer, which refuses their rows once the experiment is deleted.

        Metric and media writes (`metrics=True`) require the current revision.
        Other writes stop at revision 2 so a released SDK can keep logging
        metrics to an older experiment.
        """
        if metrics:
            ready = self._metric_writable_experiment_dbs
        elif write:
            ready = self._writable_experiment_dbs
        else:
            ready = self._migrated_experiment_dbs
        cached_path = self._experiment_db_paths.get(experiment_id)
        if cached_path is not None and experiment_id in ready:
            generation = self._write_buffer.generation(cached_path)
            # A delete empties the cache before it starts a new generation, so a hit
            # after reading the generation proves the generation is not newer.
            if self._experiment_db_paths.get(experiment_id) == cached_path:
                return cached_path, generation

        db_path = self._get_experiment_db_path(experiment_id)
        with self._write_buffer.database_lock(str(db_path)):
            generation = self._write_buffer.generation(str(db_path))
            if not db_path.exists():
                raise ValueError(f"Experiment {experiment_id} not initialized")

            if experiment_id not in ready:
                with self._open_experiment(experiment_id, write=True) as (conn, schema):
                    if experiment_id not in ready:
                        self._prepare_schema(
                            experiment_id, conn, schema, write=write, metrics=metrics
                        )
            self._experiment_db_paths[experiment_id] = str(db_path)
        return str(db_path), generation

    def _prepare_schema(
        self,
        experiment_id: str,
        conn: sqlite3.Connection,
        schema: ExperimentSchema,
        *,
        write: bool,
        metrics: bool,
    ) -> None:
        write = write or metrics
        target = KNOWN_EXPERIMENT_REVISION if metrics else READ_MIGRATION_REVISION
        self._check_writable(experiment_id, schema, write=write)
        if schema.revision < target:
            try:
                ExperimentMigrationRunner(conn).migrate(target)
            except LegacyMetricRowsError as error:
                self._legacy_metric_rows[experiment_id] = error
                raise
            schema = read_experiment_schema(conn)
            self._check_readable(experiment_id, schema)
            self._check_writable(experiment_id, schema, write=write)
        self._migrated_experiment_dbs.add(experiment_id)
        if write:
            self._writable_experiment_dbs.add(experiment_id)
        if metrics:
            self._metric_writable_experiment_dbs.add(experiment_id)

    @staticmethod
    def _check_writable(
        experiment_id: str, schema: ExperimentSchema, *, write: bool
    ) -> None:
        if write and schema.min_writer_revision > KNOWN_EXPERIMENT_REVISION:
            raise ExperimentWriterTooOldError(
                experiment_id, schema.revision, schema.min_writer_revision
            )

    def _check_readable(self, experiment_id: str, schema: ExperimentSchema) -> None:
        if schema.min_reader_revision > KNOWN_EXPERIMENT_REVISION:
            raise ExperimentReaderTooOldError(
                experiment_id, schema.revision, schema.min_reader_revision
            )
        db_path = str(self._get_experiment_db_path(experiment_id))
        if (
            schema.revision > KNOWN_EXPERIMENT_REVISION
            and db_path not in _warned_newer_revisions
        ):
            _warned_newer_revisions.add(db_path)
            logger.warning(
                "Experiment %s uses schema revision %s, newer than the %s this "
                "luml-sdk knows; using it as revision %s",
                experiment_id,
                schema.revision,
                KNOWN_EXPERIMENT_REVISION,
                KNOWN_EXPERIMENT_REVISION,
            )

    def _experiment_schema(
        self, experiment_id: str, conn: sqlite3.Connection, generation: int
    ) -> ExperimentSchema:
        # Read before the schema: a migration in between only causes a re-read.
        versions = conn.execute(
            "SELECT schema_version, user_version "
            "FROM pragma_schema_version, pragma_user_version"
        ).fetchone()
        cached = self._experiment_schemas.get(experiment_id)
        if cached is not None and cached[:2] == (generation, versions):
            return cached[2]
        schema = read_experiment_schema(conn)
        self._check_readable(experiment_id, schema)
        self._experiment_schemas[experiment_id] = (generation, versions, schema)
        return schema

    def flush(self, experiment_id: str | None = None) -> None:
        if experiment_id is None:
            self._write_buffer.flush_all()
        else:
            self._write_buffer.flush(str(self._get_experiment_db_path(experiment_id)))

    def close(self) -> None:
        try:
            self._write_buffer.close()
        finally:
            self.pool.close_all()

    def _get_meta_connection(
        self, *, write: bool = False
    ) -> contextlib.AbstractContextManager[sqlite3.Connection]:
        return self.pool.get_connection(self.meta_db_path, write=write)

    @contextlib.contextmanager
    def _get_experiment_connection(
        self, experiment_id: str, *, write: bool = False
    ) -> Generator[sqlite3.Connection]:
        with self._open_experiment(experiment_id, write=write) as (conn, _):
            yield conn

    @contextlib.contextmanager
    def _open_experiment(
        self, experiment_id: str, *, write: bool = False
    ) -> Generator[tuple[sqlite3.Connection, ExperimentSchema]]:
        """Yields a connection and the schema it reads with, refusing a database
        that needs a newer reader before any query of the caller runs."""
        db_path = self._get_experiment_db_path(experiment_id)
        self._write_buffer.flush(str(db_path))
        generation = self._write_buffer.generation(str(db_path))
        with contextlib.ExitStack() as stack:
            try:
                conn = stack.enter_context(
                    self.pool.get_connection(db_path, write=write, create=False)
                )
            except sqlite3.OperationalError as error:
                if db_path.exists() and not isinstance(error, DeletedDatabaseError):
                    raise
                raise ValueError(f"Experiment {experiment_id} not found") from error
            yield conn, self._experiment_schema(experiment_id, conn, generation)

    def _get_experiment_dir(self, experiment_id: str) -> Path:
        if not isinstance(experiment_id, str) or not re.fullmatch(
            r"[A-Za-z0-9_-]{1,128}", experiment_id
        ):
            raise ValueError(
                "Invalid experiment ID: expected 1-128 ASCII letters, digits, "
                "underscores or hyphens"
            )
        exp_dir = self.base_path / experiment_id
        base_path = self.base_path.resolve()
        resolved_dir = exp_dir.resolve()
        if resolved_dir == base_path or not resolved_dir.is_relative_to(base_path):
            raise ValueError(
                "Experiment directory must be strictly inside the experiment store"
            )
        return exp_dir

    def _get_experiment_db_path(self, experiment_id: str) -> Path:
        return self._get_experiment_dir(experiment_id) / "exp.db"

    def _get_attachments_dir(self, experiment_id: str) -> Path:
        return self._get_experiment_dir(experiment_id) / "attachments"

    def _get_attachment_path(self, experiment_id: str, name: str) -> Path:
        path = Path(name)
        windows_path = PureWindowsPath(name)
        if (
            path.is_absolute()
            or windows_path.drive
            or windows_path.root
            or ".." in path.parts
            or ".." in windows_path.parts
        ):
            raise ValueError("Attachment path must stay within its experiment")
        try:
            attachments_dir = self._get_attachments_dir(experiment_id).resolve()
            file_path = (attachments_dir / path).resolve()
        except (OSError, RuntimeError) as e:
            raise ValueError("Invalid attachment path") from e
        if not file_path.is_relative_to(attachments_dir):
            raise ValueError("Attachment path must stay within its experiment")
        return file_path

    @staticmethod
    def _convert_static_param_value(
        value: str, value_type: str
    ) -> str | int | float | bool | list | dict:
        if value_type == "json":
            return json.loads(value)
        if value_type == "int":
            return int(value)
        if value_type == "float":
            return float(value)
        if value_type == "bool":
            return value.lower() == "true"
        return value

    def _initialize_meta_db(self) -> None:
        with self._get_meta_connection(write=True) as conn:
            MetaDBMigrationRunner(conn).migrate()

    def _initialize_experiment_db(self, experiment_id: str) -> None:
        exp_dir = self._get_experiment_dir(experiment_id)
        exp_dir.mkdir(exist_ok=True)
        self._get_attachments_dir(experiment_id).mkdir(exist_ok=True)
        db_path = self._get_experiment_db_path(experiment_id)
        self._write_buffer.mark_created(str(db_path))

        with self.pool.get_connection(db_path, write=True) as conn:
            schema = read_experiment_schema(conn)
            self._check_readable(experiment_id, schema)
            self._prepare_schema(experiment_id, conn, schema, write=True, metrics=True)

    @staticmethod
    def _row_to_model(row: sqlite3.Row) -> Model:
        return Model(
            id=row[0],
            name=row[1],
            created_at=row[2],
            tags=json.loads(row[3]) if row[3] else [],
            path=row[4],
            size=row[5],
            experiment_id=row[6],
            source=row[7],
            description=row[8],
        )

    def _fetch_model(self, cursor: sqlite3.Cursor, model_id: str) -> Model | None:
        cursor.execute(
            "SELECT id, name, created_at, tags, path, size, experiment_id, source, description FROM models WHERE id = ?",
            (model_id,),
        )
        row = cursor.fetchone()
        return self._row_to_model(row) if row else None

    def initialize_experiment(
        self,
        experiment_id: str,
        group: str = "default",
        name: str | None = None,
        tags: list[str] | None = None,
        description: str | None = None,
        source: str | None = None,
    ) -> None:
        """
        Initializes an experiment by associating it with a group and storing its metadata in the database.

        Args:
            experiment_id: Unique identifier for the experiment.
            group: Group name to which the experiment belongs. If the group does not exist, it will
                be created. Defaults to "Default group".
            name: Optional name of the experiment. If not provided, the `experiment_id` will
                be used as the name.
            tags: Optional list of tags associated with the experiment.
            description: Optional description of the experiment.
            source: Path of the script or file that created the experiment.

        Raises:
            ValueError: If an experiment with the given ID already exists.
        """
        self._get_experiment_dir(experiment_id)
        with self._get_meta_connection(write=True) as conn:
            cursor = conn.cursor()

            cursor.execute("SELECT id FROM experiments WHERE id = ?", (experiment_id,))
            if cursor.fetchone() is not None:
                raise ValueError(f"Experiment '{experiment_id}' already exists")

            cursor.execute("SELECT id FROM experiment_groups WHERE name = ?", (group,))

            if row := cursor.fetchone():
                group_id = row[0]
            else:
                created_group = self.create_group(group)
                group_id = created_group.id

            tags_str = json.dumps(tags) if tags else None
            cursor.execute(
                """
                INSERT INTO experiments (id, name, group_id, tags, description, source, upload_status)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
                (
                    experiment_id,
                    name or experiment_id,
                    group_id,
                    tags_str,
                    description,
                    source,
                    "not_uploaded",
                ),
            )

            conn.commit()

        self._initialize_experiment_db(experiment_id)
        self.pool.mark_experiment_active(experiment_id)

    def _check_exp_exists(self, exp_id: str) -> None:
        if not self._get_experiment_db_path(exp_id).exists():
            raise ValueError(f"Experiment '{exp_id}' not found")

    def check_experiments_exists(self, experiment_ids: list[str]) -> None:
        for exp_id in experiment_ids:
            self._check_exp_exists(exp_id)

    def log_static(self, experiment_id: str, key: str, value: Any) -> None:  # noqa: ANN401
        """
        Logs a static parameter to the database for a given experiment.

        This method logs a static parameter with a specified key and value to the associated
        experiment. The parameter can be of type string, integer, float, boolean, or any other
        data structure that can be serialized into JSON. If a static parameter with the same key
        already exists, it will be updated.

        Args:
            experiment_id (str): The unique identifier of the experiment for which the static
                parameter is being logged.
            key (str): The key associated with the static parameter.
            value (Any): The value of the static parameter. It can be of type string, integer,
                float, boolean, or any serializable object.
        """
        self._ensure_experiment_initialized(experiment_id, write=True)

        with self._get_experiment_connection(experiment_id, write=True) as conn:
            cursor = conn.cursor()

            if np is not None and isinstance(value, np.generic):
                value = float(value) if isinstance(value, np.floating) else value.item()

            if isinstance(value, str | int | float | bool):
                value_str = str(value)
                value_type = type(value).__name__
            else:
                value_str = json.dumps(value)
                value_type = "json"

            cursor.execute(
                """
                INSERT OR REPLACE INTO static_params (key, value, value_type)
                VALUES (?, ?, ?)
            """,
                (key, value_str, value_type),
            )

            conn.commit()

    def log_dynamic(
        self, experiment_id: str, key: str, value: int | float, step: int | None = None
    ) -> None:
        """
        Logs a dynamic metric for a given experiment. This method allows updating or
        tracking metrics like performance indicators over multiple steps for analysis.

        Args:
            experiment_id (str): Identifier for the experiment where the metric will
                be stored. It must be a valid experiment ID initialized beforehand.
            key (str): The label or name of the metric being recorded. Used to
                differentiate between various tracked metrics.
            value (int | float): Numeric value of the metric being logged. Must be
                either an integer or a float.
            step (int | None, optional): The specific step number associated with this
                value. If not provided, the method defaults to the next available
                step, determined by the maximum recorded step for the specified key.

        Returns:
            None
        """
        legacy_rows = self._legacy_metric_rows.get(experiment_id)
        if legacy_rows is not None:
            raise LegacyMetricRowsError(legacy_rows.count, legacy_rows.example)
        # Validated before the store is touched: a refused write must not migrate it.
        value = float(value)
        key = _metric_key(key)
        if step is not None:
            step = metric_step(step)
        check_bindable((key, step, value))
        db_path, generation = self._ensure_experiment_initialized(
            experiment_id, metrics=True
        )
        logged_ms = _utc_now_ms()
        buffer = self._write_buffer
        buffer.make_room(db_path)
        # A missing step is allocated by the write hook inside the flush transaction,
        # so writers sharing the store never get the same one.
        if not buffer.enqueue(
            db_path,
            generation,
            METRIC_POINT_SQL,
            (key, step, value, logged_ms),
            metric_point=True,
        ):
            raise ValueError(f"Experiment {experiment_id} not initialized")

    def log_checkpoint(
        self, experiment_id: str, path: str, step: int | None, fmt: str | None
    ) -> None:
        self._ensure_experiment_initialized(experiment_id, metrics=True)
        with self._get_experiment_connection(experiment_id, write=True) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO checkpoints (step, path, size, format, logged_ms)
                SELECT coalesce(?, max(step) + 1, 0), ?, ?, ?, ?
                FROM (SELECT max(step) AS step FROM checkpoints UNION ALL
                      SELECT CAST(value AS INTEGER) FROM experiment_info WHERE key = 'rerun_step')
                """,
                (step, path, checkpoint_size(path), fmt, _utc_now_ms()),
            )
            conn.commit()

    def get_checkpoints(self, experiment_id: str) -> list[Checkpoint]:
        with self._open_experiment(experiment_id) as (conn, schema):
            if schema.revision < 5:
                return []
            return [
                Checkpoint(*row)
                for row in conn.execute(
                    "SELECT step, path, size, format, logged_ms FROM checkpoints ORDER BY step"
                )
            ]

    def find_experiment(self, identifier: str) -> Experiment | None:
        if experiment := self.get_experiment(identifier):
            return experiment
        with self._get_meta_connection() as conn:
            matches = conn.execute(
                "SELECT id FROM experiments WHERE name = ? LIMIT 2", (identifier,)
            ).fetchall()
        if len(matches) > 1:
            raise ValueError("Ambiguous experiment name. Use the experiment ID.")
        return self.get_experiment(matches[0][0]) if matches else None

    def get_reruns(self, experiment_id: str) -> list[dict[str, Any]]:
        with self._get_meta_connection() as conn:
            return [
                {"id": child, "name": name, "group_id": group, "step": step}
                for child, name, group, step in conn.execute(
                    "SELECT id, name, group_id, rerun_step FROM experiments WHERE rerun_of = ? ORDER BY created_at",
                    (experiment_id,),
                )
            ]

    def get_rerun(self, experiment_id: str) -> dict[str, Any] | None:
        with self._get_meta_connection() as conn:
            row = conn.execute(
                """
                SELECT e.rerun_of, e.rerun_step, p.name, p.group_id
                FROM experiments e LEFT JOIN experiments p ON e.rerun_of = p.id
                WHERE e.id = ? AND e.rerun_of IS NOT NULL
                """,
                (experiment_id,),
            ).fetchone()
        if not row:
            return None
        parent, step, name, group_id = row
        with self._get_experiment_connection(experiment_id) as conn:
            info = dict(conn.execute("SELECT key, value FROM experiment_info"))
            result = {
                "id": parent,
                "step": step,
                "group_id": group_id,
                "name": name or info.get("rerun_of_name") or parent,
            }
            if "rerun_time_shift_ms" in info:
                origin = int(info["rerun_origin_ms"])
                shifts = json.loads(info.get("rerun_previous_shifts", "[]"))
                # The last copied timestamp is needed even if the boundary
                # falls inside a single aggregated bucket on the time axis.
                copied = {
                    key: logged - origin - sum(gap for end, gap in shifts if last > end)
                    for key, last, logged in conn.execute(
                        """
                        SELECT k.key, p.step, p.logged_ms FROM metric_keys k
                        CROSS JOIN metric_points p ON p.metric_id = k.id AND p.step = (
                            SELECT max(step) FROM metric_points WHERE metric_id = k.id AND step <= ?
                        ) WHERE k.key NOT GLOB 'system/*' AND p.logged_ms IS NOT NULL
                        """,
                        (step,),
                    )
                }
                result.update(
                    origin_ms=origin,
                    previous_shifts=shifts,
                    copied_ms=copied,
                    time_shift_ms=int(info["rerun_time_shift_ms"]),
                )
        return result

    def record_rerun(
        self,
        experiment_id: str,
        parent_id: str,
        parent_name: str,
        checkpoint: Checkpoint,
        source: Experiment | None,
    ) -> None:
        step = checkpoint.step
        info = {
            "rerun_of_id": parent_id,
            "rerun_of_name": parent_name,
            "rerun_step": str(step),
        }
        # A separate connection keeps the source read-only and detaches it
        # on close even when the copy fails. No checkpoint files are opened.
        path = self._get_experiment_db_path(experiment_id)
        with (
            contextlib.closing(
                sqlite3.connect(path.absolute().as_uri() + "?mode=rw", uri=True)
            ) as db,
            db,
        ):
            if source is not None:
                parent = self._get_experiment_db_path(parent_id)
                db.execute(
                    "ATTACH DATABASE ? AS original",
                    (parent.absolute().as_uri() + "?mode=ro",),
                )
                db.execute("BEGIN")
                db.execute(
                    """
                    INSERT INTO metric_keys (id, key)
                    SELECT id, key FROM original.metric_keys k
                    WHERE key NOT GLOB 'system/*' AND EXISTS (
                        SELECT 1 FROM original.metric_points WHERE metric_id = k.id AND step <= ?
                    )
                """,
                    (step,),
                )
                points = db.execute(
                    """
                    INSERT INTO metric_points (metric_id, step, value, logged_ms)
                    SELECT metric_id, step, value, logged_ms FROM original.metric_points
                    WHERE step <= ? AND metric_id IN (SELECT id FROM metric_keys)
                """,
                    (step,),
                ).rowcount
                # Copy intact buckets directly. Only the bucket containing
                # the checkpoint can be cut at each level.
                db.execute(
                    """
                    INSERT INTO metric_buckets
                    SELECT level, metric_id, bucket, count, finite_count, min, max, sum,
                           first_step, last_step, first_logged_ms, last_logged_ms
                    FROM original.metric_buckets
                    WHERE last_step <= ? AND metric_id IN (SELECT id FROM metric_keys)
                """,
                    (step,),
                )
                refresh_buckets(
                    db,
                    {
                        (key, step >> (2 * BUCKET_MIN_LEVEL))
                        for (key,) in db.execute("SELECT id FROM metric_keys")
                    },
                )

                # Distribution IDs are positions in the combined panel list.
                # Compact it around omitted media, system metrics and later keys.
                metrics = iter(
                    db.execute("""
                    SELECT id IN (SELECT id FROM metric_keys) FROM original.metric_keys ORDER BY id
                """)
                )
                media = {
                    row[0] for row in db.execute("SELECT id FROM original.media_keys")
                }
                position = 0
                previous = 0
                for old_id, key, keep in db.execute(
                    """
                    SELECT id, key, EXISTS (
                        SELECT 1 FROM original.distribution_points WHERE distribution_id = k.id AND step <= ?
                    ) FROM original.distribution_keys k ORDER BY id
                """,
                    (step,),
                ):
                    for index in range(previous + 1, old_id):
                        if index not in media:
                            position += next(metrics)[0]
                    previous = old_id
                    if keep:
                        position += 1
                        db.execute(
                            "INSERT INTO distribution_keys VALUES (?, ?)",
                            (position, key),
                        )
                        points += db.execute(
                            """
                            INSERT INTO distribution_points
                            SELECT ?, step, min, max, counts, nan_count, inf_count, logged_ms
                            FROM original.distribution_points WHERE distribution_id = ? AND step <= ?
                        """,
                            (position, old_id, step),
                        ).rowcount
                if points and checkpoint.logged_ms is not None:
                    prior = dict(
                        db.execute("SELECT key, value FROM original.experiment_info")
                    )
                    info["rerun_origin_ms"] = prior.get(
                        "rerun_origin_ms",
                        str(int(source.created_at.timestamp() * 1000)),
                    )
                    if "rerun_time_shift_ms" in prior:
                        shifts = json.loads(prior.get("rerun_previous_shifts", "[]"))
                        shifts.append(
                            [
                                int(prior["rerun_step"]),
                                int(prior["rerun_time_shift_ms"]),
                            ]
                        )
                        info["rerun_previous_shifts"] = json.dumps(shifts)
            start = _utc_now_ms()
            if "rerun_origin_ms" in info and checkpoint.logged_ms is not None:
                info["rerun_time_shift_ms"] = str(start - checkpoint.logged_ms)
            db.executemany(
                "INSERT INTO experiment_info (key, value) VALUES (?, ?)", info.items()
            )
        with self._get_meta_connection(write=True) as conn:
            conn.execute(
                "UPDATE experiments SET rerun_of = ?, rerun_step = ?, created_at = ? WHERE id = ?",
                (
                    parent_id,
                    step,
                    datetime.fromtimestamp(start / 1000, UTC).strftime(
                        "%Y-%m-%d %H:%M:%S.%f"
                    ),
                    experiment_id,
                ),
            )
            conn.commit()

    def _write_media_file(
        self,
        experiment_id: str,
        folder: str,
        kind: str,
        data: bytes | str | Path,
        cleanup: contextlib.ExitStack,
    ) -> tuple[str, str, int]:
        formats = {
            "image": ("png", "jpg", "jpeg", "gif", "webp"),
            "audio": ("wav", "mp3", "ogg"),
            "video": ("mp4", "webm", "ogv"),
        }
        if kind not in formats:
            raise ValueError(f"Unsupported media kind: {kind}")
        source = None if isinstance(data, bytes) else Path(data)
        extension = source.suffix.lower().lstrip(".") if source else formats[kind][0]
        if extension not in formats[kind]:
            raise ValueError(f"Unsupported {kind} file extension: {extension}")
        if source and not source.is_file():
            raise FileNotFoundError(source)

        self._ensure_experiment_initialized(experiment_id, metrics=True)
        attachment_id = str(uuid.uuid4())
        name = f"_media/{folder}/{attachment_id}.{extension}"
        path = self._get_attachment_path(experiment_id, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as target:
            cleanup.callback(path.unlink, missing_ok=True)
            if isinstance(data, bytes):
                target.write(data)
            else:
                with Path(data).open("rb") as stream:
                    shutil.copyfileobj(stream, target)
            return attachment_id, name, target.tell()

    def log_media(
        self,
        experiment_id: str,
        key: str,
        kind: str,
        data: bytes | str | Path,
        step: int | None,
        item: str,
    ) -> None:
        if not isinstance(key, str) or not key or not isinstance(item, str):
            raise ValueError("Expected a nonempty media name and a string item")
        step = metric_step(step) if step is not None else None
        check_bindable((key, item, step))
        # Publish fresh files only when their database transaction commits.
        with contextlib.ExitStack() as cleanup:
            attachment_id, name, size = self._write_media_file(
                experiment_id, "panels", kind, data, cleanup
            )
            with self._get_experiment_connection(experiment_id, write=True) as conn:
                conn.execute(
                    f"""
                    INSERT OR IGNORE INTO media_keys (id, key, kind)
                    VALUES ({_NEXT_PANEL_POSITION}, ?, ?)
                    """,
                    (key, kind),
                )
                media_id, existing = conn.execute(
                    "SELECT id, kind FROM media_keys WHERE key = ?", (key,)
                ).fetchone()
                if existing != kind:
                    raise ValueError(f"{key!r} already holds {existing} items")
                if step is None:
                    last = conn.execute(
                        "SELECT max(step) FROM media_items WHERE media_id = ?",
                        (media_id,),
                    ).fetchone()[0]
                    step = highest_step(last, rerun_step(conn)) + 1
                old = conn.execute(
                    "SELECT file_path FROM media_items WHERE media_id=? AND step=? AND item=?",
                    (media_id, step, item),
                ).fetchone()
                conn.execute(
                    "INSERT INTO attachments (id, name, file_path, size) VALUES (?, ?, ?, ?)",
                    (attachment_id, name, name, size),
                )
                conn.execute(
                    """
                    INSERT OR REPLACE INTO media_items
                        (media_id, step, item, file_path, size, logged_ms)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (media_id, step, item, name, size, _utc_now_ms()),
                )
                if old:
                    if not re.fullmatch(
                        r"_media/panels/[a-f0-9-]{36}\.[a-z0-9]+", old[0]
                    ):
                        raise ValueError("Invalid media attachment path")
                    conn.execute("DELETE FROM attachments WHERE name = ?", old)
                conn.commit()
            cleanup.pop_all()
        if old:
            # Remove only a generated file in the same folder, never a path
            # supplied by a caller or a symlink target.
            folder = self._get_attachment_path(experiment_id, "_media/panels")
            (folder / Path(old[0]).name).unlink(missing_ok=True)

    def get_media_panels(self, experiment_id: str) -> list[MediaPanel]:
        with self._open_experiment(experiment_id) as (conn, schema):
            if schema.revision < 5:
                return []
            return [
                MediaPanel(*row)
                for row in conn.execute(
                    "SELECT id, key, kind FROM media_keys ORDER BY id"
                )
            ]

    def get_media_items(self, experiment_id: str, key: str) -> list[MediaItem]:
        with self._open_experiment(experiment_id) as (conn, schema):
            if schema.revision < 5:
                return []
            return [
                MediaItem(*row)
                for row in conn.execute(
                    """
                    SELECT step, item, file_path, size, logged_ms FROM media_items
                    WHERE media_id = (SELECT id FROM media_keys WHERE key = ?)
                    ORDER BY step, item
                    """,
                    (key,),
                )
            ]

    def log_distributions(
        self,
        experiment_id: str,
        histograms: dict[str, Histogram],
        step: int | None,
        *,
        minimum_step: int = -(2**63),
    ) -> None:
        for key in histograms:
            check_bindable((key, step, minimum_step))
        self._ensure_experiment_initialized(experiment_id, metrics=True)
        logged_ms = _utc_now_ms()
        with self._get_experiment_connection(experiment_id, write=True) as conn:
            if step is None and (floor := rerun_step(conn)) is not None:
                minimum_step = max(minimum_step, floor + 1)
            for key, data in histograms.items():
                conn.execute(
                    f"""
                    INSERT OR IGNORE INTO distribution_keys (id, key)
                    VALUES ({_NEXT_PANEL_POSITION}, ?)
                    """,
                    (key,),
                )
                conn.execute(
                    """
                    INSERT OR REPLACE INTO distribution_points
                        (distribution_id, step, min, max, counts, nan_count, inf_count, logged_ms)
                    -- Count skipped calls without overwriting an implicit step
                    -- already logged for this name by another writer.
                    SELECT id, coalesce(?, max(?, coalesce((
                        SELECT max(step) + 1 FROM distribution_points
                        WHERE distribution_id = distribution_keys.id
                    ), 0))), ?, ?, ?, ?, ?, ?
                    FROM distribution_keys WHERE key = ?
                    """,
                    (
                        step,
                        minimum_step,
                        data.min,
                        data.max,
                        json.dumps(data.counts, separators=(",", ":")),
                        data.nan_count,
                        data.inf_count,
                        logged_ms,
                        key,
                    ),
                )
            conn.commit()

    def get_distribution_panels(self, experiment_id: str) -> list[DistributionPanel]:
        with self._open_experiment(experiment_id) as (conn, schema):
            if schema.revision < 5:
                return []
            return [
                DistributionPanel(*row)
                for row in conn.execute(
                    "SELECT id, key FROM distribution_keys ORDER BY id"
                )
            ]

    def get_distribution_points(
        self, experiment_id: str, key: str
    ) -> list[DistributionPoint]:
        with self._open_experiment(experiment_id) as (conn, schema):
            if schema.revision < 5:
                return []
            return [
                DistributionPoint(step, low, high, json.loads(counts), nan, inf, logged)
                for step, low, high, counts, nan, inf, logged in conn.execute(
                    """
                    SELECT step, min, max, counts, nan_count, inf_count, logged_ms
                    FROM distribution_points
                    WHERE distribution_id = (SELECT id FROM distribution_keys WHERE key = ?)
                    ORDER BY step
                    """,
                    (key,),
                )
            ]

    def log_attachment(
        self, experiment_id: str, name: str, data: bytes | str, binary: bool = False
    ) -> None:
        """
        Logs an attachment for a specific experiment by saving the data to a file and updating
        the corresponding database record.

        Args:
            experiment_id (str): The unique identifier of the experiment where the attachment
                will be logged.
            name (str): The name of the attachment file.
            data (bytes | str): The content of the attachment to be logged. This must be either
                bytes or a string.
            binary (bool): Whether the attachment data should be saved in binary mode. Defaults
                to False.

        Raises:
            ValueError: If the provided `data` is not of type `bytes` or `str`.
        """
        self._ensure_experiment_initialized(experiment_id, write=True)

        if not isinstance(data, bytes | str):
            raise ValueError("Attachment data must be bytes or str")

        file_path = self._get_attachment_path(experiment_id, name)
        relative = file_path.relative_to(
            self._get_attachments_dir(experiment_id).resolve()
        )
        for parts in (PureWindowsPath(name).parts, relative.parts):
            if parts and parts[0].casefold() == "_media":
                raise ValueError("The _media folder is reserved for logged media")
        if not relative.parts:
            raise ValueError("Attachment path must name a file")
        file_path.parent.mkdir(parents=True, exist_ok=True)

        with file_path.open("wb+" if binary else "w+") as f:
            f.write(data)
        size = file_path.stat().st_size

        with self._get_experiment_connection(experiment_id, write=True) as conn:
            cursor = conn.cursor()

            relative_path = str(relative)
            cursor.execute("SELECT id FROM attachments WHERE name = ?", (name,))
            existing = cursor.fetchone()
            if existing and existing[0] is not None:
                cursor.execute(
                    "UPDATE attachments SET file_path = ?, size = ? WHERE name = ?",
                    (relative_path, size, name),
                )
            elif existing:
                cursor.execute(
                    "UPDATE attachments SET id = ?, file_path = ?, size = ? WHERE name = ?",
                    (str(uuid.uuid4()), relative_path, size, name),
                )
            else:
                cursor.execute(
                    "INSERT INTO attachments (id, name, file_path, size) VALUES (?, ?, ?, ?)",
                    (str(uuid.uuid4()), name, relative_path, size),
                )

            conn.commit()

    def log_span(
        self,
        experiment_id: str,
        trace_id: str,
        span_id: str,
        name: str,
        start_time_unix_nano: int,
        end_time_unix_nano: int,
        parent_span_id: str | None = None,
        kind: int = 0,
        status_code: int = 0,
        status_message: str | None = None,
        attributes: dict[str, Any] | None = None,  # noqa: ANN401
        events: list[dict[str, Any]] | None = None,  # noqa: ANN401
        links: list[dict[str, Any]] | None = None,  # noqa: ANN401
        trace_flags: int = 0,
    ) -> None:
        """
        Logs a span into the database for a specific experiment. This function inserts or replaces
        a span record in the `spans` table associated with a given experiment. It allows the user
        to register spans with detailed metadata including trace IDs, span attributes, events,
        links, timestamps, and status information.

        Args:
            experiment_id (str): Identifier for the experiment to which the span belongs.
            trace_id (str): Unique identifier for the trace.
            span_id (str): Unique identifier for the span.
            name (str): Name associated with the span.
            start_time_unix_nano (int): Span start time in nanoseconds since Unix epoch.
            end_time_unix_nano (int): Span end time in nanoseconds since Unix epoch.
            parent_span_id (str | None): Identifier for the parent span, or None if root span.
            kind (int): Type of the span (e.g., internal, server, client).
            status_code (int): Status code of the span (e.g., OK, ERROR).
            status_message (str | None): Human-readable description of the span's status,
                                         or None if not provided.
            attributes (dict[str, Any] | None): Arbitrary span attributes, or None if not provided.
            events (list[dict[str, Any]] | None): List of event dictionaries associated with the span,
                                                  or None if no events are present.
            links (list[dict[str, Any]] | None): List of link dictionaries associated with the span,
                                                 or None for no links.
            trace_flags (int): Flags providing additional trace information.

        Raises:
            ValueError: If the specified experiment does not exist, or has not been initialized.
        """
        db_path, generation = self._ensure_experiment_initialized(
            experiment_id, write=True
        )

        attributes_json = json.dumps(attributes) if attributes else None
        events_json = json.dumps(events) if events else None
        links_json = json.dumps(links) if links else None

        if not self._write_buffer.append(
            db_path,
            generation,
            """
            INSERT OR REPLACE INTO spans (
                trace_id, span_id, parent_span_id, name, kind,
                start_time_unix_nano, end_time_unix_nano,
                status_code, status_message,
                attributes, events, links, trace_flags, dfs_span_type, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                trace_id,
                span_id,
                parent_span_id,
                name,
                kind,
                start_time_unix_nano,
                end_time_unix_nano,
                status_code,
                status_message,
                attributes_json,
                events_json,
                links_json,
                trace_flags,
                guess_span_type(attributes).value if attributes else 0,
                _sqlite_utc_now(),
            ),
        ):
            raise ValueError(f"Experiment {experiment_id} not initialized")

    def log_eval_sample(
        self,
        experiment_id: str,
        eval_id: str,
        dataset_id: str,
        inputs: dict[str, Any],  # noqa: ANN401
        outputs: dict[str, Any] | None = None,  # noqa: ANN401
        references: dict[str, Any] | None = None,  # noqa: ANN401
        scores: dict[str, Any] | None = None,  # noqa: ANN401
        metadata: dict[str, Any] | None = None,  # noqa: ANN401
    ) -> None:
        """
        Logs evaluation sample data into the database for a given experiment.

        This function inserts or updates evaluation data related to a specific experiment
        identified by its ID. Each evaluation includes information about the dataset,
        inputs, outputs, references, scores, and additional metadata. The function
        serializes the provided data into JSON format to store in the database.

        Args:
            experiment_id: Unique identifier of the experiment for which the evaluation
                is being logged.
            eval_id: Unique identifier of the evaluation sample within the experiment.
            dataset_id: Identifier of the dataset associated with the evaluation.
            inputs: A dictionary containing input data for the evaluation sample.
            outputs: A dictionary containing output data generated during the evaluation.
                It can be None if no outputs are available.
            references: A dictionary containing reference data or ground truth values
                for the evaluation. It can be None if no references are provided.
            scores: A dictionary containing evaluation scores or metrics. It can be None
                if no scores are available.
            metadata: A dictionary containing additional metadata information related to
                the evaluation sample. It can be None if no metadata is provided.
        """
        db_path, generation = self._ensure_experiment_initialized(
            experiment_id, write=True
        )
        sql = """
            INSERT OR REPLACE INTO evals (
                id, dataset_id, inputs, outputs, refs, scores, metadata,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        # REPLACE deletes the old row, so created_at restarts too.
        now = _sqlite_utc_now()
        attachments: list[tuple[str, str, int]] = []

        def encode(field: dict[str, Any]) -> str:
            converted = field.copy()
            for key, value in field.items():
                if isinstance(value, EvalMedia):
                    uid, name, size = self._write_media_file(
                        experiment_id, "evals", value.kind, value.data, cleanup
                    )
                    attachments.append((uid, name, size))
                    converted[key] = {
                        "_media": {"kind": value.kind, "file_path": name, "size": size}
                    }
            return json.dumps(converted)

        with contextlib.ExitStack() as cleanup:
            params = (
                eval_id,
                dataset_id,
                encode(inputs),
                encode(outputs) if outputs else None,
                encode(references) if references else None,
                json.dumps(scores) if scores else None,
                json.dumps(metadata) if metadata else None,
                now,
                now,
            )
            # Keep ordinary evals buffered. Even a text-only replacement can
            # retire files once this experiment has logged eval media.
            if (
                not attachments
                and not (Path(db_path).parent / "attachments/_media/evals").is_dir()
            ):
                if not self._write_buffer.append(db_path, generation, sql, params):
                    raise ValueError(f"Experiment {experiment_id} not initialized")
                return

            folder = self._get_attachment_path(experiment_id, "_media/evals")
            # Scope attachment IDs to the sample, so replacements can find
            # their files via the primary key without trusting old eval JSON.
            prefix = (
                uuid.uuid5(uuid.NAMESPACE_OID, json.dumps([dataset_id, eval_id])).hex
                + "-"
            )
            with self._get_experiment_connection(experiment_id, write=True) as conn:
                conn.execute(sql, params)
                old = conn.execute(
                    "SELECT name FROM attachments WHERE id GLOB ?", (prefix + "*",)
                ).fetchall()
                conn.execute("DELETE FROM attachments WHERE id GLOB ?", (prefix + "*",))
                conn.executemany(
                    "INSERT INTO attachments (id, name, file_path, size) VALUES (?, ?, ?, ?)",
                    [
                        (prefix + uid, name, name, size)
                        for uid, name, size in attachments
                    ],
                )
                conn.commit()
            cleanup.pop_all()
        for (name,) in old:
            if re.fullmatch(r"_media/evals/[a-f0-9-]{36}\.[a-z0-9]+", name):
                (folder / Path(name).name).unlink(missing_ok=True)

    def link_eval_sample_to_trace(
        self,
        experiment_id: str,
        eval_dataset_id: str,
        eval_id: str,
        trace_id: str,
    ) -> None:
        """
        Links an evaluation sample to a trace by creating or updating an entry in the
        eval_traces_bridge table. This is used to associate evaluation results with
        trace data for a given experiment context.

        Args:
            experiment_id: Identifier of the experiment containing the database.
            eval_dataset_id: Identifier of the dataset in which the evaluation resides.
            eval_id: Identifier of the evaluation to be linked.
            trace_id: Identifier of the trace to be associated with the evaluation sample.
        """
        db_path, generation = self._ensure_experiment_initialized(
            experiment_id, write=True
        )
        with self._get_experiment_connection(experiment_id) as conn:
            cursor = conn.cursor()

            cursor.execute(
                "SELECT 1 FROM evals WHERE dataset_id = ? AND id = ?",
                (eval_dataset_id, eval_id),
            )
            if not cursor.fetchone():
                raise ValueError(
                    f"Eval {eval_id} in dataset {eval_dataset_id} not found"
                )

            cursor.execute("SELECT 1 FROM spans WHERE trace_id = ?", (trace_id,))
            if not cursor.fetchone():
                raise ValueError(f"Trace {trace_id} not found")

        if not self._write_buffer.append(
            db_path,
            generation,
            """
            INSERT OR REPLACE INTO eval_traces_bridge (
                id, eval_dataset_id, eval_id, trace_id, created_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (str(uuid.uuid4()), eval_dataset_id, eval_id, trace_id, _sqlite_utc_now()),
        ):
            raise ValueError(f"Experiment {experiment_id} not initialized")

    def get_experiment_data(self, experiment_id: str) -> ExperimentData:  # noqa: ANN401, C901
        """
        Retrieves and constructs the experiment data for a specified experiment ID from the
        corresponding database. It encompasses metadata, static parameters, dynamic metrics,
        and attachments associated with the experiment.

        Args:
            experiment_id (str): Unique identifier for the experiment.

        Returns:
            ExperimentData: An object containing all experiment data, including metadata,
            static parameters, dynamic metrics, and attachments.

        Raises:
            ValueError: If the experiment with the given experiment ID is not found.
        """
        self._ensure_experiment_initialized(experiment_id)
        with self._open_experiment(experiment_id) as (conn, schema):
            cursor = conn.cursor()

            cursor.execute("SELECT key, value, value_type FROM static_params")
            static_params = {}
            for key, value, value_type in cursor.fetchall():
                static_params[key] = self._convert_static_param_value(value, value_type)

            cursor.execute(
                "SELECT k.key, p.value, p.step FROM metric_keys k "
                "JOIN metric_points p ON p.metric_id = k.id ORDER BY k.key, p.step"
                if schema.has_metric_points
                else "SELECT key, value, step FROM dynamic_metrics ORDER BY key, step"
            )
            dynamic_metrics: dict[str, list[dict[str, Any]]] = {}
            for key, value, step in cursor.fetchall():
                if key not in dynamic_metrics:
                    dynamic_metrics[key] = []
                dynamic_metrics[key].append({"value": value, "step": step})

            cursor.execute("SELECT name, file_path, created_at FROM attachments")
            attachments = {}
            for name, file_path, created_at in cursor.fetchall():
                attachments[name] = {
                    "file_path": file_path,
                    "created_at": created_at,
                }

        # The experiment lock is released first: other readers take meta, then experiment.
        with self._get_meta_connection() as meta_conn:
            meta_cursor = meta_conn.cursor()
            meta_cursor.execute(
                "SELECT name, created_at, status, group_id, tags, duration, description, "
                "metadata, upload_status "
                "FROM experiments WHERE id = ?",
                (experiment_id,),
            )
            meta_row = meta_cursor.fetchone()

            if not meta_row:
                msg = f"Experiment {experiment_id} not found"
                raise ValueError(msg)

            return ExperimentData(
                experiment_id=experiment_id,
                metadata=ExperimentMetaData(
                    name=meta_row[0],
                    created_at=meta_row[1],
                    status=meta_row[2],
                    group_id=meta_row[3],
                    tags=json.loads(meta_row[4]) if meta_row[4] else [],
                    duration=meta_row[5],
                    description=meta_row[6],
                    metadata=json.loads(meta_row[7]) if meta_row[7] else {},
                    upload_status=meta_row[8] or "unknown",
                ),
                static_params=static_params,
                dynamic_metrics=dynamic_metrics,
                attachments=attachments,
            )

    def get_attachment(self, experiment_id: str, name: str) -> bytes:
        """
        Fetches the content of a specific attachment file associated with an experiment.

        This method retrieves the contents of an attachment file from the directory
        corresponding to a given experiment. The file is identified by its name and
        the ID of the experiment. If the experiment has not been initialized or
        the specified attachment cannot be found, appropriate errors are raised.

        Args:
            experiment_id (str): Identifier for the experiment whose attachment is
                being accessed.
            name (str): Name of the attachment file to retrieve.

        Returns:
            Any: The binary content of the specified attachment file.

        Raises:
            ValueError: If the specified attachment file is not found within the
                directory of the given experiment.
        """
        self._ensure_experiment_initialized(experiment_id)

        file_path = self._get_attachment_path(experiment_id, name)

        if not file_path.is_file():
            raise ValueError(
                f"Attachment {name} not found in experiment {experiment_id}"
            )

        with file_path.open("rb") as f:
            return f.read()

    def list_attachments(self, experiment_id: str) -> list[AttachmentRecord]:
        self._ensure_experiment_initialized(experiment_id)
        with self._get_experiment_connection(experiment_id) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id, name, file_path, size, created_at FROM attachments ORDER BY file_path"
            )
            return [
                AttachmentRecord(
                    id=id_,
                    name=name,
                    file_path=file_path or "",
                    size=size,
                    created_at=created_at,
                )
                for id_, name, file_path, size, created_at in cursor.fetchall()
            ]

    def list_attachments_tree(
        self, experiment_id: str, parent_path: str | None = None
    ) -> list[FileNode]:
        """
        Retrieves a structured representation of the attachments associated with a specific
        experiment, organized as a tree. Distinguishes between individual files and folders,
        aggregating folder sizes based on their contents.

        Args:
            experiment_id: A string representing the identifier for the experiment whose
                attachments are being queried.
            parent_path: An optional string representing the parent folder path used as a
                base for filtering and structuring the attachments. Defaults to None.

        Returns:
            A list of `FileNode` objects organized into a tree structure. Each `FileNode`
            represents either a file or a folder. Files have their size specified, while
            folder sizes are aggregated based on their contents.
        """
        self._ensure_experiment_initialized(experiment_id)
        self._get_attachment_path(experiment_id, parent_path or "")
        with self._get_experiment_connection(experiment_id) as conn:
            cursor = conn.cursor()

            prefix = (parent_path.rstrip("/") + "/") if parent_path else ""

            if prefix:
                cursor.execute(
                    "SELECT name, size FROM attachments WHERE substr(name, 1, ?) = ? ORDER BY name",
                    (len(prefix), prefix),
                )
            else:
                cursor.execute("SELECT name, size FROM attachments ORDER BY name")

            result: list[FileNode] = []
            folder_sizes: dict[str, int] = {}

            for name, size in cursor.fetchall():
                try:
                    self._get_attachment_path(experiment_id, name)
                except ValueError:
                    continue
                relative = name[len(prefix) :]
                parts = relative.split("/")

                if len(parts) == 1:
                    result.append(
                        FileNode(name=parts[0], type="file", size=size, path=name)
                    )
                else:
                    folder_name = parts[0]
                    folder_path = prefix + folder_name
                    folder_sizes[folder_path] = folder_sizes.get(folder_path, 0) + (
                        size or 0
                    )

            for folder_path, total_size in folder_sizes.items():
                folder_name = folder_path[len(prefix) :]
                result.append(
                    FileNode(
                        name=folder_name,
                        type="folder",
                        path=folder_path,
                        size=total_size,
                    )
                )

            return result

    def list_experiments(self) -> list[Experiment]:  # noqa: ANN401
        """
        Retrieves and returns a list of all experiments stored in the database.

        The method queries the database to fetch experiment details such as
        ID, name, creation date, status, group ID, associated tags, static
        parameters, and dynamic parameters. The information is used to construct
        a list of `Experiment` objects which represent the stored experiments.

        Returns:
            list[Experiment]: A list of `Experiment` objects containing information
            about each experiment retrieved from the database.
        """
        with self._get_meta_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT id, name, created_at, status, group_id, tags, static_params, dynamic_params, duration, description, source, metadata, upload_status
                FROM experiments
                """
            )
            experiments = []
            for row in cursor.fetchall():
                experiments.append(
                    Experiment(
                        id=row[0],
                        name=row[1],
                        created_at=row[2],
                        status=row[3],
                        group_id=row[4],
                        tags=json.loads(row[5]) if row[5] else [],
                        static_params=json.loads(row[6]) if row[6] else {},
                        dynamic_params=json.loads(row[7]) if row[7] else {},
                        duration=row[8],
                        description=row[9],
                        source=row[10],
                        metadata=json.loads(row[11]) if row[11] else {},
                        upload_status=row[12] or "unknown",
                    )
                )
            return experiments

    def get_group_experiments_static_params_keys(self, group_id: str) -> list[str]:
        with self._get_meta_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id FROM experiments WHERE group_id = ?", (group_id,))
            experiment_ids = [row[0] for row in cursor.fetchall()]

            keys: set[str] = set()
            for experiment_id in experiment_ids:
                if not self._get_experiment_db_path(experiment_id).exists():
                    continue
                with self._get_experiment_connection(experiment_id) as exp_conn:
                    exp_cursor = exp_conn.cursor()
                    exp_cursor.execute("SELECT DISTINCT key FROM static_params")
                    keys.update(row[0] for row in exp_cursor.fetchall())

            return sorted(keys)

    def get_group_experiments_dynamic_metrics_keys(self, group_id: str) -> list[str]:
        with self._get_meta_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id FROM experiments WHERE group_id = ?", (group_id,))
            experiment_ids = [row[0] for row in cursor.fetchall()]

            keys: set[str] = set()
            for experiment_id in experiment_ids:
                if not self._get_experiment_db_path(experiment_id).exists():
                    continue
                with self._open_experiment(experiment_id) as (exp_conn, schema):
                    exp_cursor = exp_conn.cursor()
                    exp_cursor.execute(
                        f"SELECT key FROM metric_keys k WHERE {_HAS_POINTS}"
                        if schema.has_metric_points
                        else "SELECT DISTINCT key FROM dynamic_metrics"
                    )
                    keys.update(row[0] for row in exp_cursor.fetchall())

            return sorted(keys)

    def resolve_experiment_sort_column(self, group_id: str, sort_by: str) -> str | None:
        """
        Resolves the json_sort_column for list_group_experiments_pagination.

        Specific to experiments: checks dynamic_params and static_params keys.
        - None              → sort_by is a standard experiment column
        - "dynamic_params"  → sort_by is a dynamic metric key
        - "static_params"   → sort_by is a static param key
        - raises ValueError → sort_by is unknown
        """
        if sort_by in self._STANDARD_EXPERIMENT_SORT_COLUMNS:
            return None
        if sort_by in self.get_group_experiments_dynamic_metrics_keys(group_id):
            return "dynamic_params"
        if sort_by in self.get_group_experiments_static_params_keys(group_id):
            return "static_params"
        raise ValueError(
            f"Invalid sort_by '{sort_by}'. Must be one of "
            f"{sorted(self._STANDARD_EXPERIMENT_SORT_COLUMNS)} "
            "or a valid dynamic metric / static param key."
        )

    def resolve_groups_experiment_sort_column(
        self, group_ids: list[str], sort_by: str
    ) -> str | None:
        """
        Resolves the json_sort_column for list_groups_experiments_pagination.

        Checks across all provided groups.
        - None              → sort_by is a standard experiment column
        - "dynamic_params"  → sort_by is a dynamic metric key in any group
        - "static_params"   → sort_by is a static param key in any group
        - raises ValueError → sort_by is unknown across all groups
        """
        if sort_by in self._STANDARD_EXPERIMENT_SORT_COLUMNS:
            return None
        for group_id in group_ids:
            if sort_by in self.get_group_experiments_dynamic_metrics_keys(group_id):
                return "dynamic_params"
            if sort_by in self.get_group_experiments_static_params_keys(group_id):
                return "static_params"
        raise ValueError(
            f"Invalid sort_by '{sort_by}'. Must be one of "
            f"{sorted(self._STANDARD_EXPERIMENT_SORT_COLUMNS)} "
            "or a valid dynamic metric / static param key."
        )

    def record_heartbeat(self, experiment_id: str) -> None:
        with self._get_meta_connection(write=True) as conn:
            conn.execute(
                "UPDATE experiments SET alive_ms = ? WHERE id = ? AND status = 'active'",
                (_utc_now_ms(), experiment_id),
            )
            conn.commit()

    def get_run_status(self, experiment_id: str) -> RunStatus | None:  # noqa: C901
        with self._get_meta_connection() as conn:
            row = conn.execute(
                "SELECT status, created_at, alive_ms FROM experiments WHERE id = ?",
                (experiment_id,),
            ).fetchone()
        if row is None:
            return None
        status, created, alive = row
        now = _utc_now_ms()
        active = status == "active"
        # Older writers never sent a heartbeat.
        running = active and (alive is None or now - alive < 120_000)
        result = RunStatus(status, running)
        if active and not running:
            return result

        # Use a separate read snapshot. The sampler must neither flush pending
        # writes nor hold the writer's connection lock while measuring a run.
        path = self._get_experiment_db_path(experiment_id)
        with contextlib.closing(
            sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)
        ) as db:
            db.execute("BEGIN")
            schema = read_experiment_schema(db)
            self._check_readable(experiment_id, schema)
            if running:
                if schema.has_metric_points:
                    result.last_step = db.execute("""
                        SELECT max((SELECT max(step) FROM metric_points WHERE metric_id=k.id))
                        FROM metric_keys k WHERE key NOT GLOB 'system/*'
                    """).fetchone()[0]
                else:
                    result.last_step = db.execute(
                        "SELECT max(step) FROM dynamic_metrics WHERE typeof(step)='integer' AND key NOT GLOB 'system/*'"
                    ).fetchone()[0]
                if schema.revision >= 5:
                    for kind, table in (
                        ("media", "media_items"),
                        ("distribution", "distribution_points"),
                    ):
                        last = db.execute(
                            f"SELECT max((SELECT max(step) FROM {table} WHERE {kind}_id=k.id)) FROM {kind}_keys k"
                        ).fetchone()[0]
                        if last is not None and (
                            result.last_step is None or last > result.last_step
                        ):
                            result.last_step = last
                if now - int(created.timestamp() * 1000) < 600_000:
                    return result

            # Include committed pages still in the WAL exactly once.
            pages = db.execute("PRAGMA page_count").fetchone()[0]
            database = pages * db.execute("PRAGMA page_size").fetchone()[0]
            if not active:
                if schema.revision >= 5:
                    database += db.execute(
                        """SELECT (SELECT coalesce(sum(size), 0) FROM media_items) +
                                  (SELECT coalesce(sum(size), 0) FROM attachments
                                   WHERE name GLOB '_media/evals/*')"""
                    ).fetchone()[0]
                result.logged_size = _format_size(database)
                return result

            # Pages contain rows of different ages. Estimate only the rows in
            # this window, using payload lengths plus fixed fields and indexes.
            cutoff = now - 600_000
            media = recent = distribution_bytes = 0
            layers: set[str] = set()
            if schema.revision >= 5:
                media, recent = db.execute(
                    """SELECT coalesce(sum(size), 0),
                              coalesce(sum(32 + length(item) + length(file_path)), 0)
                       FROM media_items WHERE logged_ms BETWEEN ? AND ?""",
                    (cutoff, now),
                ).fetchone()
                media += db.execute(
                    """SELECT coalesce(sum(size), 0) FROM attachments
                       WHERE name GLOB '_media/evals/*'
                       AND created_at BETWEEN datetime(?, 'unixepoch') AND datetime(?, 'unixepoch')""",
                    (cutoff / 1000, now / 1000),
                ).fetchone()[0]
            if (database + media) * 144 <= 5_000_000_000:
                return result

            if schema.revision >= 5:
                for key, first, last, count, size, start in db.execute(
                    """
                    SELECT k.key, min(p.step), max(p.step), count(*),
                           sum(60 + length(CAST(p.counts AS BLOB))),
                           (SELECT min(step) FROM distribution_points
                            WHERE distribution_id = k.id)
                    FROM distribution_points p JOIN distribution_keys k ON k.id=p.distribution_id
                    WHERE p.logged_ms BETWEEN ? AND ?
                    GROUP BY p.distribution_id
                    """,
                    (cutoff, now),
                ):
                    recent += size
                    if (
                        count > 1
                        and count == last - first + 1
                        and key.startswith(("weights/", "gradients/"))
                    ):
                        layers.add(key.split("/", 1)[1])
                        # Estimate the total using this layer's mean histogram size.
                        distribution_bytes += size * (last - start + 1) // count

            if schema.has_metric_points:
                recent += db.execute(
                    "SELECT 48 * count(*) FROM metric_points WHERE logged_ms BETWEEN ? AND ?",
                    (cutoff, now),
                ).fetchone()[0]
            sources = [
                (
                    "spans",
                    "created_at",
                    128,
                    "name attributes events links status_message",
                ),
                ("evals", "updated_at", 96, "inputs outputs refs scores metadata"),
                ("attachments", "created_at", 96, "name file_path"),
                (
                    "eval_traces_bridge",
                    "created_at",
                    64,
                    "id eval_dataset_id eval_id trace_id",
                ),
                ("eval_annotations", "created_at", 80, "value rationale"),
                ("span_annotations", "created_at", 80, "value rationale"),
            ]
            if not schema.has_metric_points:
                sources.append(("dynamic_metrics", "logged_at", 48, "key"))
            tables = {
                r[0]
                for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            for table, stamp, fixed, columns in sources:
                if table not in tables:
                    continue
                size_sql = str(fixed) + "".join(
                    f" + coalesce(length(CAST({column} AS BLOB)),0)"
                    for column in columns.split()
                )
                recent += db.execute(
                    f"""SELECT coalesce(sum({size_sql}), 0) FROM {table}
                        WHERE {stamp} BETWEEN datetime(?, 'unixepoch') AND datetime(?, 'unixepoch')""",
                    (cutoff / 1000, now / 1000),
                ).fetchone()[0]

            per_day = (media + min(database, recent)) * 144
            if per_day > 5_000_000_000:
                result.per_day = _format_size(per_day)
                if layers:
                    result.layers = len(layers)
                    result.distribution_size = _format_size(
                        min(database, distribution_bytes)
                    )
            return result

    def get_experiment(self, experiment_id: str) -> Experiment | None:
        """
        Fetches an experiment's details from the database by the given experiment ID.

        This method queries the database to retrieve information about a specific experiment
        based on its unique identifier. If no experiment is found, the method returns None.

        Args:
            experiment_id (str): The unique identifier of the experiment to retrieve.

        Returns:
            Experiment | None: An instance of the `Experiment` class containing the details of
            the experiment if found, or None if no matching record exists.
        """
        with self._get_meta_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT e.id, e.name, e.created_at, e.status, e.tags, e.duration, e.description, "
                "e.group_id, e.static_params, e.dynamic_params, eg.name AS group_name, e.source, "
                "e.metadata, e.upload_status "
                "FROM experiments e "
                "LEFT JOIN experiment_groups eg ON e.group_id = eg.id "
                "WHERE e.id = ?",
                (experiment_id,),
            )
            row = cursor.fetchone()
            if not row:
                return None
            return Experiment(
                id=row[0],
                name=row[1],
                created_at=row[2],
                status=row[3],
                tags=json.loads(row[4]) if row[4] else [],
                duration=row[5],
                description=row[6],
                group_id=row[7],
                static_params=json.loads(row[8]) if row[8] else {},
                dynamic_params=json.loads(row[9]) if row[9] else {},
                group_name=row[10],
                source=row[11],
                metadata=json.loads(row[12]) if row[12] else {},
                upload_status=row[13] or "unknown",
            )

    def delete_experiment(self, experiment_id: str) -> None:
        """
        Deletes a specified experiment from the database and cleans up associated files
        from the filesystem.

        This method performs the following actions:
          1. Marks the experiment as inactive in the connection pool and closes its
             database connection, so the files are not held open during removal.
          2. Deletes all associated files and directories for the experiment if they
             exist on the filesystem.
          3. Deletes the experiment record from the database.

        Args:
            experiment_id (str): The unique identifier of the experiment to delete.
        """
        exp_dir = self._get_experiment_dir(experiment_id)
        db_path = str(exp_dir / "exp.db")
        # Held through the removal, so a first use cannot reopen the files while they
        # are being removed.
        with self._write_buffer.database_lock(db_path):
            self._experiment_db_paths.pop(experiment_id, None)
            self._migrated_experiment_dbs.discard(experiment_id)
            self._writable_experiment_dbs.discard(experiment_id)
            self._metric_writable_experiment_dbs.discard(experiment_id)
            self._legacy_metric_rows.pop(experiment_id, None)
            self._experiment_schemas.pop(experiment_id, None)
            self._write_buffer.discard(db_path)
            self.pool.remove_database(experiment_id, db_path, exp_dir)

        with self._get_meta_connection(write=True) as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM experiments WHERE id = ?", (experiment_id,))
            if cursor.rowcount:
                # Keep only confirmed deletions, in the same transaction. The
                # tracker can move away from the path recorded in a notebook.
                cursor.execute(
                    "CREATE TABLE IF NOT EXISTS deleted_experiments (id TEXT PRIMARY KEY)"
                )
                cursor.execute(
                    "INSERT OR IGNORE INTO deleted_experiments VALUES (?)",
                    (experiment_id,),
                )
            conn.commit()

    def was_experiment_deleted(self, experiment_id: str) -> bool:
        with self._get_meta_connection() as conn:
            if not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name = 'deleted_experiments'"
            ).fetchone():
                return False
            return (
                conn.execute(
                    "SELECT 1 FROM deleted_experiments WHERE id = ?", (experiment_id,)
                ).fetchone()
                is not None
            )

    def update_experiment(
        self,
        experiment_id: str,
        name: str | None = None,
        description: str | None = None,
        tags: list[str] | None = None,
    ) -> Experiment | None:
        """
        Updates an existing experiment record in the database. Fields such as name, description,
        and tags can be updated selectively. If no fields are updated, the function retrieves
        the current experiment details.

        Args:
            experiment_id: Unique identifier of the experiment to update.
            name: Optional new name for the experiment.
            description: Optional new description for the experiment.
            tags: Optional list of new tags associated with the experiment.

        Returns:
            Experiment: Updated experiment object if the update is successful or the record is retrieved.
            None: If the experiment with the given ID does not exist.
        """
        with self._get_meta_connection(write=True) as conn:
            cursor = conn.cursor()

            fields: list[str] = []
            values: list[Any] = []

            if name is not None:
                fields.append("name = ?")
                values.append(name)
            if description is not None:
                fields.append("description = ?")
                values.append(description)
            if tags is not None:
                fields.append("tags = ?")
                values.append(json.dumps(tags))

            if not fields:
                cursor.execute(
                    "SELECT id, name, created_at, status, tags, duration, description, group_id, source, metadata, upload_status "
                    "FROM experiments WHERE id = ?",
                    (experiment_id,),
                )
                row = cursor.fetchone()
                if not row:
                    return None
                return Experiment(
                    id=row[0],
                    name=row[1],
                    created_at=row[2],
                    status=row[3],
                    tags=json.loads(row[4]) if row[4] else [],
                    duration=row[5],
                    description=row[6],
                    group_id=row[7],
                    source=row[8],
                    metadata=json.loads(row[9]) if row[9] else {},
                    upload_status=row[10] or "unknown",
                )

            values.append(experiment_id)
            cursor.execute(
                f"UPDATE experiments SET {', '.join(fields)} WHERE id = ?",  # noqa: S608
                values,
            )
            conn.commit()

            cursor.execute(
                "SELECT id, name, created_at, status, tags, duration, description, group_id, source, metadata, upload_status "
                "FROM experiments WHERE id = ?",
                (experiment_id,),
            )
            row = cursor.fetchone()
            if not row:
                return None
            return Experiment(
                id=row[0],
                name=row[1],
                created_at=row[2],
                status=row[3],
                tags=json.loads(row[4]) if row[4] else [],
                duration=row[5],
                description=row[6],
                group_id=row[7],
                source=row[8],
                metadata=json.loads(row[9]) if row[9] else {},
                upload_status=row[10] or "unknown",
            )

    def get_layout(
        self, scope: Literal["experiment", "group"], scope_id: str
    ) -> dict[str, Any] | None:
        table = "experiments" if scope == "experiment" else "experiment_groups"
        with self._get_meta_connection() as conn:
            row = conn.execute(
                f"SELECT layout FROM {table} WHERE id = ?", (scope_id,)
            ).fetchone()
        if row is None:
            raise ValueError(f"{scope.capitalize()} {scope_id} not found")
        return json.loads(row[0]) if row[0] is not None else None

    def set_layout(
        self,
        scope: Literal["experiment", "group"],
        scope_id: str,
        layout: dict[str, Any] | None,
    ) -> None:
        table = "experiments" if scope == "experiment" else "experiment_groups"
        value = json.dumps(layout, allow_nan=False) if layout is not None else None
        with self._get_meta_connection(write=True) as conn:
            cursor = conn.execute(
                f"UPDATE {table} SET layout = ? WHERE id = ?", (value, scope_id)
            )
            if cursor.rowcount == 0:
                raise ValueError(f"{scope.capitalize()} {scope_id} not found")
            conn.commit()

    def get_experiment_metadata(self, experiment_id: str) -> dict[str, Any]:
        with self._get_meta_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT metadata FROM experiments WHERE id = ?", (experiment_id,)
            )
            row = cursor.fetchone()
            if row is None:
                raise ValueError(f"Experiment {experiment_id} not found")
            return json.loads(row[0]) if row[0] else {}

    def set_experiment_metadata(
        self, experiment_id: str, metadata: dict[str, Any]
    ) -> None:
        with self._get_meta_connection(write=True) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT 1 FROM experiments WHERE id = ?", (experiment_id,))
            if cursor.fetchone() is None:
                raise ValueError(f"Experiment {experiment_id} not found")
            cursor.execute(
                "UPDATE experiments SET metadata = ? WHERE id = ?",
                (json.dumps(metadata) if metadata else None, experiment_id),
            )
            conn.commit()

    def update_experiment_metadata(
        self, experiment_id: str, updates: dict[str, Any]
    ) -> dict[str, Any]:
        """Merge `updates` into the experiment's `metadata` column.

        Keys mapped to `None` are removed. Returns the updated metadata dict.
        """
        with self._get_meta_connection(write=True):
            current = self.get_experiment_metadata(experiment_id)
            for key, value in updates.items():
                if value is None:
                    current.pop(key, None)
                else:
                    current[key] = value
            self.set_experiment_metadata(experiment_id, current)
            return current

    def get_experiment_upload_status(self, experiment_id: str) -> str:
        with self._get_meta_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT upload_status FROM experiments WHERE id = ?", (experiment_id,)
            )
            row = cursor.fetchone()
            if row is None:
                raise ValueError(f"Experiment {experiment_id} not found")
            return row[0] or "unknown"

    def set_experiment_upload_status(self, experiment_id: str, status: str) -> None:
        allowed = {"unknown", "not_uploaded", "uploading", "uploaded", "failed"}
        if status not in allowed:
            raise ValueError(
                f"Invalid upload_status '{status}'. Must be one of {sorted(allowed)}"
            )
        with self._get_meta_connection(write=True) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT 1 FROM experiments WHERE id = ?", (experiment_id,))
            if cursor.fetchone() is None:
                raise ValueError(f"Experiment {experiment_id} not found")
            cursor.execute(
                "UPDATE experiments SET upload_status = ? WHERE id = ?",
                (status, experiment_id),
            )
            conn.commit()

    def set_remote_artifact(
        self, local_type: str, local_id: str, orbit_id: str, artifact_id: str
    ) -> None:
        with self._get_meta_connection(write=True) as conn:
            conn.execute(
                """
                INSERT INTO remote_artifacts (
                    local_type, local_id, orbit_id, artifact_id
                ) VALUES (?, ?, ?, ?)
                ON CONFLICT (local_type, local_id, orbit_id)
                DO UPDATE SET artifact_id = excluded.artifact_id
                """,
                (local_type, local_id, orbit_id, artifact_id),
            )
            conn.commit()

    def get_remote_artifact(
        self, local_type: str, local_id: str, orbit_id: str
    ) -> str | None:
        with self._get_meta_connection() as conn:
            row = conn.execute(
                """
                SELECT artifact_id
                FROM remote_artifacts
                WHERE local_type = ? AND local_id = ? AND orbit_id = ?
                """,
                (local_type, local_id, orbit_id),
            ).fetchone()
            return row[0] if row is not None else None

    def delete_remote_artifact(
        self,
        local_type: str,
        local_id: str,
        orbit_id: str,
        *,
        expected_artifact_id: str | None = None,
    ) -> None:
        query = """
            DELETE FROM remote_artifacts
            WHERE local_type = ? AND local_id = ? AND orbit_id = ?
        """
        params: tuple[str, ...] = (local_type, local_id, orbit_id)
        if expected_artifact_id is not None:
            query += " AND artifact_id = ?"
            params += (expected_artifact_id,)
        with self._get_meta_connection(write=True) as conn:
            conn.execute(query, params)
            conn.commit()

    def create_group(
        self,
        name: str,
        description: str | None = None,
        tags: list[str] | None = None,
    ) -> Group:
        """
        Creates or retrieves an existing experiment group from the database.

        This method checks if a group with the specified name exists. If it exists, it retrieves
        the existing group data and returns it. Otherwise, it creates a new group in the database,
        commits the changes, and returns the newly created group.

        Args:
            name: The name of the experiment group to create or retrieve.
            description: Optional. Additional details about the group. If not provided, defaults to None.
            tags: Optional list of tags for the group.

        Returns:
            Group: An instance of the Group class containing the data for the retrieved or newly created group.
        """
        with self._get_meta_connection(write=True) as conn:
            cursor = conn.cursor()

            cursor.execute(
                "SELECT id, name, description, created_at, tags, last_modified "
                "FROM experiment_groups WHERE name = ?",
                (name,),
            )
            existing = cursor.fetchone()
            if existing:
                return Group(
                    id=existing[0],
                    name=existing[1],
                    description=existing[2],
                    created_at=existing[3],
                    tags=json.loads(existing[4]) if existing[4] else [],
                    last_modified=existing[5],
                )

            group_id = str(uuid.uuid4())
            tags_str = json.dumps(tags) if tags else None
            cursor.execute(
                "INSERT INTO experiment_groups (id, name, description, tags) VALUES (?, ?, ?, ?)",
                (group_id, name, description, tags_str),
            )
            conn.commit()
            return Group(
                id=group_id,
                name=name,
                description=description,
                created_at=datetime.now(UTC),
                tags=tags or [],
                last_modified=datetime.now(UTC),
            )

    def update_group(
        self,
        group_id: str,
        name: str | None = None,
        description: str | None = None,
        tags: list[str] | None = None,
    ) -> Group | None:
        """
        Updates the attributes of an existing group identified by its group ID. If no
        updates are provided, the method retrieves the existing group's details.

        Args:
            group_id: The unique identifier of the group to be updated.
            name: The new name of the group. If None, the name remains unchanged.
            description: The new description of the group. If None, the description
                remains unchanged.
            tags: A list of new tags associated with the group. If None, the tags
                remain unchanged.

        Returns:
            An updated Group object if the update is successful. If there are no
            updates provided, or the group ID doesn't exist, returns None.
        """
        with self._get_meta_connection(write=True) as conn:
            cursor = conn.cursor()

            fields: list[str] = []
            values: list[Any] = []

            if name is not None:
                fields.append("name = ?")
                values.append(name)
            if description is not None:
                fields.append("description = ?")
                values.append(description)
            if tags is not None:
                fields.append("tags = ?")
                values.append(json.dumps(tags))

            if not fields:
                return self.get_group(group_id)

            fields.append("last_modified = CURRENT_TIMESTAMP")
            values.append(group_id)

            cursor.execute(
                f"UPDATE experiment_groups SET {', '.join(fields)} WHERE id = ?",  # noqa: S608
                values,
            )
            conn.commit()

            return self.get_group(group_id)

    def delete_group(self, group_id: str) -> None:
        """
        Deletes a group and all its experiments from the database, including
        their associated files and directories on the filesystem.

        Args:
            group_id (str): The unique identifier of the group to be deleted.

        Returns:
            None
        """
        with self._get_meta_connection(write=True) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id FROM experiments WHERE group_id = ?", (group_id,))
            experiment_ids = [row[0] for row in cursor.fetchall()]

            for experiment_id in experiment_ids:
                self.delete_experiment(experiment_id)

            cursor.execute("DELETE FROM experiment_groups WHERE id = ?", (group_id,))
            conn.commit()

    def list_groups(self) -> list[Group]:  # noqa: ANN401
        """
        Retrieves a list of all experiment groups from the database and returns them as a list
        of `Group` objects. Each group contains metadata including its ID, name, description,
        and creation date.

        Returns:
            list[Group]: A list of `Group` objects representing all experiment groups in the
            database.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.list_groups()
            [
                Group(
                    id="group-123",
                    name="cv_experiments",
                    description="Computer vision experiments",
                    created_at=datetime(2024, 6, 1, 10, 0, 0),
                    tags=["cv", "production"],
                    last_modified=datetime(2024, 6, 5, 15, 30, 0),
                ),
                Group(
                    id="group-456",
                    name="nlp_experiments",
                    description=None,
                    created_at=datetime(2024, 6, 2, 8, 0, 0),
                    tags=[],
                    last_modified=None,
                ),
            ]
        """
        with self._get_meta_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id, name, description, created_at, tags, last_modified FROM experiment_groups"
            )
            groups = []
            for row in cursor.fetchall():
                groups.append(
                    Group(
                        id=row[0],
                        name=row[1],
                        description=row[2],
                        created_at=row[3],
                        tags=json.loads(row[4]) if row[4] else [],
                        last_modified=row[5],
                    )
                )
            return groups

    def log_model(
        self,
        experiment_id: str,
        model_path: str,
        name: str | None = None,
        tags: list[str] | None = None,
        source: str | None = None,
        description: str | None = None,
    ) -> tuple[Model, str]:
        """
        Logs a machine learning model to the specified experiment by storing its metadata and
        copying the model file to the appropriate storage location.

        Args:
            experiment_id (str): The unique identifier of the experiment to which the model
                is logged.
            model_path (str): The file path of the model to be logged.
            name (str | None, optional): The name of the model. If not provided, the stem of
                the model file name is used.
            tags (list[str] | None, optional): A list of tags associated with the model to
                provide metadata for organizational or informational purposes.
            source (str | None, optional): Path of the script or file that logged the model.
            description (str | None, optional): Human-readable description of the model.

        Returns:
            tuple[Model, str]: A tuple containing the `Model` object representing the logged
                model's metadata and the absolute destination path of the copied model file.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> model, dest_path = backend.log_model(
            ...     experiment_id="exp-001",
            ...     model_path="/tmp/resnet50.pt",
            ...     name="resnet50_v1",
            ...     tags=["production", "v1"],
            ... )
            >>> model
            Model(
                id="model-abc",
                name="resnet50_v1",
                created_at=datetime(2024, 6, 1, 12, 0, 0),
                tags=["production", "v1"],
                path="/storage/exp-001/models/model-abc/resnet50.pt",
                experiment_id="exp-001",
            )
            >>> dest_path
            "/storage/exp-001/models/model-abc/resnet50.pt"
        """
        self._ensure_experiment_initialized(experiment_id, write=True)

        import shutil

        model_id = str(uuid.uuid4())
        exp_dir = self._get_experiment_dir(experiment_id)
        models_dir = exp_dir / "models" / model_id
        models_dir.mkdir(parents=True)

        model_src = Path(model_path)
        dest = models_dir / model_src.name
        shutil.copy2(model_src, dest)

        tags_json = json.dumps(tags) if tags else None

        rel_path = str(dest.relative_to(self.base_path))

        with self._get_meta_connection(write=True) as conn:
            cursor = conn.cursor()
            size = dest.stat().st_size

            cursor.execute(
                "INSERT INTO models (id, name, tags, path, size, experiment_id, source, description) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    model_id,
                    name or model_src.stem,
                    tags_json,
                    rel_path,
                    size,
                    experiment_id,
                    source,
                    description,
                ),
            )
            conn.commit()

            now = datetime.now(UTC)
            model = Model(
                id=model_id,
                name=name or model_src.stem,
                created_at=now,
                tags=tags or [],
                path=rel_path,
                size=size,
                experiment_id=experiment_id,
                source=source,
                description=description,
            )
            return model, str(dest)

    def get_models(self, experiment_id: str) -> list[Model]:
        """
        Fetches all models associated with a given experiment ID.

        This method queries the database for all models that are linked to the
        specified experiment ID. Each row fetched from the database is converted
        to a `Model` object and returned as part of a list.

        Args:
            experiment_id (str): The identifier of the experiment whose models
                need to be fetched.

        Returns:
            list[Model]: A list of `Model` objects associated with the given
                experiment ID.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.get_models("exp-001")
            [
                Model(
                    id="model-abc",
                    name="resnet50_v1",
                    created_at=datetime(2024, 6, 1, 12, 0, 0),
                    tags=["production", "v1"],
                    path="/artifacts/resnet50_v1.pt",
                    experiment_id="exp-001",
                ),
                Model(
                    id="model-def",
                    name="resnet50_v2",
                    created_at=datetime(2024, 6, 2, 9, 0, 0),
                    tags=[],
                    path=None,
                    experiment_id="exp-001",
                ),
            ]
        """
        with self._get_meta_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id, name, created_at, tags, path, size, experiment_id, source, description FROM models WHERE experiment_id = ?",
                (experiment_id,),
            )
            return [self._row_to_model(row) for row in cursor.fetchall()]

    def get_model(self, model_id: str) -> Model:
        """
        Retrieves a model instance based on the provided model ID.

        Uses an internal meta connection to locate and fetch the model by the
        given model ID. If the model does not exist, a ValueError is raised.

        Args:
            model_id (str): The unique identifier of the model to retrieve.

        Returns:
            Model: The retrieved model instance.

        Raises:
            ValueError: If the model with the specified ID is not found.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.get_model("model-abc")
            Model(
                id="model-abc",
                name="resnet50_v1",
                created_at=datetime(2024, 6, 1, 12, 0, 0),
                tags=["production", "v1"],
                path="/artifacts/resnet50_v1.pt",
                experiment_id="exp-001",
            )

            >>> backend.get_model("nonexistent-id")
            ValueError: Model nonexistent-id not found
        """
        with self._get_meta_connection() as conn:
            model = self._fetch_model(conn.cursor(), model_id)
            if not model:
                raise ValueError(f"Model {model_id} not found")
            return model

    def get_model_card(self, model_id: str) -> bytes:
        """
        Retrieves the model card zip archive for the given model.

        Opens the model's ``.luml`` tar archive and extracts the
        ``model_card.zip`` file stored under ``meta_artifacts/``.

        Args:
            model_id (str): The unique identifier of the model.

        Returns:
            bytes: Raw bytes of the ``model_card.zip`` archive, which contains
                an ``index.html`` with the rendered model card.

        Raises:
            ValueError: If the model is not found, the ``.luml`` file is
                missing, or no model card is embedded in the archive.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> zip_bytes = backend.get_model_card("model-abc")
            >>> import zipfile, io
            >>> with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            ...     html = zf.read("index.html")
        """
        with self._get_meta_connection() as conn:
            model = self._fetch_model(conn.cursor(), model_id)

            if not model or not model.path:
                raise ValueError(f"Model {model_id} not found")

            luml_path = self.base_path / model.path
            if not luml_path.exists():
                raise ValueError(f"Model file not found: {luml_path}")

            with tarfile.open(luml_path, "r") as tar:
                card_member = next(
                    (m for m in tar.getmembers() if m.name.endswith("/model_card.zip")),
                    None,
                )
                if card_member is None:
                    raise ValueError(f"Model card not found in model {model_id}")
                extracted = tar.extractfile(card_member)
                if extracted is None:
                    raise ValueError(f"Model card not found in model {model_id}")
                return extracted.read()

    def update_model(
        self,
        model_id: str,
        name: str | None = None,
        tags: list[str] | None = None,
        description: str | None = None,
    ) -> Model | None:
        """
        Updates the attributes of a model in the database given its model ID.

        This method allows updating the name and tags of a model. If no fields are
        provided for updating, it fetches and returns the original model. The tags,
        if provided, are stored as a JSON string in the database.

        Args:
            model_id (str): The unique identifier of the model to update.
            name (str | None): The new name for the model. Defaults to None.
            tags (list[str] | None): A list of string tags to associate with the model.
                Defaults to None.

        Returns:
            Model | None: The updated model as a `Model` object if the update is
            successful, or None if the model with the given ID does not exist.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.update_model("model-abc", name="resnet50_v2", tags=["production", "v2"])
            Model(
                id="model-abc",
                name="resnet50_v2",
                created_at=datetime(2024, 6, 1, 12, 0, 0),
                tags=["production", "v2"],
                path="/artifacts/resnet50_v1.pt",
                experiment_id="exp-001",
            )

            >>> backend.update_model("nonexistent-id")
            None
        """
        with self._get_meta_connection(write=True) as conn:
            cursor = conn.cursor()

            fields: list[str] = []
            values: list[Any] = []

            if name is not None:
                fields.append("name = ?")
                values.append(name)
            if tags is not None:
                fields.append("tags = ?")
                values.append(json.dumps(tags))
            if description is not None:
                fields.append("description = ?")
                values.append(description)

            if not fields:
                return self._fetch_model(cursor, model_id)

            values.append(model_id)
            cursor.execute(
                f"UPDATE models SET {', '.join(fields)} WHERE id = ?",  # noqa: S608
                values,
            )
            conn.commit()

            return self._fetch_model(cursor, model_id)

    def delete_model(self, model_id: str) -> None:
        """
        Deletes a model and its files from the database and filesystem.

        The method removes a model entry from the database and, if a file path for the
        model exists, deletes the associated file from the specified directory.

        Args:
            model_id (str): The unique identifier of the model to be deleted.
        """
        with self._get_meta_connection(write=True) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT path FROM models WHERE id = ?", (model_id,))
            row = cursor.fetchone()
            if row and row[0]:
                model_file = self.base_path / row[0]
                if model_file.exists():
                    model_file.unlink()

            cursor.execute("DELETE FROM models WHERE id = ?", (model_id,))
            conn.commit()

    def list_groups_pagination(
        self,
        limit: int = 20,
        cursor_str: str | None = None,
        sort_by: str = "created_at",
        order: str = "desc",
        search: str | None = None,
    ) -> PaginatedResponse[Group]:
        """
        Retrieves a paginated list of experiment groups from the database. Supports optional
        filtering, sorting, and cursor-based pagination mechanisms to improve query efficiency
        and usability.

        Args:
            limit (int): The maximum number of items to include in the response. Defaults to 20.
            cursor_str (str | None): An optional encoded cursor string to specify the starting
                point for the query. Used for cursor-based pagination.
            sort_by (str): The attribute by which to sort the results. Must be one of
                "created_at", "name", or "last_modified". Defaults to "created_at".
            order (str): The sort order for the results. Must be either "asc" or "desc".
                Defaults to "desc".
            search (str | None): An optional search term to filter groups based on name or tags.

        Returns:
            PaginatedResponse[Group]: A paginated response object containing a list of
                Group objects and pagination metadata.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.list_groups_pagination(limit=2, sort_by="created_at", order="desc")
            PaginatedResponse(
                items=[
                    Group(
                        id="group-123",
                        name="cv_experiments",
                        description="Computer vision experiments",
                        created_at=datetime(2024, 6, 2, 10, 0, 0),
                        tags=["cv", "production"],
                        last_modified=datetime(2024, 6, 5, 15, 30, 0),
                    ),
                    Group(
                        id="group-456",
                        name="nlp_experiments",
                        description=None,
                        created_at=datetime(2024, 6, 1, 8, 0, 0),
                        tags=[],
                        last_modified=None,
                    ),
                ],
                cursor="eyJjcmVhdGVkX2F0IjogIjIwMjQtMDYtMDEifQ==",
            )
        """
        sort_by, order = self._sanitize_pagination_params(
            sort_by,
            order,
            {"created_at", "name", "description", "last_modified"},
        )

        use_cursor = Cursor.decode_and_validate(cursor_str, sort_by, order)

        with self._get_meta_connection() as conn:
            columns = [
                "id",
                "name",
                "description",
                "created_at",
                "tags",
                "last_modified",
            ]
            where_conditions = []

            if search:
                where_conditions.append(
                    (
                        "id LIKE ? OR name LIKE ? OR tags LIKE ?",
                        [f"%{search}%"] * 3,
                    )
                )

            rows = self._execute_paginated_query(
                conn=conn,
                table="experiment_groups",
                columns=columns,
                limit=limit,
                sort_by=sort_by,
                order=order,
                cursor_id=use_cursor.id if use_cursor else None,
                cursor_value=use_cursor.value if use_cursor else None,
                where=where_conditions,
                allowed_sort_columns={
                    "created_at",
                    "name",
                    "description",
                    "last_modified",
                },
            )

            items = [
                Group(
                    id=d["id"],
                    name=d["name"],
                    description=d["description"],
                    created_at=d["created_at"],
                    tags=d["tags"] or [],
                    last_modified=d["last_modified"],
                )
                for d in self._items_to_dict(columns, rows)
            ]
            return PaginatedResponse(
                items=items[:limit],
                cursor=Cursor.get_cursor(items, limit, sort_by, order),
            )

    def get_group(self, group_id: str) -> Group | None:  # noqa: ANN401
        """
        Retrieves information about an experiment group by its unique identifier.

        This method queries the database for an experiment group with the provided
        group identifier. If the group exists, it returns a `Group` object populated
        with the group's details. Otherwise, it returns `None`.

        Args:
            group_id (str): A unique identifier for the experiment group.

        Returns:
            Group | None: A `Group` object containing the details of the experiment
            group if found, otherwise `None`.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.get_group("group-123")
            Group(
                id="group-123",
                name="cv_experiments",
                description="Computer vision experiments",
                created_at=datetime(2024, 6, 1, 10, 0, 0),
                tags=["cv", "production"],
                last_modified=datetime(2024, 6, 5, 15, 30, 0),
            )

            >>> backend.get_group("nonexistent-id")
            None
        """
        with self._get_meta_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT id, name, description, created_at, tags, last_modified "
                "FROM experiment_groups WHERE id = ?",
                (group_id,),
            )

            if row := cursor.fetchone():
                return Group(
                    id=row[0],
                    name=row[1],
                    description=row[2],
                    created_at=row[3],
                    tags=json.loads(row[4]) if row[4] else [],
                    last_modified=row[5],
                )
            return None

    def list_batch_experiments_models(
        self, experiment_ids: list[str]
    ) -> dict[str, list[Model]]:
        """
        Retrieves models associated with a list of experiment IDs. Models are organized into a dictionary
        where the key is the experiment ID, and the value is a list of `Model` objects belonging to that
        experiment. If no experiment IDs are provided, an empty dictionary is returned.

        Args:
            experiment_ids (list[str]): A list of experiment IDs for which models need to be fetched.

        Returns:
            dict[str, list[Model]]: A dictionary where keys are experiment IDs and values are lists of
            models associated with those experiment IDs.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.list_batch_experiments_models(["exp-001", "exp-002"])
            {
                "exp-001": [
                    Model(
                        id="model-abc",
                        name="resnet50_v1",
                        created_at=datetime(2024, 6, 1, 12, 0, 0),
                        tags=["production"],
                        path="/artifacts/resnet50_v1.pt",
                        experiment_id="exp-001",
                    ),
                ],
                "exp-002": [
                    Model(
                        id="model-def",
                        name="bert_base",
                        created_at=datetime(2024, 6, 2, 9, 0, 0),
                        tags=[],
                        path=None,
                        experiment_id="exp-002",
                    ),
                ],
            }
        """
        with self._get_meta_connection() as conn:
            cursor = conn.cursor()

            models_by_experiment: dict[str, list[Model]] = {}
            if experiment_ids:
                placeholders = ", ".join("?" for _ in experiment_ids)

                cursor.execute(
                    f"SELECT id, name, created_at, tags, path, size, experiment_id, source, description FROM models WHERE experiment_id IN ({placeholders})",
                    experiment_ids,
                )
                for row in cursor.fetchall():
                    models_by_experiment.setdefault(row[6], []).append(
                        self._row_to_model(row)
                    )

            return models_by_experiment

    def list_experiment_models(self, experiment_id: str) -> list[Model]:
        """
        Fetches a list of models associated with the specified experiment.

        This method queries the database for all models tied to an experiment identified
        by the provided `experiment_id`. Each model is returned as an instance of the
        `Model` class. The models include details such as their IDs, names, creation
        timestamps, tags, associated paths, and experiment IDs.

        Args:
            experiment_id (str): The unique identifier of the experiment whose
                models are to be retrieved.

        Returns:
            list[Model]: A list of `Model` instances representing the models
                associated with the specified experiment.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.list_experiment_models("exp-001")
            [
                Model(
                    id="model-abc",
                    name="resnet50_v1",
                    created_at=datetime(2024, 6, 1, 12, 0, 0),
                    tags=["production", "v1"],
                    path="/artifacts/resnet50_v1.pt",
                    experiment_id="exp-001",
                ),
                Model(
                    id="model-def",
                    name="resnet50_v2",
                    created_at=datetime(2024, 6, 1, 14, 30, 0),
                    tags=[],
                    path=None,
                    experiment_id="exp-001",
                ),
            ]
        """
        with self._get_meta_connection() as conn:
            cursor = conn.cursor()

            cursor.execute(
                "SELECT id, name, created_at, tags, path, size, experiment_id, source, description FROM models WHERE experiment_id = ?",
                (experiment_id,),
            )

            return [self._row_to_model(row) for row in cursor.fetchall()]

    def validate_experiments_search(self, search: str | None = None) -> None:
        return SearchExperimentsUtils.validate_filter_string(search)

    def validate_evals_filter(self, search: str | None = None) -> None:
        return SearchEvalsUtils.validate_filter_string(search)

    def validate_traces_filter(self, search: str | None = None) -> None:
        return SearchTracesUtils.validate_filter_string(search)

    def _build_experiments_page(
        self,
        where_conditions: list[tuple[str, list]],
        limit: int,
        sort_by: str,
        order: str,
        cursor_str: str | None,
        json_sort_column: str | None,
    ) -> PaginatedResponse[Experiment]:
        allowed_json_columns = {"static_params", "dynamic_params"}
        if json_sort_column is not None:
            if json_sort_column not in allowed_json_columns:
                raise ValueError(
                    f"json_sort_column must be one of {allowed_json_columns}"
                )
            order = order.lower()
            if order not in ("asc", "desc"):
                order = "desc"
        else:
            sort_by, order = self._sanitize_pagination_params(
                sort_by, order, self._STANDARD_EXPERIMENT_SORT_COLUMNS
            )

        use_cursor = Cursor.decode_and_validate(cursor_str, sort_by, order)
        with self._get_meta_connection() as conn:
            cursor_value = None
            if use_cursor and use_cursor.value is not None:
                val = use_cursor.value
                if isinstance(val, datetime):
                    cursor_value = val.astimezone(UTC).isoformat()
                else:
                    cursor_value = str(val)

            rows = self._execute_paginated_query(
                conn=conn,
                table="experiments",
                columns=self._EXPERIMENT_COLUMNS,
                limit=limit,
                sort_by=sort_by,
                order=order,
                cursor_id=use_cursor.id if use_cursor else None,
                cursor_value=cursor_value,
                where=where_conditions,
                json_sort_column=json_sort_column,
                allowed_sort_columns=self._STANDARD_EXPERIMENT_SORT_COLUMNS,
            )

            experiments_dicts = self._items_to_dict(self._EXPERIMENT_COLUMNS, rows)
            models_by_experiment = self.list_batch_experiments_models(
                [e["id"] for e in experiments_dicts]
            )

            group_ids = list(
                {e["group_id"] for e in experiments_dicts if e["group_id"]}
            )
            group_names: dict[str, str] = {}
            if group_ids:
                placeholders = ",".join("?" * len(group_ids))
                cursor = conn.cursor()
                cursor.execute(
                    f"SELECT id, name FROM experiment_groups WHERE id IN ({placeholders})",
                    group_ids,
                )
                group_names = {row[0]: row[1] for row in cursor.fetchall()}

            items = [
                Experiment(
                    id=e["id"],
                    group_id=e["group_id"],
                    group_name=group_names.get(e["group_id"]),
                    name=e["name"],
                    created_at=e["created_at"],
                    status=e["status"],
                    tags=e["tags"] if e["tags"] else [],
                    models=models_by_experiment.get(e["id"], []),
                    duration=e["duration"],
                    description=e["description"],
                    static_params=e["static_params"] or {},
                    dynamic_params=e["dynamic_params"] or {},
                    source=e.get("source"),
                    metadata=e.get("metadata") or {},
                    upload_status=e.get("upload_status") or "unknown",
                )
                for e in experiments_dicts
            ]
            return PaginatedResponse(
                items=items[:limit],
                cursor=Cursor.get_cursor(
                    items, limit, sort_by, order, json_sort_column
                ),
            )

    def list_group_experiments_pagination(
        self,
        group_id: str,
        limit: int = 20,
        cursor_str: str | None = None,
        sort_by: str = "created_at",
        order: Literal["asc", "desc"] = "desc",
        search: str | None = None,
        json_sort_column: Literal["static_params", "dynamic_params"] | None = None,
    ) -> PaginatedResponse[Experiment]:
        """
        Fetches a paginated list of experiments within a specified group, supporting various
        sorting, filtering, and cursor-based pagination options.

        This method retrieves experiments associated with a specific group ID, ordering and
        filtering them based on the provided parameters. It supports sorting by both standard
        columns and specific JSON fields, as well as filtering based on search terms and
        integrating with a cursor-based pagination approach.

        Args:
            group_id (str): The unique identifier for the group whose experiments are being
                listed.
            limit (int, optional): The maximum number of records to retrieve per page. Default
                is 20.
            cursor_str (str | None, optional): The encoded cursor string for implementing
                pagination. Default is None.
            sort_by (str, optional): The column name to sort the results by. Default is
                "created_at".
            order (str, optional): The order of sorting, either "asc" (ascending) or "desc"
                (descending). Default is "desc".
            search (str | None, optional): The search string for filtering experiments by name
                or tags. Default is None.
            json_sort_column (str | None, optional): A JSON column (either "static_params" or
                "dynamic_params") to use for sorting. Default is None.

        Returns:
            PaginatedResponse[Experiment]: A paginated response object containing the list of
                Experiment objects and pagination-related metadata.

        Raises:
            ValueError: If the provided `json_sort_column` is not one of the allowed values
                ("static_params", "dynamic_params").

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> response = backend.list_group_experiments_pagination(
            ...     group_id="group-123",
            ...     limit=2,
            ...     sort_by="created_at",
            ...     order="desc",
            ... )
            PaginatedResponse(
                items=[
                    Experiment(
                        id="exp-001",
                        name="baseline_run",
                        status="completed",
                        created_at=datetime(2024, 6, 1, 12, 0, 0),
                        tags=["baseline", "v1"],
                        models=[],
                        duration=42.3,
                        description="Initial baseline experiment",
                        group_id="group-123",
                        static_params={"lr": 0.01, "epochs": 10},
                        dynamic_params={"loss": 0.25, "accuracy": 0.91},
                    )
                ],
                cursor="eyJjcmVhdGVkX2F0IjogIjIwMjQtMDYtMDIifQ=="
            )
        """
        where_conditions: list[tuple[str, list]] = [("group_id = ?", [group_id])]
        if search:
            where_clause, _, search_params = SearchExperimentsUtils.to_sql(search)
            if where_clause:
                where_conditions.append((where_clause, search_params))
        return self._build_experiments_page(
            where_conditions, limit, sort_by, order, cursor_str, json_sort_column
        )

    def list_groups_experiments_pagination(
        self,
        group_ids: list[str],
        limit: int = 20,
        cursor_str: str | None = None,
        sort_by: str = "created_at",
        order: Literal["asc", "desc"] = "desc",
        search: str | None = None,
        json_sort_column: Literal["static_params", "dynamic_params"] | None = None,
    ) -> PaginatedResponse[Experiment]:
        """
        Fetches a paginated list of experiments across multiple groups, supporting various
        sorting, filtering, and cursor-based pagination options.

        This method retrieves experiments associated with the provided group IDs, ordering and
        filtering them based on the given parameters. It supports sorting by both standard
        columns and specific JSON fields, as well as filtering based on search terms and
        cursor-based pagination. Returns an empty response if the group list is empty.

        Args:
            group_ids (list[str]): The list of group identifiers whose experiments are being
                listed.
            limit (int, optional): The maximum number of records to retrieve per page. Default
                is 20.
            cursor_str (str | None, optional): The encoded cursor string for implementing
                pagination. Default is None.
            sort_by (str, optional): The column name to sort the results by. Default is
                "created_at".
            order (str, optional): The order of sorting, either "asc" (ascending) or "desc"
                (descending). Default is "desc".
            search (str | None, optional): The search string for filtering experiments by name
                or tags. Default is None.
            json_sort_column (str | None, optional): A JSON column (either "static_params" or
                "dynamic_params") to use for sorting. Default is None.

        Returns:
            PaginatedResponse[Experiment]: A paginated response object containing the list of
                Experiment objects and pagination-related metadata.

        Raises:
            ValueError: If the provided `json_sort_column` is not one of the allowed values
                ("static_params", "dynamic_params").

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> response = backend.list_groups_experiments_pagination(
            ...     group_ids=["group-123", "group-456"],
            ...     limit=2,
            ...     sort_by="created_at",
            ...     order="desc",
            ... )
            PaginatedResponse(
                items=[
                    Experiment(
                        id="exp-001",
                        name="baseline_run",
                        status="completed",
                        created_at=datetime(2024, 6, 1, 12, 0, 0),
                        tags=["baseline", "v1"],
                        models=[],
                        duration=42.3,
                        description="Initial baseline experiment",
                        group_id="group-123",
                        static_params={"lr": 0.01, "epochs": 10},
                        dynamic_params={"loss": 0.25, "accuracy": 0.91},
                    )
                ],
                cursor="eyJjcmVhdGVkX2F0IjogIjIwMjQtMDYtMDIifQ=="
            )
        """
        if not group_ids:
            return PaginatedResponse(items=[], cursor=None)
        placeholders = ",".join("?" * len(group_ids))
        where_conditions: list[tuple[str, list]] = [
            (f"group_id IN ({placeholders})", list(group_ids))
        ]
        if search:
            where_clause, _, search_params = SearchExperimentsUtils.to_sql(search)
            if where_clause:
                where_conditions.append((where_clause, search_params))
        return self._build_experiments_page(
            where_conditions, limit, sort_by, order, cursor_str, json_sort_column
        )

    def fail_experiment(self, experiment_id: str) -> None:
        self.flush(experiment_id)
        with self._get_meta_connection(write=True) as meta_conn:
            meta_cursor = meta_conn.cursor()
            meta_cursor.execute(
                """
                UPDATE experiments
                SET status = 'error',
                    duration = (julianday('now') - julianday(created_at)) * 86400.0
                WHERE id = ?
                """,
                (experiment_id,),
            )
            meta_conn.commit()
            self.pool.mark_experiment_inactive(experiment_id)

    def end_experiment(self, experiment_id: str) -> None:
        """
        Finalizes the experiment by setting its status to 'completed' and saving its static
        and dynamic parameters.

        This method fetches the relevant parameters for the experiment from the database
        and updates its status and associated values in the metadata store. It ensures
        resource cleanup by marking the experiment as inactive in the connection pool.

        Args:
            experiment_id (str): The unique identifier of the experiment to be finalized.
        """
        with self._open_experiment(experiment_id, write=True) as (exp_conn, schema):
            exp_cursor = exp_conn.cursor()

            exp_cursor.execute("SELECT key, value, value_type FROM static_params")
            static_params = {}
            for key, value, value_type in exp_cursor.fetchall():
                static_params[key] = self._convert_static_param_value(value, value_type)

            exp_cursor.execute(
                f"""
                SELECT k.key, (SELECT p.value FROM metric_points p WHERE p.metric_id = k.id
                               ORDER BY p.step DESC LIMIT 1)
                FROM metric_keys k WHERE {_HAS_POINTS}
                """
                if schema.has_metric_points
                else """
                SELECT key, value FROM dynamic_metrics dm1
                WHERE step = (SELECT MAX(step) FROM dynamic_metrics dm2 WHERE dm2.key = dm1.key)
                """
            )
            dynamic_params = dict(exp_cursor.fetchall())

        with self._get_meta_connection(write=True) as meta_conn:
            meta_cursor = meta_conn.cursor()
            meta_cursor.execute(
                """
                UPDATE experiments
                SET status = 'completed',
                    static_params = ?,
                    dynamic_params = ?,
                    duration = (julianday('now') - julianday(created_at)) * 86400.0
                WHERE id = ?
                """,
                (
                    json.dumps(static_params) if static_params else None,
                    json.dumps(dynamic_params) if dynamic_params else None,
                    experiment_id,
                ),
            )

            meta_cursor.execute(
                """
                UPDATE experiment_groups
                SET last_modified = CURRENT_TIMESTAMP
                WHERE id = (SELECT group_id FROM experiments WHERE id = ?)
                """,
                (experiment_id,),
            )

            meta_conn.commit()

            self.pool.mark_experiment_inactive(experiment_id)

    def export_experiment_db(self, experiment_id: str) -> DiskFile:
        """
        Exports the database file associated with the specified experiment.

        This method retrieves the database file path for the given experiment ID.
        It ensures the database exists and performs a write-ahead log (WAL)
        checkpoint to truncate the log before returning the database file. The
        method raises an error if the specified experiment cannot be found.

        Args:
            experiment_id (str): The unique identifier of the experiment whose
                database file needs to be exported.

        Returns:
            DiskFile: An object representing the exported database file.

        Raises:
            ValueError: If the experiment with the given experiment ID does not
                exist.
        """
        db_path = self._get_experiment_db_path(experiment_id)
        if not db_path.exists():
            raise ValueError(f"Experiment {experiment_id} not found")
        with self._get_experiment_connection(experiment_id, write=True) as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        return DiskFile(db_path)

    def _snapshot_info(self, experiment_id: str) -> dict[str, str]:
        # Resolve both layouts in one read, preserving an explicit empty override.
        with self._get_meta_connection() as conn:
            row = conn.execute(
                """
                SELECT e.layout, g.id, g.name, g.layout, e.created_at, p.name
                FROM experiments e LEFT JOIN experiment_groups g ON e.group_id = g.id
                LEFT JOIN experiments p ON p.id = e.rerun_of
                WHERE e.id = ?
                """,
                (experiment_id,),
            ).fetchone()
        if row is None:
            raise ValueError(f"Experiment {experiment_id} not found")
        own, group_id, group_name, group_layout, created_at, parent_name = row
        info = {"layout": own or group_layout or "{}"}
        if parent_name:
            info["rerun_of_name"] = parent_name
        if created_at is not None:
            info["start_ms"] = str(int(created_at.timestamp() * 1000))
        if group_id is not None:
            info.update(
                group_id=group_id,
                group_name=group_name or "",
                group_layout=group_layout or "{}",
                group_layout_ms=str(time.time_ns() // 1_000_000),
            )
        return info

    @contextlib.contextmanager
    def snapshot_experiment(self, experiment_id: str) -> Generator[ExperimentSnapshot]:
        """
        Yields a compacted, self-contained copy of the experiment database for
        publishing, removed again when the context exits.

        Rows buffered so far are flushed first. The copy is one consistent point in
        time even while other threads or processes write; their writes are not
        blocked. A copy below schema revision 3 is migrated to the newest revision
        this luml-sdk knows, unless its rows
        cannot be stored at revision 3: the snapshot then keeps the source revision
        and says why in `fallback_reason`. The live database is never changed.
        Temporary files go next to the database.

        Args:
            experiment_id (str): The experiment to copy.

        Yields:
            ExperimentSnapshot: The copy, its schema revision and the artifact
                generation it is published as.

        Raises:
            ValueError: If the experiment does not exist.
            ExportSpaceError: If the disk is too full for the temporary files.
        """
        with self._open_experiment(experiment_id):
            pass
        db_path = self._get_experiment_db_path(experiment_id)
        info = self._snapshot_info(experiment_id)
        with snapshot_database(self.pool, experiment_id, db_path, info) as snapshot:
            yield snapshot

    def export_attachments(
        self, experiment_id: str
    ) -> tuple[_BaseFile, _BaseFile] | None:
        """
        Exports attachments associated with a specific experiment.

        This function retrieves, archives, and indexes the attachments of a specified
        experiment by creating a tarball. Depending on the presence of attachments,
        it may return created files or None.

        Args:
            experiment_id (str): The unique identifier of the experiment whose
                attachments need to be exported.

        Returns:
            tuple[_BaseFile, _BaseFile] | None: A tuple containing the created tarball
                and index file if attachments exist, or `None` if no attachments are
                found.
        """
        return create_and_index_tar(self._get_attachments_dir(experiment_id))

    def get_experiment_metric_history(
        self, experiment_id: str, key: str
    ) -> list[dict[str, Any]]:
        """
        Retrieves the historical metrics data for a specific experiment and metric key. The data
        is ordered by the step value in ascending order. Each metric record contains the value,
        step, and timestamp when the metric was logged.

        Args:
            experiment_id: The unique identifier for the experiment whose metric history is
                being retrieved.
            key: The key for the metric whose history is being fetched.

        Returns:
            A list of dictionaries where each dictionary contains the following keys:
                - 'value' (Any): The stored value of the metric.
                - 'step' (int): The step or index associated with the metric value.
                - 'logged_at' (datetime): A timestamp representing when the metric was logged.

        Raises:
            ValueError: If the experiment with the given `experiment_id` does not exist.
        """
        self._ensure_experiment_initialized(experiment_id)

        with self._open_experiment(experiment_id) as (conn, schema):
            if not schema.has_metric_points:
                cursor = conn.execute(
                    "SELECT value, step, logged_at FROM dynamic_metrics WHERE key = ? ORDER BY step",
                    (key,),
                )
                return [
                    {"value": value, "step": step, "logged_at": logged_at}
                    for value, step, logged_at in cursor.fetchall()
                ]
            # The text the dynamic_metrics view shows, parsed as the TIMESTAMP column
            # of earlier revisions is.
            cursor = conn.execute(
                f"SELECT value, step, {_LOGGED_AT_FROM_MS} FROM metric_points "
                "WHERE metric_id = (SELECT id FROM metric_keys WHERE key = ?) ORDER BY step",
                (key,),
            )
            return [
                {
                    "value": value,
                    "step": step,
                    "logged_at": None
                    if logged_at is None
                    else _parse_timestamp(logged_at.encode()),
                }
                for value, step, logged_at in cursor.fetchall()
            ]

    @staticmethod
    def _fetch_bridge_ids(
        conn: sqlite3.Connection,
        key_column: str,
        value_column: str,
        ids: list[str],
    ) -> dict[str, list[str]]:
        if not ids:
            return {}
        result: dict[str, list[str]] = {}
        batch_size = 900
        cur = conn.cursor()
        for i in range(0, len(ids), batch_size):
            batch = ids[i : i + batch_size]
            placeholders = ", ".join("?" for _ in batch)
            # Link order, which revision 3 bridge indexes would otherwise turn
            # into id order.
            cur.execute(
                f"SELECT {key_column}, {value_column} FROM eval_traces_bridge"
                f" WHERE {key_column} IN ({placeholders}) ORDER BY rowid",
                batch,
            )
            for key, value in cur.fetchall():
                result.setdefault(key, []).append(value)
        return result

    def get_experiment_traces(
        self,
        experiment_id: str,
        limit: int = 20,
        cursor_str: str | None = None,
        sort_by: Literal[
            "execution_time", "span_count", "created_at"
        ] = "execution_time",
        order: Literal["asc", "desc"] = "desc",
        search: str | None = None,
        filters: list[str] | None = None,
        states: list[TraceState] | None = None,
    ) -> PaginatedResponse[TraceRecord]:
        """
        Retrieve paginated trace summaries for a given experiment.

        Returns an aggregated summary per trace: trace_id, execution_time
        (MAX(end) - MIN(start) across all spans in nanoseconds), span_count,
        created_at, state, and linked eval IDs. Supports filtering by trace_id
        substring and state, sorting by execution_time, span_count or created_at,
        and cursor-based pagination.

        Args:
            experiment_id: The unique identifier of the experiment.
            limit: Maximum number of summaries to return. Defaults to 20.
            cursor_str: Opaque pagination cursor from a previous response.
            sort_by: Sort field — "execution_time", "span_count", or "created_at".
            order: Sort direction — "asc" or "desc".
            search: Substring to filter trace_id (LIKE %...%).
            states: Filter by one or more TraceState values.

        Returns:
            PaginatedResponse[TraceRecord]

        Raises:
            ValueError: If experiment not found.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.get_experiment_traces(
            >>>    "exp-001", limit=2, sort_by="execution_time", order="desc"
            >>> )
            PaginatedResponse(
                items=[
                    TraceRecord(
                        trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
                        execution_time=15442000000,
                        span_count=6,
                        created_at=datetime(2024, 6, 1, 12, 0, 1),
                        state=TraceState.OK,
                        evals=["eval-001", "eval-002"],
                        annotations=AnnotationSummary(
                            feedback=[
                                FeedbackSummaryItem(
                                    name="correct",
                                    total=3,
                                    counts={"true": 2, "false": 1}
                                )
                            ],
                            expectations=[
                                ExpectationSummaryItem(
                                    name="expected_answer",
                                    total=1
                                )
                            ],
                        ),
                    ),
                ],
                cursor="eyJ0cmFjZV9pZCI6ICJhM2NlOTI5ZC4uLiJ9",
            )
        """
        self._ensure_experiment_initialized(experiment_id)
        with self._get_experiment_connection(experiment_id) as conn:
            subquery = """(
                SELECT
                    trace_id,
                    (MAX(end_time_unix_nano) - MIN(start_time_unix_nano)) AS execution_time,
                    COUNT(*) AS span_count,
                    MIN(created_at) AS created_at,
                    CASE
                        WHEN MAX(CASE WHEN parent_span_id IS NULL THEN status_code END) IS NULL THEN 3
                        WHEN MAX(CASE WHEN parent_span_id IS NULL THEN status_code END) = 2 THEN 2
                        WHEN MAX(CASE WHEN parent_span_id IS NULL THEN status_code END) = 1 THEN 1
                        ELSE 0
                    END AS state
                FROM spans
                GROUP BY trace_id
            )"""

            where_conditions: list[tuple[str, list]] = []

            if search:
                where_conditions.append(
                    (
                        """trace_id IN (
                        SELECT DISTINCT trace_id FROM spans
                        WHERE trace_id LIKE ?
                           OR COALESCE(status_message, '') LIKE ?
                           OR EXISTS (SELECT 1 FROM json_each(COALESCE(attributes, '{}')) WHERE type = 'text' AND value LIKE ?)
                           OR COALESCE(events, '') LIKE ?
                           OR COALESCE(links, '') LIKE ?
                    )""",
                        [f"%{search}%"] * 5,
                    )
                )

            for f in filters or []:
                filter_where, filter_params = SearchTracesUtils.to_sql(f)
                if filter_where:
                    where_conditions.append((filter_where, filter_params))

            if states:
                where_conditions.append(
                    (
                        f"state IN ({', '.join('?' for _ in states)})",
                        [s.value for s in states],
                    )
                )
            use_cursor = Cursor.decode_and_validate(cursor_str, sort_by, order)

            columns = [
                "trace_id",
                "execution_time",
                "span_count",
                "created_at",
                "state",
            ]
            rows = self._execute_paginated_query(
                conn=conn,
                table=subquery,
                columns=columns,
                limit=limit,
                sort_by=sort_by,
                order=order,
                cursor_id=use_cursor.id if use_cursor else None,
                cursor_value=use_cursor.value if use_cursor else None,
                where=where_conditions or None,
                allowed_sort_columns={"execution_time", "span_count", "created_at"},
                id_column="trace_id",
            )

            has_more = len(rows) > limit
            rows = rows[:limit]

            if not rows:
                return PaginatedResponse(items=[], cursor=None)

            items = [
                TraceRecord(
                    trace_id=row[0],
                    execution_time=row[1],
                    span_count=row[2],
                    created_at=row[3],
                    state=TraceState(row[4]),
                )
                for row in rows
            ]

            evals_by_trace = self._fetch_bridge_ids(
                conn, "trace_id", "eval_id", [item.trace_id for item in items]
            )
            for item in items:
                item.evals = evals_by_trace.get(item.trace_id, [])

            cursor: str | None = None
            if has_more:
                cursor = Cursor(
                    id=items[-1].trace_id,
                    value=self._extract_cursor_value(rows[-1], columns, sort_by),
                    sort_by=sort_by,
                    order=order,
                ).encode()

            return PaginatedResponse(items=items, cursor=cursor)

    def get_experiment_traces_all(
        self,
        experiment_id: str,
        sort_by: str = "execution_time",
        order: Literal["asc", "desc"] = "desc",
        search: str | None = None,
        filters: list[str] | None = None,
        states: list[TraceState] | None = None,
    ) -> list[TraceRecord]:
        """
        Retrieve paginated trace summaries for a given experiment.

        Returns an aggregated summary per trace: trace_id, execution_time
        (MAX(end) - MIN(start) across all spans in nanoseconds), span_count,
        created_at, state, and linked eval IDs. Supports filtering by trace_id
        substring and state, sorting by execution_time, span_count or created_at,
        and cursor-based pagination.

        Args:
            experiment_id: The unique identifier of the experiment.
            sort_by: Sort field — "execution_time", "span_count", or "created_at".
            order: Sort direction — "asc" or "desc".
            search: Substring to filter trace_id (LIKE %...%).
            states: Filter by one or more TraceState values.

        Returns:
            PaginatedResponse[TraceRecord]

        Raises:
            ValueError: If experiment not found.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.get_experiment_traces(
            >>>    "exp-001", sort_by="execution_time", order="desc"
            >>> )
            [
                TraceRecord(
                    trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
                    execution_time=15442000000,
                    span_count=6,
                    created_at=datetime(2024, 6, 1, 12, 0, 1),
                    state=TraceState.OK,
                    evals=["eval-001", "eval-002"],
                    annotations=AnnotationSummary(
                        feedback=[
                            FeedbackSummaryItem(
                                name="correct",
                                total=3,
                                counts={"true": 2, "false": 1}
                            )
                        ],
                        expectations=[
                            ExpectationSummaryItem(
                                name="expected_answer",
                                total=1
                            )
                        ],
                    ),
                ),
            ]
        """
        self._ensure_experiment_initialized(experiment_id)
        with self._get_experiment_connection(experiment_id) as conn:
            subquery = """(
                SELECT
                    trace_id,
                    (MAX(end_time_unix_nano) - MIN(start_time_unix_nano)) AS execution_time,
                    COUNT(*) AS span_count,
                    MIN(created_at) AS created_at,
                    CASE
                        WHEN MAX(CASE WHEN parent_span_id IS NULL THEN status_code END) IS NULL THEN 3
                        WHEN MAX(CASE WHEN parent_span_id IS NULL THEN status_code END) = 2 THEN 2
                        WHEN MAX(CASE WHEN parent_span_id IS NULL THEN status_code END) = 1 THEN 1
                        ELSE 0
                    END AS state
                FROM spans
                GROUP BY trace_id
            )"""

            where_clauses: list[str] = []
            params: list[Any] = []
            if search:
                where_clauses.append("""trace_id IN (
                    SELECT DISTINCT trace_id FROM spans
                    WHERE trace_id LIKE ?
                       OR COALESCE(status_message, '') LIKE ?
                       OR EXISTS (SELECT 1 FROM json_each(COALESCE(attributes, '{}')) WHERE type = 'text' AND value LIKE ?)
                       OR COALESCE(events, '') LIKE ?
                       OR COALESCE(links, '') LIKE ?
                )""")
                params.extend([f"%{search}%"] * 5)
            for f in filters or []:
                filter_where, filter_params = SearchTracesUtils.to_sql(f)
                if filter_where:
                    where_clauses.append(filter_where)
                    params.extend(filter_params)
            if states:
                where_clauses.append(f"state IN ({', '.join('?' for _ in states)})")
                params.extend(s.value for s in states)

            where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
            sort_expr = self._build_sort_expr(
                sort_by, None, {"execution_time", "span_count", "created_at"}
            )
            null_order = "LAST" if order == "desc" else "FIRST"

            rows = conn.execute(
                f"""
                SELECT trace_id, execution_time, span_count, created_at, state
                FROM {subquery}
                {where_sql}
                ORDER BY {sort_expr} {order.upper()} NULLS {null_order}, trace_id {order.upper()}
                """,
                params,
            ).fetchall()

            if not rows:
                return []

            items = [
                TraceRecord(
                    trace_id=row[0],
                    execution_time=row[1],
                    span_count=row[2],
                    created_at=row[3],
                    state=TraceState(row[4]),
                )
                for row in rows
            ]

            evals_by_trace = self._fetch_bridge_ids(
                conn, "trace_id", "eval_id", [item.trace_id for item in items]
            )
            for item in items:
                item.evals = evals_by_trace.get(item.trace_id, [])

            trace_ids = [item.trace_id for item in items]
            summaries = self.get_traces_annotation_summaries(experiment_id, trace_ids)
            for item in items:
                item.annotations = summaries.get(item.trace_id)

            return items

    def get_trace(self, experiment_id: str, trace_id: str) -> TraceDetails | None:
        """
        Retrieves trace details for a given trace ID within an experiment.

        This method queries the database associated with the specified experiment ID
        to fetch detailed information about the trace, including span records and
        their associated metadata. If the trace ID does not exist within the database,
        the method returns None. Errors are raised if the experiment's database is not
        found.

        Args:
            experiment_id (str): The unique identifier of the experiment whose trace
                details are being retrieved.
            trace_id (str): The unique identifier of the trace within the experiment.

        Returns:
            TraceDetails | None: A TraceDetails object containing the trace ID and
            its associated spans if the trace is found; otherwise, None.

        Raises:
            ValueError: If the specified experiment ID does not have an associated
            database or the database cannot be found.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.get_trace("exp-001", "4bf92f3577b34da6a3ce929d0e0e4736")
            TraceDetails(
                trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
                spans=[
                    SpanRecord(
                        trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
                        span_id="00f067aa0ba902b7",
                        parent_span_id=None,
                        name="agent.run",
                        kind=1,
                        dfs_span_type=2,
                        start_time_unix_nano=1717200000000000000,
                        end_time_unix_nano=1717200015442000000,
                        status_code=1,
                        status_message=None,
                        attributes={"llm.model": "gpt-4o", "llm.token_count": 512},
                        events=None,
                        links=None,
                        trace_flags=1,
                    )
                ]
            )
        """
        self._ensure_experiment_initialized(experiment_id)
        has_annotations = self._has_annotation_tables(experiment_id)
        with self._get_experiment_connection(experiment_id) as conn:
            cur = conn.cursor()
            if has_annotations:
                cur.execute(
                    """
                    SELECT s.trace_id, s.span_id, s.parent_span_id, s.name, s.kind,
                           s.dfs_span_type, s.start_time_unix_nano, s.end_time_unix_nano,
                           s.status_code, s.status_message, s.attributes, s.events, s.links,
                           s.trace_flags, COUNT(sa.id) AS annotation_count
                    FROM spans s
                    LEFT JOIN span_annotations sa
                        ON s.trace_id = sa.trace_id AND s.span_id = sa.span_id
                    WHERE s.trace_id = ?
                    GROUP BY s.trace_id, s.span_id
                    ORDER BY s.start_time_unix_nano, s.span_id
                    """,
                    (trace_id,),
                )
            else:
                cur.execute(
                    """
                    SELECT trace_id, span_id, parent_span_id, name, kind,
                           dfs_span_type, start_time_unix_nano, end_time_unix_nano,
                           status_code, status_message, attributes, events, links,
                           trace_flags, 0 AS annotation_count
                    FROM spans
                    WHERE trace_id = ?
                    ORDER BY start_time_unix_nano, span_id
                    """,
                    (trace_id,),
                )
            rows = cur.fetchall()
            if not rows:
                return None

            spans = [
                SpanRecord(
                    trace_id=row[0],
                    span_id=row[1],
                    parent_span_id=row[2],
                    name=row[3],
                    kind=row[4],
                    dfs_span_type=row[5],
                    start_time_unix_nano=row[6],
                    end_time_unix_nano=row[7],
                    status_code=row[8],
                    status_message=row[9],
                    attributes=json.loads(row[10]) if row[10] else None,
                    events=json.loads(row[11]) if row[11] else None,
                    links=json.loads(row[12]) if row[12] else None,
                    trace_flags=row[13],
                    annotation_count=row[14],
                )
                for row in rows
            ]
            return TraceDetails(trace_id=trace_id, spans=spans)

    def get_trace_structure(
        self, experiment_id: str, trace_id: str
    ) -> TraceDetails | None:
        """The trace's span tree without span payloads, or None if the trace does not
        exist.

        `attributes`, `events`, `links` and `status_message` are None on every span.
        None here means "not loaded", not "empty": `get_span` loads one span's payload.
        From schema revision 3 large payloads are never read. Spans are ordered by
        start time, then id.
        """
        self._ensure_experiment_initialized(experiment_id)
        has_annotations = self._has_annotation_tables(experiment_id)
        with self._get_experiment_connection(experiment_id) as conn:
            rows = conn.execute(
                """
                SELECT span_id, parent_span_id, name, kind, dfs_span_type,
                       start_time_unix_nano, end_time_unix_nano, status_code,
                       trace_flags
                FROM spans
                WHERE trace_id = ?
                ORDER BY start_time_unix_nano, span_id
                """,
                (trace_id,),
            ).fetchall()
            if not rows:
                return None
            annotation_counts: dict[str, int] = {}
            if has_annotations:
                annotation_counts = dict(
                    conn.execute(
                        "SELECT span_id, COUNT(*) FROM span_annotations "
                        "WHERE trace_id = ? GROUP BY span_id",
                        (trace_id,),
                    ).fetchall()
                )
        return TraceDetails(
            trace_id=trace_id,
            spans=[
                SpanRecord(
                    trace_id=trace_id,
                    span_id=row[0],
                    parent_span_id=row[1],
                    name=row[2],
                    kind=row[3],
                    dfs_span_type=row[4],
                    start_time_unix_nano=row[5],
                    end_time_unix_nano=row[6],
                    status_code=row[7],
                    status_message=None,
                    attributes=None,
                    events=None,
                    links=None,
                    trace_flags=row[8],
                    annotation_count=annotation_counts.get(row[0], 0),
                )
                for row in rows
            ],
        )

    def get_span(
        self, experiment_id: str, trace_id: str, span_id: str
    ) -> SpanRecord | None:
        """One span with its full payload and annotation count, or None if the trace
        has no span with this id."""
        self._ensure_experiment_initialized(experiment_id)
        has_annotations = self._has_annotation_tables(experiment_id)
        with self._get_experiment_connection(experiment_id) as conn:
            row = conn.execute(
                """
                SELECT parent_span_id, name, kind, dfs_span_type,
                       start_time_unix_nano, end_time_unix_nano, status_code,
                       status_message, attributes, events, links, trace_flags
                FROM spans
                WHERE trace_id = ? AND span_id = ?
                """,
                (trace_id, span_id),
            ).fetchone()
            if row is None:
                return None
            annotation_count = 0
            if has_annotations:
                annotation_count = conn.execute(
                    "SELECT COUNT(*) FROM span_annotations "
                    "WHERE trace_id = ? AND span_id = ?",
                    (trace_id, span_id),
                ).fetchone()[0]
        return SpanRecord(
            trace_id=trace_id,
            span_id=span_id,
            parent_span_id=row[0],
            name=row[1],
            kind=row[2],
            dfs_span_type=row[3],
            start_time_unix_nano=row[4],
            end_time_unix_nano=row[5],
            status_code=row[6],
            status_message=row[7],
            attributes=json.loads(row[8]) if row[8] else None,
            events=json.loads(row[9]) if row[9] else None,
            links=json.loads(row[10]) if row[10] else None,
            trace_flags=row[11],
            annotation_count=annotation_count,
        )

    def _build_evals_where_conditions(
        self,
        dataset_id: str | None = None,
        search: str | None = None,
        filters: list[str] | None = None,
    ) -> list[tuple[str, list]]:
        conditions: list[tuple[str, list]] = []
        if dataset_id:
            conditions.append(("dataset_id = ?", [dataset_id]))
        if search:
            conditions.append((self._EVALS_SEARCH_QUERY, [f"%{search}%"] * 6))
        for f in filters or []:
            filter_where, filter_params = SearchEvalsUtils.to_sql(f)
            if filter_where:
                conditions.append((filter_where, filter_params))
        return conditions

    @staticmethod
    def _flatten_where_conditions(
        conditions: list[tuple[str, list]],
        cursor_id: str | None = None,
    ) -> tuple[str, list]:
        if cursor_id:
            conditions = [*conditions, ("id > ?", [cursor_id])]
        if not conditions:
            return "", []
        where_sql = "WHERE " + " AND ".join(c[0] for c in conditions)
        params: list = []
        for _, p in conditions:
            params.extend(p)
        return where_sql, params

    def get_experiment_evals(
        self,
        experiment_id: str,
        limit: int = 20,
        cursor_str: str | None = None,
        sort_by: str = "created_at",
        order: Literal["asc", "desc"] = "desc",
        dataset_id: str | None = None,
        json_sort_column: str | None = None,
        search: str | None = None,
        filters: list[str] | None = None,
    ) -> PaginatedResponse[EvalRecord]:
        """
        Retrieve paginated eval samples for a given experiment.

        Returns eval samples with their inputs, outputs, scores, and linked trace IDs.
        Supports optional filtering by dataset_id, sorting by created_at, updated_at,
        dataset_id, or a JSON column key (via json_sort_column), and cursor-based pagination.

        Args:
            search: string to search by id.
            experiment_id: The unique identifier of the experiment.
            limit: Maximum number of evals to return. Defaults to 20.
            cursor_str: Opaque pagination cursor from a previous response.
            sort_by: Sort field or JSON key name when json_sort_column is set.
            order: Sort direction — "asc" or "desc".
            dataset_id: Filter evals to a specific dataset.
            json_sort_column: When set (e.g. "scores"), sort by json_extract(json_sort_column, '$.{sort_by}').

        Returns:
            PaginatedResponse[EvalRecord]

        Raises:
            ValueError: If experiment not found.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.get_experiment_evals("exp-001", limit=2)
            PaginatedResponse(
                items=[
                    EvalRecord(
                        id="eval-001",
                        dataset_id="ds-abc",
                        inputs={"question": "What is 2+2?"},
                        outputs={"answer": "4"},
                        scores={"accuracy": 1.0},
                        metadata={"source": "test-set"},
                        created_at=datetime(2024, 6, 1, 12, 0, 0),
                        updated_at=datetime(2024, 6, 1, 12, 0, 0),
                        trace_ids=["4bf92f3577b34da6a3ce929d0e0e4736"],
                        annotations=AnnotationSummary(
                            feedback=[
                                FeedbackSummaryItem(
                                    name="correct",
                                    total=3,
                                    counts={"true": 2, "false": 1}
                                )
                            ],
                            expectations=[
                                ExpectationSummaryItem(
                                    name="expected_answer",
                                    total=1
                                )
                            ],
                        ),
                    ),
                ],
                cursor="eyJpZCI6ICJldmFsLTAwMSJ9",
            )
        """
        self._check_exp_exists(experiment_id)

        with self._get_experiment_connection(experiment_id) as conn:
            where_conditions = self._build_evals_where_conditions(
                dataset_id, search, filters
            )
            use_cursor = Cursor.decode_and_validate(cursor_str, sort_by, order)

            rows = self._execute_paginated_query(
                conn=conn,
                table="evals",
                columns=self._EVALS_COLUMNS,
                limit=limit,
                sort_by=sort_by,
                order=order,
                cursor_id=use_cursor.id if use_cursor else None,
                cursor_value=use_cursor.value if use_cursor else None,
                where=where_conditions or None,
                allowed_sort_columns=self._EVALS_STANDARD_SORT_COLUMNS,
                json_sort_column=json_sort_column,
                id_column="id",
            )

            has_more = len(rows) > limit
            rows = rows[:limit]

            if not rows:
                return PaginatedResponse(items=[], cursor=None)

            evals = [
                EvalRecord(
                    id=row[0],
                    dataset_id=row[1],
                    inputs=json.loads(row[2]) if row[2] else {},
                    outputs=json.loads(row[3]) if row[3] else None,
                    refs=json.loads(row[4]) if row[4] else None,
                    scores=json.loads(row[5]) if row[5] else None,
                    metadata=json.loads(row[6]) if row[6] else None,
                    created_at=row[7],
                    updated_at=row[8],
                )
                for row in rows
            ]
            eval_ids = [e.id for e in evals]

            traces_by_eval = self._fetch_bridge_ids(
                conn, "eval_id", "trace_id", [e.id for e in evals]
            )
            for e in evals:
                e.trace_ids = traces_by_eval.get(e.id, [])

            summaries = self.get_evals_annotation_summaries(experiment_id, eval_ids)

            for e in evals:
                e.annotations = summaries.get(e.id)

            cursor: str | None = None
            if has_more:
                last = evals[-1]
                last_sort_val = self._extract_cursor_value(
                    rows[-1], self._EVALS_COLUMNS, sort_by, json_sort_column
                )
                cursor = Cursor(
                    id=last.id,
                    value=last_sort_val,
                    sort_by=sort_by,
                    order=order,
                ).encode()

            return PaginatedResponse(items=evals, cursor=cursor)

    def _get_evals_ids_for_experiments_batch_pagination(
        self,
        experiment_ids: list[str],
        limit: int = 20,
        cursor_str: str | None = None,
        dataset_id: str | None = None,
        search: str | None = None,
        filters: list[str] | None = None,
        score: str | None = None,
        order: Literal["asc", "desc"] = "asc",
    ) -> tuple[bool, list[str]]:
        base_conditions = self._build_evals_where_conditions(
            dataset_id, search, filters
        )

        candidate_ids: set[str] = set()
        where_sql, params = self._flatten_where_conditions(
            base_conditions, cursor_str if score is None else None
        )
        query = f"SELECT id FROM evals {where_sql}"
        if score is None:
            query += " ORDER BY id LIMIT ?"
            params.append(limit + 1)
        for exp_id in experiment_ids:
            self._check_exp_exists(exp_id)

            with self._get_experiment_connection(exp_id) as conn:
                candidate_ids.update(row[0] for row in conn.execute(query, params))

        sorted_ids: list[str] = []
        if score is not None and candidate_ids:
            # A different model may have matched the filter. Rank by the first
            # model's score even when its own row did not match.
            direction = "DESC" if order == "desc" else "ASC"
            dataset_sql = "AND e.dataset_id = ?" if dataset_id else ""
            with self._get_experiment_connection(experiment_ids[0]) as conn:
                rows = conn.execute(
                    f"""SELECT e.id FROM evals e, json_each(e.scores) s
                    WHERE s.key = ? AND s.value IS NOT NULL {dataset_sql}
                    ORDER BY s.value {direction}, e.id""",
                    [score, dataset_id] if dataset_id else [score],
                )
                for (eval_id,) in rows:
                    if eval_id in candidate_ids:
                        sorted_ids.append(eval_id)
                        candidate_ids.remove(eval_id)
        sorted_ids.extend(sorted(candidate_ids))
        if score is not None and cursor_str is not None:
            sorted_ids = sorted_ids[sorted_ids.index(cursor_str) + 1 :]
        return len(sorted_ids) > limit, sorted_ids[:limit]

    def get_batch_experiment_evals(
        self,
        experiment_ids: list[str],
        limit: int = 20,
        cursor_str: str | None = None,
        dataset_id: str | None = None,
        search: str | None = None,
        filters: list[str] | None = None,
        score: str | None = None,
        order: Literal["asc", "desc"] = "asc",
    ) -> PaginatedResponse[BatchEvalRecord]:
        """
        Retrieve paginated eval samples across multiple experiments, grouped by eval ID.

        Returns flat list of BatchEvalRecord where each item carries its experiment_id.
        The cursor is the last eval ID, in ID order or first-experiment score order.
        """
        has_more, page_ids = self._get_evals_ids_for_experiments_batch_pagination(
            experiment_ids, limit, cursor_str, dataset_id, search, filters, score, order
        )

        if not page_ids:
            return PaginatedResponse(items=[], cursor=None)

        placeholders = ", ".join("?" * len(page_ids))
        columns_sql = ", ".join(self._EVALS_COLUMNS)

        items: list[BatchEvalRecord] = []

        for exp_id in experiment_ids:
            self._check_exp_exists(exp_id)
            with self._get_experiment_connection(exp_id) as conn:
                rows = conn.execute(
                    f"SELECT {columns_sql} FROM evals WHERE id IN ({placeholders}) ORDER BY id",
                    page_ids,
                ).fetchall()

                if not rows:
                    continue

                eval_ids_in_exp = [row[0] for row in rows]
                traces_by_eval = self._fetch_bridge_ids(
                    conn, "eval_id", "trace_id", eval_ids_in_exp
                )
                summaries = self.get_evals_annotation_summaries(exp_id, eval_ids_in_exp)

                for row in rows:
                    record = BatchEvalRecord(
                        experiment_id=exp_id,
                        id=row[0],
                        dataset_id=row[1],
                        inputs=json.loads(row[2]) if row[2] else {},
                        outputs=json.loads(row[3]) if row[3] else None,
                        refs=json.loads(row[4]) if row[4] else None,
                        scores=json.loads(row[5]) if row[5] else None,
                        metadata=json.loads(row[6]) if row[6] else None,
                        created_at=row[7],
                        updated_at=row[8],
                    )
                    record.trace_ids = traces_by_eval.get(record.id, [])
                    record.annotations = summaries.get(record.id)
                    items.append(record)

        positions = {key: index for index, key in enumerate(page_ids)}
        items.sort(key=lambda r: (positions[r.id], r.experiment_id))
        next_cursor = page_ids[-1] if has_more else None
        return PaginatedResponse(items=items, cursor=next_cursor)

    def get_experiment_evals_all(
        self,
        experiment_id: str,
        sort_by: str = "created_at",
        order: Literal["asc", "desc"] = "desc",
        dataset_id: str | None = None,
        json_sort_column: str | None = None,
        search: str | None = None,
        filters: list[str] | None = None,
    ) -> list[EvalRecord]:
        """
        Retrieve all eval records for a given experiment.

        Returns evals with their inputs, outputs, scores, and linked trace IDs.
        Supports optional filtering by dataset_id, sorting by created_at, updated_at,
        dataset_id, or a JSON column key (via json_sort_column).

        Args:
            experiment_id: The unique identifier of the experiment.
            sort_by: Sort field or JSON key name when json_sort_column is set.
            order: Sort direction — "asc" or "desc".
            dataset_id: Filter evals to a specific dataset.
            json_sort_column: When set (e.g. "scores"), sort by json_extract(json_sort_column, '$.{sort_by}').
            search: string to search by name or tag.

        Returns:
            list[EvalRecord]

        Raises:
            ValueError: If experiment not found.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.get_experiment_evals_all("exp-001")
            [
                EvalRecord(
                    id="eval-001",
                    dataset_id="ds-abc",
                    inputs={"question": "What is 2+2?"},
                    outputs={"answer": "4"},
                    scores={"accuracy": 1.0},
                    metadata={"source": "test-set"},
                    created_at=datetime(2024, 6, 1, 12, 0, 0),
                    updated_at=datetime(2024, 6, 1, 12, 0, 0),
                    trace_ids=["4bf92f3577b34da6a3ce929d0e0e4736"],
                    annotations=AnnotationSummary(
                        feedback=[
                            FeedbackSummaryItem(
                                name="correct",
                                total=3,
                                counts={"true": 2, "false": 1}
                            )
                        ],
                        expectations=[
                            ExpectationSummaryItem(
                                name="expected_answer",
                                total=1
                            )
                        ],
                    ),
                ),
            ]
        """
        self._check_exp_exists(experiment_id)

        self._ensure_experiment_initialized(experiment_id)
        with self._get_experiment_connection(experiment_id) as conn:
            where_clauses: list[str] = []
            params: list[Any] = []

            if dataset_id:
                where_clauses.append("dataset_id = ?")
                params.append(dataset_id)
            if search:
                where_clauses.append(self._EVALS_SEARCH_QUERY)
                params.extend([f"%{search}%"] * 6)

            for f in filters or []:
                filter_where, filter_params = SearchEvalsUtils.to_sql(f)
                if filter_where:
                    where_clauses.append(filter_where)
                    params.extend(filter_params)

            where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
            sort_expr = self._build_sort_expr(
                sort_by, json_sort_column, self._EVALS_STANDARD_SORT_COLUMNS
            )
            null_order = "LAST" if order == "desc" else "FIRST"

            rows = conn.execute(
                f"""
                SELECT {", ".join(self._EVALS_COLUMNS)}
                FROM evals
                {where_sql}
                ORDER BY {sort_expr} {order.upper()} NULLS {null_order}, id {order.upper()}
                """,
                params,
            ).fetchall()

            if not rows:
                return []

            evals = [
                EvalRecord(
                    id=row[0],
                    dataset_id=row[1],
                    inputs=json.loads(row[2]) if row[2] else {},
                    outputs=json.loads(row[3]) if row[3] else None,
                    refs=json.loads(row[4]) if row[4] else None,
                    scores=json.loads(row[5]) if row[5] else None,
                    metadata=json.loads(row[6]) if row[6] else None,
                    created_at=row[7],
                    updated_at=row[8],
                )
                for row in rows
            ]
            eval_ids = [e.id for e in evals]

            traces_by_eval = self._fetch_bridge_ids(
                conn, "eval_id", "trace_id", eval_ids
            )
            for e in evals:
                e.trace_ids = traces_by_eval.get(e.id, [])

            summaries = self.get_evals_annotation_summaries(experiment_id, eval_ids)
            for e in evals:
                e.annotations = summaries.get(e.id)

            return evals

    def get_eval(self, experiment_id: str, eval_id: str) -> EvalRecord | None:
        """
        Retrieves an evaluation record associated with a given experiment and evaluation ID

        Args:
            experiment_id (str): the experiment id
            eval_id (str): id of the specific evaluation to retrieve

        Returns:
            EvalRecord | None: Returns `None` if no such record exists.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.get_eval("experiment_id", "eval_id")
            EvalRecord(
                id="eval-001",
                dataset_id="ds-abc",
                inputs={"question": "What is 2+2?"},
                outputs={"answer": "4"},
                scores={"accuracy": 1.0},
                metadata={"source": "test-set"},
                created_at=datetime(2024, 6, 1, 12, 0, 0),
                updated_at=datetime(2024, 6, 1, 12, 0, 0),
                trace_ids=["4bf92f3577b34da6a3ce929d0e0e4736"],
                annotations=None
            )
        """
        self._ensure_experiment_initialized(experiment_id)
        with self._get_experiment_connection(experiment_id) as conn:
            row = conn.execute(
                f"""SELECT {", ".join(self._EVALS_COLUMNS)} FROM evals WHERE id = ?""",
                (eval_id,),
            ).fetchone()

            if not row:
                return None

            eval_item = EvalRecord(
                id=row[0],
                dataset_id=row[1],
                inputs=json.loads(row[2]) if row[2] else {},
                outputs=json.loads(row[3]) if row[3] else None,
                refs=json.loads(row[4]) if row[4] else None,
                scores=json.loads(row[5]) if row[5] else None,
                metadata=json.loads(row[6]) if row[6] else None,
                created_at=row[7],
                updated_at=row[8],
            )

            traces_by_eval = self._fetch_bridge_ids(
                conn, "eval_id", "trace_id", [eval_id]
            )
            eval_item.trace_ids = traces_by_eval.get(eval_id, [])

            return eval_item

    def get_experiment_eval_columns(
        self, experiment_id: str, dataset_id: str | None = None
    ) -> EvalColumns:
        """
        Returns all evals for the experiment with their inputs, outputs, refs, and scores.

        Args:
            dataset_id: dataset_id for filtering
            experiment_id: The unique identifier of the experiment.

        Returns:
            list[EvalColumns]: All evals with scoring-relevant fields.

        """
        self._ensure_experiment_initialized(experiment_id)
        with self._get_experiment_connection(experiment_id) as conn:

            def _keys(col: str) -> list[str]:
                cur = conn.cursor()
                if dataset_id is not None:
                    cur.execute(
                        f"""
                        SELECT DISTINCT je.key
                        FROM evals, json_each(evals.{col}) AS je
                        WHERE evals.{col} IS NOT NULL AND evals.dataset_id = ?
                        ORDER BY je.key
                        """,
                        (dataset_id,),
                    )
                else:
                    cur.execute(
                        f"""
                        SELECT DISTINCT je.key
                        FROM evals, json_each(evals.{col}) AS je
                        WHERE evals.{col} IS NOT NULL
                        ORDER BY je.key
                        """
                    )
                return [row[0] for row in cur.fetchall()]

            return EvalColumns(
                inputs=_keys("inputs"),
                outputs=_keys("outputs"),
                refs=_keys("refs"),
                scores=_keys("scores"),
                metadata=_keys("metadata"),
            )

    _ANNOTATION_VALUE_TYPE_MAP: dict[str, ColumnType] = {
        "bool": ColumnType.BOOLEAN,
        "int": ColumnType.NUMBER,
        "string": ColumnType.STRING,
    }

    def get_experiment_eval_typed_columns(
        self, experiment_id: str, dataset_id: str | None = None
    ) -> EvalTypedColumns:
        """Like get_experiment_eval_columns but also returns the SQLite type for each key."""
        self._ensure_experiment_initialized(experiment_id)
        with self._get_experiment_connection(experiment_id) as conn:
            # A key's type is taken from one eval. MIN() picks the eval that revision 2
            # stores read first (lowest id in a dataset, else first written), so the
            # revision 3 indexes do not change the pick.
            def _fields(col: str) -> list[ColumnField]:
                cur = conn.cursor()
                if dataset_id is not None:
                    cur.execute(
                        f"""
                        SELECT je.key, je.type, MIN(evals.id)
                        FROM evals, json_each(evals.{col}) AS je
                        WHERE evals.{col} IS NOT NULL AND evals.dataset_id = ?
                        GROUP BY je.key
                        ORDER BY je.key
                        """,
                        (dataset_id,),
                    )
                else:
                    cur.execute(
                        f"""
                        SELECT je.key, je.type, MIN(evals.rowid)
                        FROM evals, json_each(evals.{col}) AS je
                        WHERE evals.{col} IS NOT NULL
                        GROUP BY je.key
                        ORDER BY je.key
                        """
                    )
                return [
                    ColumnField(
                        name=row[0],
                        type=self._SQLITE_TYPE_MAP.get(row[1], ColumnType.UNKNOWN),
                    )
                    for row in cur.fetchall()
                ]

            def _annotation_fields(kind: str) -> list[ColumnField]:
                if not self._has_annotation_tables(experiment_id):
                    return []
                cur = conn.cursor()
                if dataset_id is not None:
                    # MIN(rowid) keeps the first written annotation's type, as revision
                    # 2 stores give, though revision 3 reads them in eval order.
                    cur.execute(
                        """
                        SELECT name, value_type, MIN(rowid)
                        FROM eval_annotations
                        WHERE annotation_kind = ? AND dataset_id = ?
                        GROUP BY name
                        ORDER BY name
                        """,
                        (kind, dataset_id),
                    )
                else:
                    cur.execute(
                        """
                        SELECT name, value_type
                        FROM eval_annotations
                        WHERE annotation_kind = ?
                        GROUP BY name
                        ORDER BY name
                        """,
                        (kind,),
                    )
                return [
                    ColumnField(
                        name=row[0],
                        type=self._ANNOTATION_VALUE_TYPE_MAP.get(
                            row[1], ColumnType.UNKNOWN
                        ),
                    )
                    for row in cur.fetchall()
                ]

            return EvalTypedColumns(
                inputs=_fields("inputs"),
                outputs=_fields("outputs"),
                refs=_fields("refs"),
                scores=_fields("scores"),
                metadata=_fields("metadata"),
                annotations_feedback=_annotation_fields("feedback"),
                annotations_expectations=_annotation_fields("expectation"),
            )

    def get_experiment_trace_columns(self, experiment_id: str) -> TraceColumns:
        """Return distinct attribute keys from all spans in an experiment."""
        self._ensure_experiment_initialized(experiment_id)
        with self._get_experiment_connection(experiment_id) as conn:
            cur = conn.execute(
                """
                SELECT DISTINCT je.key
                FROM spans, json_each(spans.attributes) AS je
                WHERE spans.attributes IS NOT NULL
                ORDER BY je.key
                """
            )
            return TraceColumns(attributes=[row[0] for row in cur.fetchall()])

    def get_experiment_trace_typed_columns(
        self, experiment_id: str
    ) -> TraceTypedColumns:
        """Like get_experiment_trace_columns but also returns the type for each key."""
        self._ensure_experiment_initialized(experiment_id)
        with self._get_experiment_connection(experiment_id) as conn:
            cur = conn.execute(
                """
                SELECT je.key, je.type
                FROM spans, json_each(spans.attributes) AS je
                WHERE spans.attributes IS NOT NULL
                GROUP BY je.key
                ORDER BY je.key
                """
            )
            attributes = [
                ColumnField(
                    name=row[0],
                    type=self._SQLITE_TYPE_MAP.get(row[1], ColumnType.UNKNOWN),
                )
                for row in cur.fetchall()
            ]

            def _annotation_fields(kind: str) -> list[ColumnField]:
                if not self._has_annotation_tables(experiment_id):
                    return []
                rows = conn.execute(
                    """
                    SELECT name, value_type
                    FROM span_annotations
                    WHERE annotation_kind = ?
                    GROUP BY name
                    ORDER BY name
                    """,
                    (kind,),
                ).fetchall()
                return [
                    ColumnField(
                        name=row[0],
                        type=self._ANNOTATION_VALUE_TYPE_MAP.get(
                            row[1], ColumnType.UNKNOWN
                        ),
                    )
                    for row in rows
                ]

            return TraceTypedColumns(
                attributes=attributes,
                annotations_feedback=_annotation_fields("feedback"),
                annotations_expectations=_annotation_fields("expectation"),
            )

    def get_experiment_eval_dataset_ids(self, experiment_id: str) -> list[str]:
        self._ensure_experiment_initialized(experiment_id)
        with self._get_experiment_connection(experiment_id) as conn:
            cur = conn.cursor()
            cur.execute("SELECT DISTINCT dataset_id FROM evals ORDER BY dataset_id")
            return [row[0] for row in cur.fetchall()]

    def resolve_evals_sort_column(self, experiment_id: str, sort_by: str) -> str | None:
        """
        Resolves the json_sort_column for get_experiment_evals.

        - None        → sort_by is a standard evals column
        - "scores"    → sort_by is a score key
        - "inputs"    → sort_by is a input key
        - "outputs"   → sort_by is a output key
        - "refs"      → sort_by is a ref key
        - raises ValueError → sort_by is unknown
        """
        if sort_by in self._EVALS_STANDARD_SORT_COLUMNS:
            return None

        json_keys = self.get_experiment_eval_columns(experiment_id)

        for column, keys in vars(json_keys).items():
            if sort_by in keys:
                return column

        raise ValueError(
            f"Invalid sort_by '{sort_by}'. Must be one of "
            f"{sorted(self._EVALS_STANDARD_SORT_COLUMNS)} or "
            f"a valid scores / inputs / outputs / refs key."
        )

    def get_evals_average_scores(
        self,
        experiment_id: str,
        dataset_id: str | None = None,
        search: str | None = None,
        filters: list[str] | None = None,
    ) -> dict[str, float]:
        """
        Calculates the average scores for evaluations from a specified experiment and optionally
        filters them by a specific dataset.

        Args:
            experiment_id (str): The unique identifier of the experiment from which to fetch
                evaluation data.
            dataset_id (str | None, optional): The unique identifier of the dataset to filter
                evaluations. If not provided, all datasets within the experiment will be considered.
            search (str | None, optional): Free-text search applied across id, inputs, outputs,
                refs, scores and metadata, matching the behaviour of get_experiment_evals.
            filters (list[str] | None, optional): SQL-like filter expressions parsed by
                SearchEvalsUtils, matching the behaviour of get_experiment_evals.

        Returns:
            dict[str, float]: A dictionary where the keys are evaluation metric names and the values
                are their corresponding average scores.
        """
        self._ensure_experiment_initialized(experiment_id)
        with self._get_experiment_connection(experiment_id) as conn:
            cur = conn.cursor()

            where_conditions: list[tuple[str, list]] = [("scores IS NOT NULL", [])]

            if dataset_id is not None:
                where_conditions.append(("dataset_id = ?", [dataset_id]))

            if search:
                where_conditions.append((self._EVALS_SEARCH_QUERY, [f"%{search}%"] * 6))

            for f in filters or []:
                filter_where, filter_params = SearchEvalsUtils.to_sql(f)
                if filter_where:
                    where_conditions.append((filter_where, filter_params))

            where_sql = " AND ".join(clause for clause, _ in where_conditions)
            params: list = [
                p for _, clause_params in where_conditions for p in clause_params
            ]

            cur.execute(
                f"""
                SELECT je.key, AVG(CAST(je.value AS REAL))
                FROM (SELECT * FROM evals WHERE {where_sql}) AS evals,
                     json_each(evals.scores) AS je
                GROUP BY je.key
                """,
                params,
            )
            return {row[0]: row[1] for row in cur.fetchall()}

    def _has_annotation_tables(self, experiment_id: str) -> bool:
        with self._get_experiment_connection(experiment_id) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            return version >= 1

    def _require_annotation_tables(self, experiment_id: str) -> None:
        if not self._has_annotation_tables(experiment_id):
            raise ValueError(
                f"Experiment '{experiment_id}' uses an older schema that "
                "does not support annotations. Re-create the experiment "
                "to enable annotation support."
            )

    @staticmethod
    def _serialize_annotation_value(value: int | bool | str) -> str:
        if isinstance(value, bool):
            return "true" if value else "false"
        return str(value)

    @staticmethod
    def _deserialize_annotation_value(
        raw: str, value_type: AnnotationValueType
    ) -> int | bool | str:
        if value_type == AnnotationValueType.BOOL:
            return raw.lower() == "true"
        if value_type == AnnotationValueType.INT:
            return int(raw)
        return raw

    @staticmethod
    def _row_to_annotation(row: sqlite3.Row) -> AnnotationRecord:
        vt = AnnotationValueType(row[5])
        return AnnotationRecord(
            id=row[0],
            name=row[1],
            annotation_kind=AnnotationKind(row[2]),
            value_type=vt,
            value=SQLiteBackend._deserialize_annotation_value(row[3], vt),
            user=row[4],
            created_at=row[6],
            rationale=row[7],
        )

    @staticmethod
    def _validate_feedback_value_type(
        annotation_kind: AnnotationKind, value_type: AnnotationValueType
    ) -> None:
        if (
            annotation_kind == AnnotationKind.FEEDBACK
            and value_type != AnnotationValueType.BOOL
        ):
            raise ValueError("Feedback annotations must use value_type='bool'")

    def log_eval_annotation(
        self,
        experiment_id: str,
        dataset_id: str,
        eval_id: str,
        name: str,
        annotation_kind: AnnotationKind,
        value_type: AnnotationValueType,
        value: int | bool | str,
        user: str,
        rationale: str | None = None,
    ) -> AnnotationRecord:
        """
        Logs an annotation for a specific evaluation within an experiment and records it in the database.

        This function stores metadata, rationale, and value of the annotation associated with a specific
        evaluation ID. It ensures the consistency of the annotation's type and validates the necessary
        conditions before committing the record into the database.

        Args:
            experiment_id (str): The id of the experiment.
            dataset_id (str): The id of the dataset within the experiment.
            eval_id (str): The id of the eval within the dataset.
            name (str): The name of the annotation being logged.
            annotation_kind (AnnotationKind): The type of the annotation
            value_type (AnnotationValueType): Defines the expected type of the annotation value.
            value (int | bool | str): The actual value of the annotation.
            user (str): The user who created the annotation.
            rationale (str | None): The rationale or reasoning behind the annotation, if applicable.

        Returns:
            AnnotationRecord: Object containing the logged annotation's details from the database.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> record = backend.log_eval_annotation(
            ...     experiment_id="exp-001",
            ...     dataset_id="dataset-abc",
            ...     eval_id="eval-xyz",
            ...     name="quality",
            ...     annotation_kind=AnnotationKind.FEEDBACK,
            ...     value_type=AnnotationValueType.BOOL,
            ...     value=True,
            ...     user="alice",
            ...     rationale="Looks correct",
            ... )
            AnnotationRecord(
                id="annot-001",
                name="quality",
                annotation_kind=AnnotationKind.FEEDBACK,
                value=True,
                user="alice",
                value_type=AnnotationValueType.BOOL,
                created_at=datetime(2024, 6, 1, 10, 0, 0),
                rationale="Looks correct"
            )
        """
        self._validate_feedback_value_type(annotation_kind, value_type)
        self._require_annotation_tables(experiment_id)
        self._ensure_experiment_initialized(experiment_id, write=True)
        annotation_id = str(uuid.uuid4())
        with self._get_experiment_connection(experiment_id, write=True) as conn:
            conn.execute(
                """INSERT INTO eval_annotations
                   (id, dataset_id, eval_id, name, annotation_kind, value_type, value, user, rationale)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    annotation_id,
                    dataset_id,
                    eval_id,
                    name,
                    annotation_kind.value,
                    value_type.value,
                    self._serialize_annotation_value(value),
                    user,
                    rationale,
                ),
            )
            conn.commit()
            row = conn.execute(
                """SELECT id, name, annotation_kind, value, user, value_type, created_at, rationale
                   FROM eval_annotations WHERE id = ?""",
                (annotation_id,),
            ).fetchone()
            return self._row_to_annotation(row)

    def get_eval_annotations(
        self, experiment_id: str, dataset_id: str, eval_id: str
    ) -> list[AnnotationRecord]:
        """
        Retrieves evaluation annotations associated with a specific experiment, dataset,
        and evaluation identifier. The annotations are fetched from a database table and
        returned as a list of AnnotationRecord objects.

        Args:
            experiment_id: Unique identifier for the experiment.
            dataset_id: Unique identifier for the dataset within the experiment.
            eval_id: Unique identifier for the evaluation phase.

        Returns:
            A list of AnnotationRecord objects representing the annotations retrieved for the
            specified dataset and evaluation phase. Returns an empty list if annotation
            tables are not available for the given experiment.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.get_eval_annotations("exp-001", "dataset-abc", "eval-xyz")
            [
                AnnotationRecord(
                    id="annot-001",
                    name="quality",
                    annotation_kind=AnnotationKind.FEEDBACK,
                    value=True,
                    user="alice",
                    value_type=AnnotationValueType.BOOL,
                    created_at=datetime(2024, 6, 1, 10, 0, 0),
                    rationale="Looks correct"
                )
            ]
        """
        if not self._has_annotation_tables(experiment_id):
            return []
        with self._get_experiment_connection(experiment_id) as conn:
            rows = conn.execute(
                """SELECT id, name, annotation_kind, value, user, value_type, created_at, rationale
                   FROM eval_annotations
                   WHERE dataset_id = ? AND eval_id = ?
                   ORDER BY created_at, rowid""",
                (dataset_id, eval_id),
            ).fetchall()
            return [self._row_to_annotation(r) for r in rows]

    def log_span_annotation(
        self,
        experiment_id: str,
        trace_id: str,
        span_id: str,
        name: str,
        annotation_kind: AnnotationKind,
        value_type: AnnotationValueType,
        value: int | bool | str,
        user: str,
        rationale: str | None = None,
    ) -> AnnotationRecord:
        """
        Logs a span annotation for a specific experiment, enabling traceability and observability within
        the system. This method ensures that the provided annotation is valid, persists the annotation
        data in the experiment database, and retrieves the newly created annotation record.

        Args:
            experiment_id (str): Identifier for the experiment where the annotation will be logged.
            trace_id (str): Identifier for the trace to which the span belongs.
            span_id (str): Identifier for the span to be annotated.
            name (str): Name of the annotation being logged.
            annotation_kind (AnnotationKind): Type or category of the annotation, specifying its role or
                purpose.
            value_type (AnnotationValueType): Data type of the annotation's value, ensuring compatibility
                and validity.
            value (int | bool | str): The actual value associated with the annotation, adhering to the
                specified value type.
            user (str): Identifier of the user or system initiating the creation of the annotation.
            rationale (str | None): Optional explanation or justification for the annotation.

        Returns:
            AnnotationRecord: An object containing the details of the newly created annotation, including
            associated metadata and identifier.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> record = backend.log_span_annotation(
            ...     experiment_id="exp-001",
            ...     trace_id="4bf92f3577b34da6a3ce929d0e0e4736",
            ...     span_id="span-abc",
            ...     name="latency_ok",
            ...     annotation_kind=AnnotationKind.FEEDBACK,
            ...     value_type=AnnotationValueType.BOOL,
            ...     value=True,
            ...     user="alice",
            ... )
            AnnotationRecord(
                id="annot-002",
                name="latency_ok",
                annotation_kind=AnnotationKind.FEEDBACK,
                value=True,
                user="alice",
                value_type=AnnotationValueType.BOOL,
                created_at=datetime(2024, 6, 1, 10, 0, 0),
                rationale=None,
            )
        """
        self._validate_feedback_value_type(annotation_kind, value_type)
        self._require_annotation_tables(experiment_id)
        self._ensure_experiment_initialized(experiment_id, write=True)
        annotation_id = str(uuid.uuid4())
        with self._get_experiment_connection(experiment_id, write=True) as conn:
            conn.execute(
                """INSERT INTO span_annotations
                   (id, trace_id, span_id, name, annotation_kind, value_type, value, user, rationale)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    annotation_id,
                    trace_id,
                    span_id,
                    name,
                    annotation_kind.value,
                    value_type.value,
                    self._serialize_annotation_value(value),
                    user,
                    rationale,
                ),
            )
            conn.commit()
            row = conn.execute(
                """SELECT id, name, annotation_kind, value, user, value_type, created_at, rationale
                   FROM span_annotations WHERE id = ?""",
                (annotation_id,),
            ).fetchone()
            return self._row_to_annotation(row)

    def get_span_annotations(
        self, experiment_id: str, trace_id: str, span_id: str
    ) -> list[AnnotationRecord]:
        """
        Fetches annotations for a specific span in a trace within the context of an experiment.

        This method retrieves all annotations associated with a span, identified by its trace
        and span IDs, within a given experiment. The annotations are returned as a list of
        `AnnotationRecord` objects, sorted by their creation timestamp. If no annotation tables
        exist for the given experiment, an empty list is returned.

        Args:
            experiment_id (str): The unique identifier of the experiment.
            trace_id (str): The unique identifier of the trace.
            span_id (str): The unique identifier of the span whose annotations are to be fetched.

        Returns:
            list[AnnotationRecord]: A list of annotations for the specified span. If no
            annotations are found, the returned list will be empty.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.get_span_annotations(
            ...     "exp-001",
            ...     "4bf92f3577b34da6a3ce929d0e0e4736",
            ...     "span-abc",
            ... )
            [
                AnnotationRecord(
                    id="annot-002",
                    name="latency_ok",
                    annotation_kind=AnnotationKind.FEEDBACK,
                    value=True,
                    user="alice",
                    value_type=AnnotationValueType.BOOL,
                    created_at=datetime(2024, 6, 1, 10, 0, 0),
                    rationale=None
                )
            ]
        """
        if not self._has_annotation_tables(experiment_id):
            return []
        with self._get_experiment_connection(experiment_id) as conn:
            rows = conn.execute(
                """SELECT id, name, annotation_kind, value, user, value_type, created_at, rationale
                   FROM span_annotations
                   WHERE trace_id = ? AND span_id = ?
                   ORDER BY created_at, rowid""",
                (trace_id, span_id),
            ).fetchall()
            return [self._row_to_annotation(r) for r in rows]

    def update_annotation(
        self,
        experiment_id: str,
        annotation_id: str,
        target: Literal["eval", "span"],
        value: int | bool | str | None = None,
        rationale: str | None = None,
    ) -> AnnotationRecord:
        """
        Updates an annotation record in the specified table with the provided fields.

        This method allows modification of an existing annotation record by updating its
        `value` and/or `rationale` fields in the corresponding database table. The table is
        selected based on the target type ("eval" or "span"). If no fields are provided for
        update, an error is raised.

        Args:
            experiment_id (str): The unique identifier for the experiment associated with the
                annotation.
            annotation_id (str): The unique identifier for the annotation to be updated.
            target (Literal["eval", "span"]): Specifies the annotation table to use. "eval"
                refers to evaluation annotations and "span" refers to span annotations.
            value (int | bool | str | None, optional): The new value to set for the annotation.
                If not provided, the value field will not be updated.
            rationale (str | None, optional): The new rationale to set for the annotation. If
                not provided, the rationale field will not be updated.

        Returns:
            AnnotationRecord: An updated annotation record object after the update operation.

        Raises:
            ValueError: If no fields (`value` or `rationale`) are specified for update or if
                the specified annotation does not exist in the database.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.update_annotation(
            ...     experiment_id="exp-001",
            ...     annotation_id="annot-001",
            ...     target="eval",
            ...     value=False,
            ...     rationale="Reconsidered after review",
            ... )
            AnnotationRecord(
                id="annot-001",
                name="quality",
                annotation_kind=AnnotationKind.FEEDBACK,
                value=False,
                user="alice",
                value_type=AnnotationValueType.BOOL,
                created_at=datetime(2024, 6, 1, 10, 0, 0),
                rationale="Reconsidered after review",
            )
        """
        self._require_annotation_tables(experiment_id)
        self._ensure_experiment_initialized(experiment_id, write=True)
        table = "eval_annotations" if target == "eval" else "span_annotations"
        with self._get_experiment_connection(experiment_id, write=True) as conn:
            sets: list[str] = []
            params: list[str] = []
            if value is not None:
                sets.append("value = ?")
                params.append(self._serialize_annotation_value(value))
            if rationale is not None:
                sets.append("rationale = ?")
                params.append(rationale)
            if not sets:
                raise ValueError("No fields to update")

            params.append(annotation_id)
            conn.execute(
                f"UPDATE {table} SET {', '.join(sets)} WHERE id = ?",  # noqa: S608
                params,
            )
            conn.commit()
            row = conn.execute(
                f"SELECT id, name, annotation_kind, value, user, value_type, created_at, rationale FROM {table} WHERE id = ?",  # noqa: S608
                (annotation_id,),
            ).fetchone()
            if row is None:
                raise ValueError(f"Annotation '{annotation_id}' not found")
            return self._row_to_annotation(row)

    def delete_annotation(
        self, experiment_id: str, annotation_id: str, target: Literal["eval", "span"]
    ) -> None:
        """
        Deletes a specific annotation from the database for a given experiment.

        This method removes an annotation identified by its annotation_id from the
        appropriate table associated with the target type (either "eval" or "span")
        within the specified experiment. If the experiment does not have annotation
        tables, the method exits without performing any operation.

        Args:
            experiment_id (str): The unique identifier for the experiment.
            annotation_id (str): The unique identifier for the annotation to be deleted.
            target (Literal["eval", "span"]): Specifies the target table from which the
                annotation should be deleted. Must be either "eval" or "span".

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.delete_annotation("exp-001", "annot-001", target="eval")
        """
        if not self._has_annotation_tables(experiment_id):
            return
        self._ensure_experiment_initialized(experiment_id, write=True)
        table = "eval_annotations" if target == "eval" else "span_annotations"
        with self._get_experiment_connection(experiment_id, write=True) as conn:
            conn.execute(f"DELETE FROM {table} WHERE id = ?", (annotation_id,))  # noqa: S608
            conn.commit()

    @staticmethod
    def _build_annotation_summary(
        feedback_rows: list[sqlite3.Row],
        expectation_rows: list[sqlite3.Row],
    ) -> AnnotationSummary:
        """
        Builds an annotation summary from feedback and expectation data.

        The method processes two sets of rows: feedback data and expectation
        data, aggregating and casting values where appropriate, to create a
        structured summary.

        Args:
            feedback_rows (list[sqlite3.Row]): A list of sqlite3.Row objects representing
                feedback data. Each row should contain name, value, and count.
            expectation_rows (list[sqlite3.Row]): A list of sqlite3.Row objects representing
                expectation data. Each row should contain name, total, positive, negative,
                and raw value information.

        Returns:
            AnnotationSummary: A structured summary of the feedback and expectations,
            including aggregated feedback items and processed expectation details.
        """

        feedback_items: dict[str, FeedbackSummaryItem] = {}
        for row in feedback_rows:
            name, value, count = row[0], row[1], row[2]
            if name not in feedback_items:
                feedback_items[name] = FeedbackSummaryItem(
                    name=name, total=0, counts={}
                )
            item = feedback_items[name]
            item.total += count
            item.counts[value] = count

        def _cast_value(raw: str | None, value_type: str | None) -> int | str | None:
            if raw is None:
                return None
            if value_type == "int":
                return int(raw)
            return raw

        return AnnotationSummary(
            feedback=sorted(feedback_items.values(), key=lambda x: x.name),
            expectations=[
                ExpectationSummaryItem(
                    name=row[0],
                    total=row[1],
                    positive=row[2],
                    negative=row[3],
                    value=_cast_value(row[4], row[5]),
                )
                for row in expectation_rows
            ],
        )

    def get_evals_annotation_summaries(
        self, experiment_id: str, eval_ids: list[str]
    ) -> dict[str, AnnotationSummary]:
        """
        Retrieves annotation summaries for a batch of evaluations within an experiment.

        Args:
            experiment_id (str): The unique identifier of the experiment.
            eval_ids (list[str]): A list of evaluation IDs to retrieve summaries for.

        Returns:
            dict[str, AnnotationSummary]: A dictionary mapping each eval ID to its annotation
            summary. Eval IDs with no annotations are excluded from the result.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.get_evals_annotation_summaries("exp-001", ["eval-xyz", "eval-abc"])
            {
                "eval-xyz": AnnotationSummary(
                    feedback=[FeedbackSummaryItem(name="quality", total=2, counts={"true": 1, "false": 1})],
                    expectations=[],
                ),
            }
        """
        if not self._has_annotation_tables(experiment_id) or not eval_ids:
            return {}
        with self._get_experiment_connection(experiment_id) as conn:
            feedback_by_eval: dict[str, list] = {}
            expectation_by_eval: dict[str, list] = {}
            for i in range(0, len(eval_ids), 900):
                batch = eval_ids[i : i + 900]
                placeholders = ",".join("?" * len(batch))
                for row in conn.execute(
                    f"""SELECT eval_id, name, value, COUNT(*) AS cnt
                       FROM eval_annotations
                       WHERE eval_id IN ({placeholders}) AND annotation_kind = 'feedback'
                       GROUP BY eval_id, name, value
                       ORDER BY name, value""",
                    batch,
                ).fetchall():
                    feedback_by_eval.setdefault(row[0], []).append(row[1:])
                for row in conn.execute(
                    f"""SELECT eval_id, name, COUNT(*) AS total,
                           SUM(CASE WHEN value_type = 'bool' AND value = 'true' THEN 1 ELSE 0 END) AS positive,
                           SUM(CASE WHEN value_type = 'bool' AND value = 'false' THEN 1 ELSE 0 END) AS negative,
                           MAX(CASE WHEN value_type != 'bool' THEN value END) AS sample_value,
                           MAX(CASE WHEN value_type != 'bool' THEN value_type END) AS sample_value_type
                       FROM eval_annotations
                       WHERE eval_id IN ({placeholders}) AND annotation_kind = 'expectation'
                       GROUP BY eval_id, name
                       ORDER BY name""",
                    batch,
                ).fetchall():
                    expectation_by_eval.setdefault(row[0], []).append(row[1:])
            return {
                eval_id: self._build_annotation_summary(
                    feedback_by_eval.get(eval_id, []),
                    expectation_by_eval.get(eval_id, []),
                )
                for eval_id in eval_ids
                if eval_id in feedback_by_eval or eval_id in expectation_by_eval
            }

    def get_eval_annotation_summary(
        self, experiment_id: str, dataset_id: str
    ) -> AnnotationSummary:
        """
        Retrieves a summary of evaluation annotations for a specific experiment and dataset.

        This method queries annotation data associated with the provided experiment
        and dataset identifiers, specifically gathering details about feedback and
        expectation annotations. Feedback annotations provide a count of distinct
        name-value pairs, while expectation annotations summarize details such as
        total occurrences, positive and negative boolean counts, and sample values
        for non-boolean annotations.

        Args:
            experiment_id (str): Unique identifier for the experiment to retrieve
                annotation data from.
            dataset_id (str): Unique identifier for the dataset within the specified
                experiment.

        Returns:
            AnnotationSummary: A summary of feedback and expectations contained in
                the evaluation annotations for the given experiment and dataset.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.get_eval_annotation_summary("exp-001", "dataset-abc")
            AnnotationSummary(
                feedback=[FeedbackSummaryItem(name="quality", total=3, counts={"true": 2, "false": 1})],
                expectations=[],
            )
        """
        if not self._has_annotation_tables(experiment_id):
            return AnnotationSummary(feedback=[], expectations=[])
        with self._get_experiment_connection(experiment_id) as conn:
            feedback_rows = conn.execute(
                """SELECT name, value, COUNT(*) AS cnt
                   FROM eval_annotations
                   WHERE dataset_id = ? AND annotation_kind = 'feedback'
                   GROUP BY name, value
                   ORDER BY name, value""",
                (dataset_id,),
            ).fetchall()
            expectation_rows = conn.execute(
                """SELECT name, COUNT(*) AS total,
                       SUM(CASE WHEN value_type = 'bool' AND value = 'true' THEN 1 ELSE 0 END) AS positive,
                       SUM(CASE WHEN value_type = 'bool' AND value = 'false' THEN 1 ELSE 0 END) AS negative,
                       MAX(CASE WHEN value_type != 'bool' THEN value END) AS sample_value,
                       MAX(CASE WHEN value_type != 'bool' THEN value_type END) AS sample_value_type
                   FROM eval_annotations
                   WHERE dataset_id = ? AND annotation_kind = 'expectation'
                   GROUP BY name
                   ORDER BY name""",
                (dataset_id,),
            ).fetchall()
            return self._build_annotation_summary(feedback_rows, expectation_rows)

    def get_traces_annotation_summaries(
        self, experiment_id: str, trace_ids: list[str]
    ) -> dict[str, AnnotationSummary]:
        """
        Retrieves annotation summaries for specified traces in a given experiment. This method aggregates
        feedback and expectation annotations for each trace, combining them to build summaries of annotations.
        For annotation kinds, 'feedback' aggregates counts of values, while 'expectation' provides both
        aggregate counts and value-specific information.

        Args:
            experiment_id (str): The unique identifier of the experiment.
            trace_ids (list[str]): A list of trace IDs for which annotation summaries are to be retrieved.

        Returns:
            dict[str, AnnotationSummary]: A dictionary mapping each trace ID to its annotation summary.
            If no annotations are present, or the input trace list is empty, an empty dictionary is returned.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.get_traces_annotation_summaries(
            ...     "exp-001",
            ...     ["4bf92f3577b34da6a3ce929d0e0e4736", "5bf92f3577b34da6a3ce929d0e0e4737"],
            ... )
            {
                "4bf92f3577b34da6a3ce929d0e0e4736": AnnotationSummary(
                    feedback=[FeedbackSummaryItem(name="latency_ok", total=1, counts={"true": 1})],
                    expectations=[],
                ),
            }
        """
        if not self._has_annotation_tables(experiment_id) or not trace_ids:
            return {}
        with self._get_experiment_connection(experiment_id) as conn:
            feedback_by_trace: dict[str, list] = {}
            expectation_by_trace: dict[str, list] = {}
            for i in range(0, len(trace_ids), 900):
                batch = trace_ids[i : i + 900]
                placeholders = ",".join("?" * len(batch))
                for row in conn.execute(
                    f"""SELECT trace_id, name, value, COUNT(*) AS cnt
                       FROM span_annotations
                       WHERE trace_id IN ({placeholders}) AND annotation_kind = 'feedback'
                       GROUP BY trace_id, name, value
                       ORDER BY name, value""",
                    batch,
                ).fetchall():
                    feedback_by_trace.setdefault(row[0], []).append(row[1:])
                for row in conn.execute(
                    f"""SELECT trace_id, name, COUNT(*) AS total,
                           SUM(CASE WHEN value_type = 'bool' AND value = 'true' THEN 1 ELSE 0 END) AS positive,
                           SUM(CASE WHEN value_type = 'bool' AND value = 'false' THEN 1 ELSE 0 END) AS negative,
                           MAX(CASE WHEN value_type != 'bool' THEN value END) AS sample_value,
                           MAX(CASE WHEN value_type != 'bool' THEN value_type END) AS sample_value_type
                       FROM span_annotations
                       WHERE trace_id IN ({placeholders}) AND annotation_kind = 'expectation'
                       GROUP BY trace_id, name
                       ORDER BY name""",
                    batch,
                ).fetchall():
                    expectation_by_trace.setdefault(row[0], []).append(row[1:])
            return {
                trace_id: self._build_annotation_summary(
                    feedback_by_trace.get(trace_id, []),
                    expectation_by_trace.get(trace_id, []),
                )
                for trace_id in trace_ids
                if trace_id in feedback_by_trace or trace_id in expectation_by_trace
            }

    def get_trace_annotation_summary(
        self, experiment_id: str, trace_id: str
    ) -> AnnotationSummary:
        """
        Retrieves the annotation summary for a specific trace in a given experiment. The summary includes
        feedback and expectation annotations grouped by name and processed according to their type and values.

        Args:
            experiment_id (str): The unique identifier of the experiment.
            trace_id (str): The unique identifier of the trace.

        Returns:
            AnnotationSummary: An object containing summarized feedback and expectations annotations
            for the specified trace.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.get_trace_annotation_summary("exp-001", "4bf92f3577b34da6a3ce929d0e0e4736")
            AnnotationSummary(
                feedback=[FeedbackSummaryItem(name="latency_ok", total=1, counts={"true": 1})],
                expectations=[],
            )
        """
        if not self._has_annotation_tables(experiment_id):
            return AnnotationSummary(feedback=[], expectations=[])
        with self._get_experiment_connection(experiment_id) as conn:
            feedback_rows = conn.execute(
                """SELECT name, value, COUNT(*) AS cnt
                   FROM span_annotations
                   WHERE trace_id = ? AND annotation_kind = 'feedback'
                   GROUP BY name, value
                   ORDER BY name, value""",
                (trace_id,),
            ).fetchall()
            expectation_rows = conn.execute(
                """SELECT name, COUNT(*) AS total,
                       SUM(CASE WHEN value_type = 'bool' AND value = 'true' THEN 1 ELSE 0 END) AS positive,
                       SUM(CASE WHEN value_type = 'bool' AND value = 'false' THEN 1 ELSE 0 END) AS negative,
                       MAX(CASE WHEN value_type != 'bool' THEN value END) AS sample_value,
                       MAX(CASE WHEN value_type != 'bool' THEN value_type END) AS sample_value_type
                   FROM span_annotations
                   WHERE trace_id = ? AND annotation_kind = 'expectation'
                   GROUP BY name
                   ORDER BY name""",
                (trace_id,),
            ).fetchall()
            return self._build_annotation_summary(feedback_rows, expectation_rows)

    def get_all_traces_annotation_summary(
        self, experiment_id: str
    ) -> AnnotationSummary:
        """
        Retrieves an annotation summary, including detailed feedback and expectation statistics, for a
        specified experiment given its identifier.

        This method extracts and organizes data from the annotation tables of an experiment, if available,
        to generate a summary of the feedback and expectations associated with that experiment. If the
        annotation tables are not present, it will return an empty summary object.

        Args:
            experiment_id (str): The unique identifier of the experiment from which annotation data
                will be retrieved.

        Returns:
            AnnotationSummary: A summary object containing feedback-related statistics and expectation
                values derived from the experiment's annotations.

        Example:
            >>> backend = SQLiteBackend("/backend/path")
            >>> backend.get_all_traces_annotation_summary("exp-001")
            AnnotationSummary(
                feedback=[
                    FeedbackSummaryItem(
                        name="latency_ok",
                        total=5,
                        counts={"true": 4, "false": 1}
                    )
                ],
                expectations=[]
            )
        """
        if not self._has_annotation_tables(experiment_id):
            return AnnotationSummary(feedback=[], expectations=[])
        with self._get_experiment_connection(experiment_id) as conn:
            feedback_rows = conn.execute(
                """SELECT name, value, COUNT(*) AS cnt
                   FROM span_annotations
                   WHERE annotation_kind = 'feedback'
                   GROUP BY name, value
                   ORDER BY name, value""",
            ).fetchall()
            expectation_rows = conn.execute(
                """SELECT name, COUNT(*) AS total,
                       SUM(CASE WHEN value_type = 'bool' AND value = 'true' THEN 1 ELSE 0 END) AS positive,
                       SUM(CASE WHEN value_type = 'bool' AND value = 'false' THEN 1 ELSE 0 END) AS negative,
                       MAX(CASE WHEN value_type != 'bool' THEN value END) AS sample_value,
                       MAX(CASE WHEN value_type != 'bool' THEN value_type END) AS sample_value_type
                   FROM span_annotations
                   WHERE annotation_kind = 'expectation'
                   GROUP BY name
                   ORDER BY name""",
            ).fetchall()
            return self._build_annotation_summary(feedback_rows, expectation_rows)

    def get_experiment_ddl_version(self, experiment_id: str) -> int:
        db_path = self._get_experiment_db_path(experiment_id)
        with self.pool.get_connection(db_path) as conn:
            row = conn.execute("PRAGMA user_version").fetchone()
            return row[0] if row else 0

    def get_metric_panel_keys(self, experiment_id: str) -> list[str]:
        with self._open_experiment(experiment_id) as (conn, schema):
            if schema.has_metric_points:
                rows = conn.execute("SELECT key FROM metric_keys ORDER BY id")
            else:
                rows = conn.execute("""
                    SELECT key FROM dynamic_metrics
                    WHERE typeof(key) = 'text' AND typeof(step) = 'integer'
                    GROUP BY key ORDER BY min(rowid)
                """)
            return [row[0] for row in rows]

    def get_metric_catalog(self, experiment_id: str) -> MetricCatalog:
        """
        Summarises every metric of an experiment without reading its points: first
        and last step, point count, and the smallest and largest numeric value.
        Below revision 3 only the (key, step) index is read, so the count, smallest
        and largest value are None; a file without that index is scanned instead.
        The write marker `writes` is None below revision 4.

        Args:
            experiment_id (str): The experiment to summarise.

        Returns:
            MetricCatalog: The schema revision, the stored bucket levels (None below
                revision 3) and one summary per metric, ordered by key.
        """
        self._ensure_experiment_initialized(experiment_id)
        with self._open_experiment(experiment_id) as (conn, schema):
            return fetch_metric_catalog(conn, schema)

    def get_first_metric_time_ms(self, experiment_id: str) -> int | None:
        with self._open_experiment(experiment_id) as (conn, schema):
            return first_metric_time_ms(conn, schema)

    def get_timed_metric_buckets(
        self,
        experiment_id: str,
        key: str,
        level: int,
        start_step: int | None = None,
        end_step: int | None = None,
    ) -> tuple[MetricBuckets, MetricTimes]:
        logged_ms: MetricTimes = []
        with self._open_experiment(experiment_id) as (conn, schema):
            buckets = fetch_metric_buckets(
                conn, schema, key, level, start_step, end_step, logged_ms=logged_ms
            )
        return buckets, logged_ms

    def get_metric_buckets(
        self,
        experiment_id: str,
        key: str,
        level: int,
        start_step: int | None = None,
        end_step: int | None = None,
    ) -> MetricBuckets:
        """
        Aggregates a metric into buckets of `4 ** level` steps; bucket `b` holds the
        steps whose `step >> (2 * level)` is `b`.

        Every bucket that has points and intersects the inclusive step range is
        returned whole, ordered by bucket index. Results are the same whichever
        schema revision or storage level serves them.

        Args:
            experiment_id (str): The experiment to read.
            key (str): The metric key.
            level (int): The bucket level, 0 for one bucket per point.
            start_step (int | None): First step of the range; the metric's first
                step when None.
            end_step (int | None): Last step of the range; the metric's last step
                when None.

        Returns:
            MetricBuckets: The buckets and the metric's overall step range, which is
                None for an unknown key.

        Raises:
            TooManyBucketsError: If more than 20,000 buckets would be returned.
        """
        self._ensure_experiment_initialized(experiment_id)
        with self._open_experiment(experiment_id) as (conn, schema):
            return fetch_metric_buckets(
                conn, schema, key, level, start_step=start_step, end_step=end_step
            )
