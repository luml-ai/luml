import sqlite3
import threading
from pathlib import Path
from unittest.mock import Mock

import pytest

from luml.experiments import EvalMedia, _system_metrics
from luml.experiments.backends import sqlite
from luml.experiments.tracker import ExperimentTracker


def test_heartbeat_without_system_metrics_recovers_and_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_system_metrics, "HEARTBEAT_INTERVAL", 0.02)
    tracker = ExperimentTracker(f"sqlite://{tmp_path}", system_metrics=False)
    recorded = threading.Event()
    write = tracker.backend.record_heartbeat
    calls = []

    def heartbeat(exp: str) -> None:
        calls.append(exp)
        if len(calls) == 1:
            raise OSError
        write(exp)
        recorded.set()

    monkeypatch.setattr(tracker.backend, "record_heartbeat", heartbeat)
    exp = tracker.start_experiment()
    tracker.log_dynamic("loss", 1)
    assert recorded.wait(3)
    tracker.end_experiment()
    recorded.clear()
    assert not recorded.wait(0.06)
    assert tracker.get_metric_panel_keys(exp) == ["loss"]
    with sqlite3.connect(tmp_path / "meta.db") as db:
        assert db.execute("SELECT alive_ms FROM experiments").fetchone()[0] > 0


def test_status_timeout_legacy_signal_and_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with ExperimentTracker(f"sqlite://{tmp_path}", system_metrics=False) as tracker:
        exp = tracker.start_experiment()
        tracker.log_dynamic("system/cpu_utilization", 0.1, step=600)
        tracker.log_dynamic("loss", 2, step=3)
        tracker.log_image("sample", b"image", step=6)
        tracker.log_distribution("activations", [1], step=5)
        with sqlite3.connect(tmp_path / "meta.db") as db:
            start = db.execute("SELECT alive_ms FROM experiments").fetchone()[0]
            assert start is not None
            now = start + 119_999
            monkeypatch.setattr(sqlite, "_utc_now_ms", lambda: now)
            status = tracker.get_run_status(exp)
            assert status.running
            assert status.last_step == 6
            now += 1
            status = tracker.get_run_status(exp)
            assert not status.running
            assert status.per_day is None
            assert tracker.get_experiment_record(exp).status == "active"
            tracker.backend.record_heartbeat(exp)
            assert tracker.get_run_status(exp).running
            db.execute("UPDATE experiments SET alive_ms = NULL")
            db.commit()
            now += 120_000
            assert tracker.get_run_status(exp).running


def test_growth_window_warning_once_and_finished_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    tracker = ExperimentTracker(f"sqlite://{tmp_path}", system_metrics=False)
    exp = tracker.start_experiment()
    start = int(tracker.get_experiment_record(exp).created_at.timestamp() * 1000)
    now = start + 599_999
    monkeypatch.setattr(sqlite, "_utc_now_ms", lambda: now)
    tracker.log_image("samples", b"image")
    tracker.log_attachment("other", b"ordinary", binary=True)
    with sqlite3.connect(tmp_path / exp / "exp.db") as db:
        db.execute("UPDATE media_items SET size = 62500000")
        db.execute("UPDATE attachments SET size = 999999999 WHERE name='other'")
        db.commit()
    sampler = tracker._active_experiment.samplers[exp]
    sampler.heartbeat()
    assert tracker.get_run_status(exp).per_day is None
    assert "growing" not in capsys.readouterr().err
    now += 1
    sampler.heartbeat()
    assert tracker.get_run_status(exp).per_day == "9 GB"
    sampler.heartbeat()
    assert capsys.readouterr().err.count("growing by about 9 GB a day") == 1
    now += 600_000
    sampler.heartbeat()
    assert tracker.get_run_status(exp).per_day is None
    tracker.log_dynamic("loss", 1)
    tracker.fail_experiment()
    status = tracker.get_run_status(exp)
    assert not status.running
    assert status.per_day is None
    assert status.logged_size.startswith("62.")
    assert status.logged_size.endswith(" MB")


def test_distribution_growth_without_media(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with ExperimentTracker(f"sqlite://{tmp_path}", system_metrics=False) as tracker:
        exp = tracker.start_experiment()
        now = sqlite._utc_now_ms() + 600_000
        monkeypatch.setattr(sqlite, "_utc_now_ms", lambda: now)
        tracker.backend.record_heartbeat(exp)
        for key in ["weights/net", "gradients/net"]:
            tracker.log_distribution(key, [1, 2], step=0)
            tracker.log_distribution(key, [1, 2], step=1)
        with sqlite3.connect(tmp_path / exp / "exp.db") as db:
            db.execute("UPDATE distribution_points SET counts = zeroblob(10000000)")
            db.commit()
        status = tracker.get_run_status(exp)
        assert status.per_day is not None
        assert status.layers == 1
        assert status.distribution_size == "40 MB"
        now += 600_001
        tracker.backend.record_heartbeat(exp)
        assert tracker.get_run_status(exp).per_day is None


def test_warning_failure_does_not_stop_logging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with ExperimentTracker(f"sqlite://{tmp_path}", system_metrics=False) as tracker:
        exp = tracker.start_experiment()
        monkeypatch.setattr(
            tracker.backend, "get_run_status", Mock(side_effect=OSError)
        )
        tracker._active_experiment.samplers[exp].heartbeat()
        tracker.log_dynamic("loss", 2)
    assert tracker.get_experiment_record(exp).status == "completed"


def test_growth_threshold_stale_and_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with ExperimentTracker(f"sqlite://{tmp_path}", system_metrics=False) as tracker:
        exp = tracker.start_experiment()
        now = sqlite._utc_now_ms() + 600_000
        monkeypatch.setattr(sqlite, "_utc_now_ms", lambda: now)
        tracker.backend.record_heartbeat(exp)
        tracker.log_audio("sample", b"audio")
        with sqlite3.connect(tmp_path / exp / "exp.db") as db:
            db.execute("UPDATE media_items SET size = 34700000")
            db.commit()
            assert tracker.get_run_status(exp).per_day is None
            db.execute("UPDATE media_items SET size = 34740000")
            db.commit()
        assert tracker.get_run_status(exp).per_day
        now += 120_000
        assert tracker.get_run_status(exp).per_day is None
        tracker.backend.record_heartbeat(exp)
        assert tracker.get_run_status(exp).per_day
        tracker.log_audio("sample", b"smaller", step=0)
        assert tracker.get_run_status(exp).per_day is None


def test_eval_media_contributes_to_growth_and_finished_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with ExperimentTracker(f"sqlite://{tmp_path}", system_metrics=False) as tracker:
        exp = tracker.start_experiment()
        tracker.log_eval_sample("1", "clips", {"video": EvalMedia("video", b"clip")})
        now = sqlite._utc_now_ms() + 601_000
        monkeypatch.setattr(sqlite, "_utc_now_ms", lambda: now)
        tracker.backend.record_heartbeat(exp)
        with sqlite3.connect(tmp_path / exp / "exp.db") as db:
            db.execute(
                "UPDATE attachments SET size = 62500000, "
                "created_at = datetime(?, 'unixepoch')",
                (now / 1000,),
            )
        assert tracker.get_run_status(exp).per_day == "9 GB"
        now += 601_000
        tracker.backend.record_heartbeat(exp)
        assert tracker.get_run_status(exp).per_day is None
        tracker.end_experiment()
        size = tracker.get_run_status(exp).logged_size
        assert size.startswith("62.")
        assert size.endswith(" MB")
