import sqlite3
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import psutil
import pytest

from luml.experiments.tracker import ExperimentTracker
from tests.artifacts.snapshot_helpers import extract_snapshot_db


@pytest.mark.parametrize(
    "gpu",
    [
        None,
        Mock(nvmlDeviceGetCount=lambda: 0),
        Mock(nvmlInit=Mock(side_effect=OSError)),
    ],
)
def test_host_samples_are_timed_and_exported_without_a_gpu(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, gpu: Mock | None
) -> None:
    monkeypatch.setitem(sys.modules, "pynvml", gpu)
    monkeypatch.setattr(psutil, "cpu_percent", Mock(return_value=32.5))
    monkeypatch.setattr(
        psutil, "virtual_memory", lambda: SimpleNamespace(used=4_000_000_000)
    )
    tracker = ExperimentTracker(f"sqlite://{tmp_path}")
    exp = tracker.start_experiment()
    expected = {"system/cpu_utilization": 32.5, "system/memory_gb": 4.0}
    assert tracker.get_metric_panel_keys(exp) == list(expected)
    tracker.end_experiment()
    archive = tmp_path / "run.luml"
    tracker.export(str(archive), experiment_id=exp)
    copy = tmp_path / "copy.db"
    extract_snapshot_db(archive, copy)
    with sqlite3.connect(copy) as conn:
        start_ms = int(
            conn.execute(
                "SELECT value FROM experiment_info WHERE key='start_ms'"
            ).fetchone()[0]
        )
        assert start_ms == int(
            tracker.get_experiment_record(exp).created_at.timestamp() * 1000
        )
        for key, value in expected.items():
            buckets, times = tracker.get_timed_metric_buckets(exp, key, level=0)
            assert buckets.buckets[0].sum == value
            logged = times[0][0]
            assert logged is not None
            assert logged >= start_ms
            assert conn.execute(
                "SELECT step, value, logged_ms FROM metric_points p "
                "JOIN metric_keys k ON k.id=p.metric_id WHERE k.key=?",
                (key,),
            ).fetchall() == [(0, value, logged)]


def test_gpu_samples_cover_the_machine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gpu = Mock(
        nvmlDeviceGetCount=lambda: 2,
        nvmlDeviceGetHandleByIndex=lambda i: i,
        nvmlDeviceGetUtilizationRates=lambda i: SimpleNamespace(gpu=[40, 90][i]),
        nvmlDeviceGetMemoryInfo=lambda i: SimpleNamespace(
            used=[1_000_000_000, 2_500_000_000][i]
        ),
    )
    monkeypatch.setitem(sys.modules, "pynvml", gpu)
    with ExperimentTracker(f"sqlite://{tmp_path}") as tracker:
        exp = tracker.start_experiment()
    values = tracker.get_experiment(exp).dynamic_metrics
    assert values["system/gpu_utilization"] == [{"step": 0, "value": 65}]
    assert values["system/gpu_memory_gb"] == [{"step": 0, "value": 3.5}]
    gpu.nvmlShutdown.assert_called_once()


def test_system_metrics_can_be_disabled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cpu = Mock()
    monkeypatch.setattr(psutil, "cpu_percent", cpu)
    with ExperimentTracker(f"sqlite://{tmp_path}", system_metrics=False) as tracker:
        exp = tracker.start_experiment()
        tracker.log_dynamic("loss", 1)
    cpu.assert_not_called()
    assert tracker.get_metric_panel_keys(exp) == ["loss"]


def test_sampling_recovers_and_stops_per_experiment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("luml.experiments._system_metrics.SAMPLE_INTERVAL", 0.02)
    tracker = ExperimentTracker(f"sqlite://{tmp_path}", flush_interval=0)
    log = tracker.backend.log_dynamic
    sampled = threading.Event()
    calls: list[str] = []

    def record(exp: str, key: str, value: float, step: int | None = None) -> None:
        if key == "system/memory_gb":
            calls.append(exp)
            if len(calls) == 1:
                raise OSError
        log(exp, key, value, step)
        if key == "system/memory_gb" and exp == "a" and calls.count("a") >= 3:
            sampled.set()

    monkeypatch.setattr(tracker.backend, "log_dynamic", record)
    tracker.start_experiment(experiment_id="a")
    tracker.log_dynamic("loss", 1)
    tracker.start_experiment(experiment_id="b")
    tracker.fail_experiment("b")
    stopped = calls.count("b")
    sampled.clear()
    assert sampled.wait(3)
    tracker.end_experiment("a")
    assert calls.count("b") == stopped
    assert tracker.get_experiment_record("a").status == "completed"
    assert tracker.get_experiment_record("b").status == "error"
    assert tracker.get_experiment("a").dynamic_metrics["loss"] == [
        {"step": 0, "value": 1}
    ]
    _, times = tracker.get_timed_metric_buckets("a", "system/memory_gb", level=0)
    assert len(times) >= 2
    assert times[-1][0] > times[0][0]


def test_failed_cpu_read_and_thread_start_do_not_break_logging(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(psutil, "cpu_percent", Mock(side_effect=OSError))
    monkeypatch.setattr(
        "luml.experiments._system_metrics.SystemMetrics.start",
        Mock(side_effect=RuntimeError),
    )
    with ExperimentTracker(f"sqlite://{tmp_path}") as tracker:
        exp = tracker.start_experiment()
        tracker.log_dynamic("loss", 1)
    data = tracker.get_experiment(exp)
    assert "system/cpu_utilization" not in data.dynamic_metrics
    assert "system/memory_gb" in data.dynamic_metrics
    assert data.dynamic_metrics["loss"] == [{"step": 0, "value": 1}]
    assert tracker.get_experiment_record(exp).status == "completed"
