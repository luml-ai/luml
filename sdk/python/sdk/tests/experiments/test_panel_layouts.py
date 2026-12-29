import json
import sqlite3
import time
from pathlib import Path

import pytest

from luml.artifacts.model import ModelReference
from luml.experiments.backends.migration_runner import ExperimentMigrationRunner
from luml.experiments.tracker import ExperimentTracker
from tests.artifacts.snapshot_helpers import extract_snapshot_db, live_database_state
from tests.experiments.metric_helpers import LEGACY_INSERT, make_revision2_store

EXP_ID = "exp"


def test_metric_panel_order_survives_buffered_writes(tmp_path: Path) -> None:
    tracker = ExperimentTracker(
        f"sqlite://{tmp_path}", flush_interval=3600, system_metrics=False
    )
    tracker.start_experiment(experiment_id=EXP_ID)
    keys = ["train/loss", "acc", "eval/loss", "train/acc"]
    for key in [*keys, keys[1]]:
        tracker.log_dynamic(key, 1)
    assert tracker.get_metric_panel_keys(EXP_ID) == keys
    assert [m.key for m in tracker.get_metric_catalog(EXP_ID).metrics] == sorted(keys)
    tracker.end_experiment()
    tracker.backend.close()


def test_metric_panel_order_survives_a_legacy_upgrade(tmp_path: Path) -> None:
    path = make_revision2_store(tmp_path, EXP_ID)
    conn = sqlite3.connect(path)
    conn.executemany(LEGACY_INSERT, [("z", 1, 0, None), ("a", 1, 1, None)])
    conn.commit()
    conn.close()
    tracker = ExperimentTracker(f"sqlite://{tmp_path}")
    before = live_database_state(path)
    assert tracker.get_metric_panel_keys(EXP_ID) == ["z", "a"]
    assert live_database_state(path) == before
    tracker.log_dynamic("b", 1, experiment_id=EXP_ID)
    assert tracker.get_metric_panel_keys(EXP_ID) == ["z", "a", "b"]
    tracker.backend.close()


def test_group_and_experiment_layouts_persist_independently(tmp_path: Path) -> None:
    tracker = ExperimentTracker(f"sqlite://{tmp_path}")
    group = tracker.create_group("team")
    tracker.start_experiment(experiment_id=EXP_ID, group=group.name)
    tracker.end_experiment()
    assert tracker.get_group_layout(group.id) is None
    assert tracker.get_experiment_layout(EXP_ID) is None
    tracker.set_group_layout(group.id, {"pinned": ["train/loss"]})
    tracker.set_experiment_layout(EXP_ID, tracker.get_group_layout(group.id))
    tracker.set_group_layout(group.id, {"hidden": ["train/loss"]})
    tracker.backend.close()

    tracker = ExperimentTracker(f"sqlite://{tmp_path}")
    assert tracker.get_group_layout(group.id) == {"hidden": ["train/loss"]}
    assert tracker.get_experiment_layout(EXP_ID) == {"pinned": ["train/loss"]}
    tracker.set_experiment_layout(EXP_ID, {})
    assert tracker.get_experiment_layout(EXP_ID) == {}
    tracker.set_experiment_layout(EXP_ID, None)
    assert tracker.get_experiment_layout(EXP_ID) is None
    tracker.set_group_layout(group.id, None)
    assert tracker.get_group_layout(group.id) is None
    tracker.backend.close()


@pytest.mark.parametrize("revision", [2, 3, 4, 5])
def test_export_and_model_keep_a_layout_and_group_copy(
    tmp_path: Path, dummy_model_file: Path, revision: int
) -> None:
    store = tmp_path / "store"
    path = make_revision2_store(store, EXP_ID)
    conn = sqlite3.connect(path)
    # A fractional step forces the generation 1 fallback, including on embed.
    conn.execute(LEGACY_INSERT, ("loss", 1, 2.5 if revision == 2 else 1, None))
    conn.commit()
    ExperimentMigrationRunner(conn).migrate(revision)
    conn.close()
    before = live_database_state(path)

    tracker = ExperimentTracker(f"sqlite://{store}")
    record = tracker.get_experiment_record(EXP_ID)
    assert record is not None
    group = tracker.get_group(record.group_id)
    assert group is not None
    layout = {
        "pinned": ["loss"],
        "hidden": ["other"],
        "log_scale": ["loss"],
        "added": {"loss": ["val/loss"]},
    }
    tracker.set_group_layout(group.id, layout)
    start_ms = time.time_ns() // 1_000_000
    artifact = tmp_path / "experiment.tar"
    tracker.export(str(artifact), experiment_id=EXP_ID)
    tracker.set_experiment_layout(EXP_ID, {})
    tracker.link_to_model(ModelReference(str(dummy_model_file)), EXP_ID)
    end_ms = time.time_ns() // 1_000_000
    tracker.set_group_layout(group.id, None)
    tracker.set_experiment_layout(EXP_ID, None)
    tracker.backend.close()
    assert live_database_state(path) == before

    for source, expected in [(artifact, layout), (dummy_model_file, {})]:
        copy = source.with_suffix(".db")
        extract_snapshot_db(source, copy)
        conn = sqlite3.connect(copy)
        info = dict(conn.execute("SELECT key, value FROM experiment_info"))
        conn.close()
        assert info["group_id"] == group.id
        assert info["group_name"] == group.name
        assert int(info["start_ms"]) == int(record.created_at.timestamp() * 1000)
        assert start_ms <= int(info["group_layout_ms"]) <= end_ms
        assert json.loads(info["group_layout"]) == layout
        assert json.loads(info["layout"]) == expected


def test_sdk_only_export_carries_group_and_automatic_layout(
    tracker: ExperimentTracker, tmp_path: Path
) -> None:
    group = tracker.create_group("team")
    tracker.start_experiment(experiment_id=EXP_ID, group=group.name)
    artifact = tmp_path / "experiment.tar"
    tracker.export(str(artifact))
    tracker.end_experiment()
    copy = tmp_path / "copy.db"
    extract_snapshot_db(artifact, copy)
    conn = sqlite3.connect(copy)
    info = dict(conn.execute("SELECT key, value FROM experiment_info"))
    conn.close()
    assert info["group_id"] == group.id
    assert info["group_name"] == group.name
    assert json.loads(info["group_layout"]) == {}
    assert json.loads(info["layout"]) == {}
