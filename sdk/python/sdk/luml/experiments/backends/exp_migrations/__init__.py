from pathlib import Path

EXP_MIGRATIONS_DIR = Path(__file__).parent

# Also used when adding layout metadata to exported copies of older revisions.
CREATE_EXPERIMENT_INFO = """
    CREATE TABLE IF NOT EXISTS {database}.experiment_info (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    ) WITHOUT ROWID
"""
