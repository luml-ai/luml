import sqlite3

VERSION = 7
DESCRIPTION = "Group and experiment layouts, liveness and re-run references"


def up(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE experiment_groups ADD COLUMN layout TEXT")
    conn.execute("ALTER TABLE experiments ADD COLUMN layout TEXT")
    conn.execute("ALTER TABLE experiments ADD COLUMN alive_ms INTEGER")
    conn.execute("ALTER TABLE experiments ADD COLUMN rerun_of TEXT")
    conn.execute("ALTER TABLE experiments ADD COLUMN rerun_step INTEGER")


def down(conn: sqlite3.Connection) -> None:
    conn.execute("ALTER TABLE experiments DROP COLUMN rerun_step")
    conn.execute("ALTER TABLE experiments DROP COLUMN rerun_of")
    conn.execute("ALTER TABLE experiments DROP COLUMN alive_ms")
    conn.execute("ALTER TABLE experiments DROP COLUMN layout")
    conn.execute("ALTER TABLE experiment_groups DROP COLUMN layout")
