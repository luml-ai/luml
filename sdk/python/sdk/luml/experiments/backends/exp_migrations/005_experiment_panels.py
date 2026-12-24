import sqlite3

from luml.experiments.backends.exp_migrations import CREATE_EXPERIMENT_INFO

VERSION = 5
DESCRIPTION = "Experiment info, panel data, checkpoints and bucket times"


def up(conn: sqlite3.Connection) -> None:
    conn.execute(CREATE_EXPERIMENT_INFO.format(database="main"))
    conn.execute("""
        CREATE TABLE media_keys (
            id INTEGER PRIMARY KEY,
            key TEXT NOT NULL UNIQUE,
            kind TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE media_items (
            media_id INTEGER NOT NULL,
            step INTEGER NOT NULL,
            item TEXT NOT NULL,
            file_path TEXT NOT NULL,
            size INTEGER,
            logged_ms INTEGER,
            PRIMARY KEY (media_id, step, item)
        ) WITHOUT ROWID
    """)
    conn.execute("""
        CREATE TABLE distribution_keys (
            id INTEGER PRIMARY KEY,
            key TEXT NOT NULL UNIQUE
        )
    """)
    conn.execute("""
        CREATE TABLE distribution_points (
            distribution_id INTEGER NOT NULL,
            step INTEGER NOT NULL,
            min REAL,
            max REAL,
            counts TEXT NOT NULL,
            nan_count INTEGER NOT NULL,
            inf_count INTEGER NOT NULL,
            logged_ms INTEGER,
            PRIMARY KEY (distribution_id, step)
        ) WITHOUT ROWID
    """)
    conn.execute("""
        CREATE TABLE checkpoints (
            step INTEGER PRIMARY KEY,
            path TEXT NOT NULL,
            size INTEGER,
            format TEXT,
            logged_ms INTEGER
        )
    """)
    # Bound rolling growth reads to the most recent ten minutes of panel data.
    for table in ("metric_points", "distribution_points", "media_items"):
        conn.execute(f"CREATE INDEX {table}_logged ON {table}(logged_ms)")
    conn.execute("ALTER TABLE metric_buckets ADD COLUMN first_logged_ms INTEGER")
    conn.execute("ALTER TABLE metric_buckets ADD COLUMN last_logged_ms INTEGER")
    conn.execute("DROP TRIGGER dynamic_metrics_no_legacy_insert")
    conn.execute("""
        CREATE TRIGGER dynamic_metrics_no_legacy_insert
        INSTEAD OF INSERT ON dynamic_metrics
        BEGIN
            SELECT RAISE(ABORT, 'this experiment uses schema revision 5; upgrade luml-sdk to write to it');
        END
    """)  # noqa: E501
    conn.execute(
        "UPDATE exp_schema_info SET value = '5' WHERE key = 'min_writer_revision'"
    )
    conn.execute("PRAGMA user_version = 5")
