import sqlite3
from pathlib import Path

import pytest

from luml.experiments.backends.migration_runner import MetaDBMigrationRunner
from luml.experiments.tracker import ExperimentTracker


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone()
    return row is not None


class TestRemoteArtifacts:
    def test_mapping_is_upserted_and_scoped_to_orbit(
        self, tracker: ExperimentTracker
    ) -> None:
        tracker.set_remote_artifact("experiment", "L", "orbit-1", "a1")
        tracker.set_remote_artifact("experiment", "L", "orbit-1", "a2")

        assert tracker.get_remote_artifact("experiment", "L", "orbit-1") == "a2"
        assert tracker.get_remote_artifact("experiment", "L", "orbit-2") is None

    def test_mapping_is_scoped_to_local_type(self, tracker: ExperimentTracker) -> None:
        tracker.set_remote_artifact("experiment", "L", "orbit-1", "experiment-a")
        tracker.set_remote_artifact("model", "L", "orbit-1", "model-a")

        assert (
            tracker.get_remote_artifact("experiment", "L", "orbit-1") == "experiment-a"
        )
        assert tracker.get_remote_artifact("model", "L", "orbit-1") == "model-a"

    def test_delete_is_idempotent(self, tracker: ExperimentTracker) -> None:
        tracker.set_remote_artifact("experiment", "L", "orbit-1", "a1")

        tracker.delete_remote_artifact("experiment", "L", "orbit-1")
        tracker.delete_remote_artifact("experiment", "L", "orbit-1")

        assert tracker.get_remote_artifact("experiment", "L", "orbit-1") is None

    @pytest.mark.parametrize(
        ("current_id", "expected_id", "remaining_id"),
        [
            ("a1", "a1", None),
            ("a2", "a1", "a2"),
            (None, "a1", None),
            ("", "", None),
            ("a2", "", "a2"),
        ],
    )
    def test_conditional_delete_only_removes_expected_artifact(
        self,
        tracker: ExperimentTracker,
        current_id: str | None,
        expected_id: str,
        remaining_id: str | None,
    ) -> None:
        if current_id is not None:
            tracker.set_remote_artifact("experiment", "L", "orbit-1", current_id)
        tracker.set_remote_artifact("experiment", "L", "orbit-2", expected_id)
        tracker.set_remote_artifact("model", "L", "orbit-1", expected_id)
        tracker.set_remote_artifact("experiment", "other", "orbit-1", expected_id)

        tracker.delete_remote_artifact(
            "experiment", "L", "orbit-1", expected_artifact_id=expected_id
        )

        assert tracker.get_remote_artifact("experiment", "L", "orbit-1") == remaining_id
        assert tracker.get_remote_artifact("experiment", "L", "orbit-2") == expected_id
        assert tracker.get_remote_artifact("model", "L", "orbit-1") == expected_id
        assert (
            tracker.get_remote_artifact("experiment", "other", "orbit-1") == expected_id
        )

    def test_unconditional_delete_works_with_backend_without_expected_id(
        self, tracker: ExperimentTracker, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        delete = tracker.backend.delete_remote_artifact

        def legacy_delete(local_type: str, local_id: str, orbit_id: str) -> None:
            delete(local_type, local_id, orbit_id)

        monkeypatch.setattr(tracker.backend, "delete_remote_artifact", legacy_delete)
        tracker.set_remote_artifact("experiment", "L", "orbit-1", "a1")

        tracker.delete_remote_artifact("experiment", "L", "orbit-1")

        assert tracker.get_remote_artifact("experiment", "L", "orbit-1") is None


class TestRemoteArtifactsMigration:
    def test_rollback_removes_table_and_restores_version_5(
        self, tmp_path: Path
    ) -> None:
        conn = sqlite3.connect(tmp_path / "meta.db")
        runner = MetaDBMigrationRunner(conn)
        runner.migrate(target_version=6)

        assert runner.get_current_version() == 6
        assert _table_exists(conn, "remote_artifacts")

        assert runner.rollback(target_version=5) == [6]
        assert runner.get_current_version() == 5
        assert not _table_exists(conn, "remote_artifacts")
