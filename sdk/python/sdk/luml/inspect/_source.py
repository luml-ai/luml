import os
import re
import sqlite3
from collections.abc import Generator
from contextlib import ExitStack, closing, contextmanager
from importlib import import_module
from pathlib import Path
from types import ModuleType

from luml.experiments.backends._exceptions import ExperimentReaderTooOldError
from luml.experiments.backends.metric_store import _LEGACY_KEY_STEP_INDEX
from luml.experiments.backends.migration_runner import (
    KNOWN_EXPERIMENT_REVISION,
    ExperimentSchema,
    ReadConnection,
    read_experiment_schema,
)
from luml.inspect._artifacts import Source, open_artifact

DEFAULT_DB = "~/.luml/experiments"


def experiment_dir(source: Source, db: str | Path) -> Path | None:
    if not isinstance(source, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", source):
        return None
    store = Path(db).expanduser().resolve()
    directory = store / source
    if directory.is_symlink():
        raise ValueError("Experiment directory must be inside the store")
    return directory


def _version(path: Path) -> tuple[int, int, int] | None:
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return info.st_ino, info.st_size, info.st_mtime_ns


@contextmanager
def store_connection(path: Path) -> Generator[sqlite3.Connection]:
    if not path.is_file():
        raise FileNotFoundError(f"Experiment database not found: {path}")
    wal = Path(f"{path}-wal")
    if path.is_symlink() or wal.is_symlink():
        raise ValueError(f"Refusing a linked database: {path.name}")

    # A normal mode=ro WAL reader writes its read mark to -shm. Use SQLite's
    # private WAL index without file locks and reject a concurrent change.
    db_version, wal_version = _version(path), _version(wal)
    vfs = "win32-none" if os.name == "nt" else "unix-none"
    option = f"vfs={vfs}" if wal_version else "immutable=1"
    uri = f"{path.absolute().as_uri()}?mode=ro&{option}"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        if wal_version:
            conn.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
            conn.execute("PRAGMA locking_mode=EXCLUSIVE")
        yield conn
    if db_version != _version(path) or wal_version != _version(wal):
        raise sqlite3.OperationalError(
            "Experiment store changed during inspection, retry"
        )


def begin_read(conn: ReadConnection) -> None:
    conn.execute("PRAGMA query_only=ON")
    conn.execute("PRAGMA trusted_schema=OFF")
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.execute("BEGIN")


@contextmanager
def database(
    source: Source, db: str | Path
) -> Generator[tuple[ReadConnection, ExperimentSchema]]:
    directory = experiment_dir(source, db)
    with ExitStack() as stack:
        if directory is not None:
            conn = stack.enter_context(store_connection(directory / "exp.db"))
        else:
            artifact = stack.enter_context(open_artifact(source))
            member = artifact.snapshot()
            if artifact.remote is not None and not member.endswith(".zip"):
                try:
                    from luml.inspect._vfs import remote_connection
                except ImportError:
                    raise ImportError(
                        "Install luml-sdk[inspect] to query remote snapshots"
                    ) from None
                conn = stack.enter_context(remote_connection(artifact.remote, member))
            else:
                data = (
                    artifact.unzip(member, "exp.db")
                    if member.endswith(".zip")
                    else artifact.read(member)
                )
                if not data.startswith(b"SQLite format 3\x00"):
                    raise ValueError("Invalid experiment database")
                # Early exports retained the WAL flag. SQLite cannot open a WAL
                # for a deserialized database.
                if data[18:20] == b"\x02\x02":
                    data = data[:18] + b"\x01\x01" + data[20:]
                conn = stack.enter_context(closing(sqlite3.connect(":memory:")))
                conn.deserialize(data)
                del data
        begin_read(conn)
        schema = read_experiment_schema(conn)
        if schema.min_reader_revision > KNOWN_EXPERIMENT_REVISION:
            raise ExperimentReaderTooOldError(
                str(source), schema.revision, schema.min_reader_revision
            )
        if not has_table(conn, "static_params"):
            raise ValueError("Missing experiment tables in database")
        yield conn, schema


def _legacy_migration(conn: ReadConnection) -> ModuleType:
    migration = import_module(
        "luml.experiments.backends.exp_migrations.003_metric_points_and_buckets"
    )
    if isinstance(conn, sqlite3.Connection):
        migration._register_step_decoder(conn)
    else:
        conn.create_scalar_function(
            migration._DECODE_STEP, migration._decode_numpy_step, 1, deterministic=True
        )
    return migration


def _legacy_keys_query(conn: ReadConnection) -> str:
    readable = f"NOT ({_legacy_migration(conn)._UNSUPPORTED_ROW})"
    index = conn.execute(_LEGACY_KEY_STEP_INDEX).fetchone()
    if index is None:
        return f"SELECT DISTINCT key FROM dynamic_metrics WHERE {readable}"

    # Seek past each series in the covering (key, step) index. A key with
    # only decodable binary steps is also readable by the export.
    quoted = index[0].replace('"', '""')
    table = f'dynamic_metrics INDEXED BY "{quoted}"'
    return f"""
        WITH RECURSIVE keys(name) AS (
            SELECT min(key) FROM {table} WHERE key >= '' AND {readable}
            UNION ALL
            SELECT (SELECT min(key) FROM {table}
                    WHERE key > keys.name AND {readable})
            FROM keys WHERE name IS NOT NULL
        )
        SELECT name AS key FROM keys WHERE name IS NOT NULL
    """


def metric_keys(
    conn: ReadConnection, schema: ExperimentSchema, limit: int = -1
) -> tuple[list[str], int]:
    if schema.has_metric_points and schema.bucket_max_level is not None:
        query = """
            SELECT k.key FROM metric_buckets b JOIN metric_keys k ON k.id=b.metric_id
            WHERE b.level=? GROUP BY b.metric_id
        """
        args = (schema.bucket_max_level,)
    else:
        query = _legacy_keys_query(conn)
        args = ()
    rows = conn.execute(
        f"SELECT key, count(*) OVER () FROM ({query}) ORDER BY key LIMIT ?",
        (*args, limit),
    )
    keys: list[str] = []
    total = 0
    for key, count in rows:
        keys.append(key)
        total = count
    return keys, total


@contextmanager
def metric_reader(
    conn: ReadConnection, schema: ExperimentSchema, first_key: str, last_key: str
) -> Generator[tuple[ReadConnection, ExperimentSchema]]:
    if schema.has_metric_points and schema.bucket_max_level is not None:
        yield conn, schema
        return

    # Apply export's collision rules and bucket rounding to just the readable
    # legacy points. Neither the source nor its schema is ever written to.
    migration = _legacy_migration(conn)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(dynamic_metrics)")}
    timestamp = "logged_at" if "logged_at" in columns else "NULL"
    rows = conn.execute(
        f"SELECT key, value, step, {timestamp} FROM dynamic_metrics "
        f"WHERE key BETWEEN ? AND ? AND NOT ({migration._UNSUPPORTED_ROW})",
        (first_key, last_key),
    )
    with closing(sqlite3.connect(":memory:")) as points:
        points.execute("PRAGMA temp_store=MEMORY")
        points.execute("CREATE TABLE dynamic_metrics (key, value, step, logged_at)")
        points.executemany("INSERT INTO dynamic_metrics VALUES (?, ?, ?, ?)", rows)
        migration.up(points)
        points.commit()
        begin_read(points)
        yield points, read_experiment_schema(points)


def has_table(conn: ReadConnection, name: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()
        is not None
    )
