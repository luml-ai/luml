import os
import re
import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from importlib import import_module
from pathlib import Path

from luml.experiments.backends._exceptions import ExperimentReaderTooOldError
from luml.experiments.backends.migration_runner import (
    KNOWN_EXPERIMENT_REVISION,
    ExperimentSchema,
    read_experiment_schema,
)
from luml.inspect._artifacts import Artifact, Source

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


def begin_read(conn: sqlite3.Connection) -> None:
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=ON")
    conn.execute("PRAGMA trusted_schema=OFF")
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.execute("BEGIN")


@contextmanager
def database(
    source: Source, db: str | Path
) -> Generator[tuple[sqlite3.Connection, ExperimentSchema]]:
    directory = experiment_dir(source, db)
    connection = (
        store_connection(directory / "exp.db")
        if directory
        else closing(sqlite3.connect(":memory:"))
    )
    with connection as conn:
        if directory is None:
            artifact = Artifact(source)
            member = artifact.snapshot()
            data = (
                artifact.unzip(member, "exp.db")
                if member.endswith(".zip")
                else artifact.read(member)
            )
            if not data.startswith(b"SQLite format 3\x00"):
                raise ValueError("Invalid experiment database")
            # Early self-contained exports retained the WAL flag. SQLite cannot
            # open a WAL for a deserialized database.
            if data[18:20] == b"\x02\x02":
                data = data[:18] + b"\x01\x01" + data[20:]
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


@contextmanager
def metric_reader(
    conn: sqlite3.Connection, schema: ExperimentSchema, key: str | None = None
) -> Generator[tuple[sqlite3.Connection, ExperimentSchema]]:
    if schema.has_metric_points and schema.bucket_max_level is not None:
        yield conn, schema
        return

    # Apply export's collision rules and bucket rounding to just the readable
    # legacy points. Neither the source nor its schema is ever written to.
    migration = import_module(
        "luml.experiments.backends.exp_migrations.003_metric_points_and_buckets"
    )
    migration._register_step_decoder(conn)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(dynamic_metrics)")}
    timestamp = "logged_at" if "logged_at" in columns else "NULL"
    rows = conn.execute(
        f"SELECT key, value, step, {timestamp} FROM dynamic_metrics "
        f"WHERE NOT ({migration._UNSUPPORTED_ROW})"
        + (" AND key=?" if key is not None else ""),
        (key,) if key is not None else (),
    )
    with closing(sqlite3.connect(":memory:")) as points:
        points.execute("PRAGMA temp_store=MEMORY")
        points.execute("CREATE TABLE dynamic_metrics (key, value, step, logged_at)")
        points.executemany("INSERT INTO dynamic_metrics VALUES (?, ?, ?, ?)", rows)
        migration.up(points)
        points.commit()
        begin_read(points)
        yield points, read_experiment_schema(points)


def has_table(conn: sqlite3.Connection, name: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()
        is not None
    )
