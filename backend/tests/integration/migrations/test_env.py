import configparser
import os
import subprocess
import sys
from pathlib import Path

from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from utils.db import cfg as alembic_cfg

BACKEND_DIR = Path(__file__).resolve().parents[3]


def _alembic(
    dsn: str, *arguments: str, **environment: str
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "alembic", *arguments],
        cwd=BACKEND_DIR,
        env={**os.environ, "POSTGRESQL_DSN": dsn, **environment},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


class TestMigrationsEnv:
    slow_migration = """from alembic import op

revision = "slow_statement"
down_revision = {head!r}
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SELECT pg_sleep(0.5)")


def downgrade() -> None:
    pass
"""

    async def test_alembic_current_reports_head_when_dsn_exported(
        self, database_dsn: str
    ) -> None:
        result = _alembic(database_dsn, "current")

        assert result.returncode == 0, result.stderr
        assert "(head)" in result.stdout

    def test_alembic_current_fails_when_exported_dsn_unparseable(self) -> None:
        result = _alembic("not-a-dsn", "current")

        assert result.returncode != 0
        assert "Could not parse SQLAlchemy URL" in result.stderr

    async def test_a_statement_longer_than_the_statement_timeout_completes(
        self, engine: AsyncEngine, database_dsn: str, tmp_path: Path
    ) -> None:
        head = ScriptDirectory.from_config(alembic_cfg).get_current_head()
        migration = self.slow_migration.format(head=head)
        (tmp_path / "slow_statement.py").write_text(migration)
        ini = configparser.ConfigParser(interpolation=None)
        ini.read(BACKEND_DIR / "alembic.ini")
        ini["alembic"]["path_separator"] = "os"
        ini["alembic"]["version_locations"] = os.pathsep.join(
            [str(BACKEND_DIR / "migrations" / "versions"), str(tmp_path)]
        )
        with (tmp_path / "alembic.ini").open("w") as file:
            ini.write(file)

        result = _alembic(
            database_dsn,
            "-c",
            str(tmp_path / "alembic.ini"),
            "upgrade",
            "head",
            POSTGRESQL_STATEMENT_TIMEOUT_SECONDS="0.1",
        )
        async with engine.connect() as connection:
            version = await connection.scalar(
                text("SELECT version_num FROM alembic_version")
            )

        assert result.returncode == 0, result.stderr
        assert version == "slow_statement"
