import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from luml.experiments.backends.sqlite import SQLiteBackend
from luml.experiments.tracker import ExperimentTracker
from tests.artifacts.snapshot_helpers import extract_snapshot_db, live_database_state
from tests.experiments.metric_helpers import make_revision2_store


def test_distributions_steps_order_and_export(
    tracker: ExperimentTracker, tmp_path: Path
) -> None:
    exp = tracker.start_experiment()
    tracker.log_dynamic("loss", 1)
    tracker.log_distribution("activations/a", [0], step=10)
    tracker.log_image("sample", b"image")
    tracker.log_dynamic("accuracy", 0.9)
    tracker.log_distribution("activations/b", [np.nan, np.inf, -np.inf])
    tracker.log_distribution("activations/a", [3, 3], step=4)
    values = np.array([[-1, 0, np.inf], [1, np.nan, -np.inf]])
    tracker.log_distribution("activations/a", values, step=10)
    tracker.log_distribution("activations/a", np.arange(65))
    tracker.end_experiment()

    assert [(p.position, p.key) for p in tracker.get_distribution_panels(exp)] == [
        (2, "activations/a"),
        (5, "activations/b"),
    ]
    assert tracker.get_media_panels(exp)[0].position == 3
    points = tracker.get_distribution_points(exp, "activations/a")
    assert [p.step for p in points] == [4, 10, 11]
    constant, mixed, uniform = points
    assert (constant.min, constant.max, constant.counts) == (3, 3, [2])
    assert (mixed.min, mixed.max, mixed.nan_count, mixed.inf_count) == (-1, 1, 1, 2)
    assert mixed.counts == np.histogram([-1, 0, 1], bins=64)[0].tolist()
    assert uniform.counts == [1] * 63 + [2]
    assert all(p.logged_ms for p in points)
    (invalid,) = tracker.get_distribution_points(exp, "activations/b")
    assert invalid.step == 0
    assert invalid.min is None
    assert invalid.max is None
    assert not any(invalid.counts)
    assert (invalid.nan_count, invalid.inf_count) == (1, 2)

    archive = tmp_path / "experiment.luml"
    tracker.export(str(archive), experiment_id=exp)
    copy = tmp_path / "copy.db"
    extract_snapshot_db(archive, copy)
    with sqlite3.connect(copy) as conn:
        counts, logged = conn.execute(
            "SELECT counts, logged_ms FROM distribution_points "
            "WHERE distribution_id = 2 AND step = 10"
        ).fetchone()
        assert json.loads(counts) == mixed.counts
        assert logged == mixed.logged_ms


def test_extreme_finite_ranges(tracker: ExperimentTracker) -> None:
    exp = tracker.start_experiment()
    for low, high in [(-1e308, 1e308), (1.0, np.nextafter(1.0, 2.0))]:
        values = np.array([low, high])
        tracker.log_distribution("extremes", values)
        np.testing.assert_array_equal(values, [low, high])
    for point in tracker.get_distribution_points(exp, "extremes"):
        assert point.counts == [1] + [0] * 62 + [1]
    tracker.end_experiment()


def test_model_sampling_and_keras_gradients(tracker: ExperimentTracker) -> None:
    exp = tracker.start_experiment()
    kernel, bias = np.array([1, 2]), np.array([3])
    model = SimpleNamespace(
        layers=[
            SimpleNamespace(name="dense", weights=[kernel, bias]),
            SimpleNamespace(name="frozen", weights=[np.array([5])]),
        ],
        trainable_variables=[kernel, bias],
    )
    tracker.log_distributions(model, gradients=[np.array([-2, 1]), None])
    # Skipped steps never inspect the model.
    tracker.log_distributions(None)
    tracker.log_distributions(model, layers=["dense"], every_n_steps=2)
    tracker.log_distributions(model, step=100)
    assert [p.key for p in tracker.get_distribution_panels(exp)] == [
        "weights/dense",
        "gradients/dense",
        "weights/frozen",
    ]
    points = tracker.get_distribution_points(exp, "weights/dense")
    assert [p.step for p in points] == [0, 2, 100]
    assert sum(points[0].counts) == 3
    (grad,) = tracker.get_distribution_points(exp, "gradients/dense")
    assert (grad.min, grad.max, sum(grad.counts)) == (-2, 1, 2)
    assert [p.step for p in tracker.get_distribution_points(exp, "weights/frozen")] == [
        0,
        100,
    ]
    tracker.end_experiment()


def test_torch_model_and_activation(tracker: ExperimentTracker) -> None:
    torch = pytest.importorskip("torch")
    model = torch.nn.Sequential(torch.nn.Linear(2, 3), torch.nn.Linear(3, 1))
    output = model(torch.ones(1, 2))
    output.sum().backward()
    exp = tracker.start_experiment()
    tracker.log_distributions(model, step=7, every_n_steps=1, layers=["0"])
    tracker.log_distribution("activations/output", output, step=7)
    assert [p.key for p in tracker.get_distribution_panels(exp)] == [
        "weights/0",
        "gradients/0",
        "activations/output",
    ]
    for key in ("weights/0", "gradients/0"):
        (point,) = tracker.get_distribution_points(exp, key)
        assert point.step == 7
        assert sum(point.counts) == 9
    assert output.requires_grad
    tracker.end_experiment()


def test_distributions_validation_and_legacy_upgrade(tmp_path: Path) -> None:
    path = make_revision2_store(tmp_path, "exp")
    tracker = ExperimentTracker(f"sqlite://{tmp_path}")
    before = live_database_state(path)
    assert tracker.get_distribution_panels("exp") == []
    assert tracker.get_distribution_points("exp", "sample") == []
    with pytest.raises(ValueError, match="active experiment"):
        tracker.log_distribution("sample", [1])
    with pytest.raises(ValueError, match="every_n_steps"):
        tracker.log_distributions(None, every_n_steps=0, experiment_id="exp")
    with pytest.raises(TypeError, match="integer"):
        tracker.log_distribution(
            "sample",
            [1],
            step=1.5,  # ty: ignore[invalid-argument-type]
            experiment_id="exp",
        )
    for invalid in (["1"], [1 + 2j]):
        with pytest.raises(TypeError, match="real numbers"):
            tracker.log_distribution("sample", invalid, experiment_id="exp")
    assert live_database_state(path) == before
    tracker.log_distribution("sample", [], experiment_id="exp")
    (empty,) = tracker.get_distribution_points("exp", "sample")
    assert empty.min is None
    assert empty.max is None
    assert (empty.nan_count, empty.inf_count, sum(empty.counts)) == (0, 0, 0)
    assert isinstance(tracker.backend, SQLiteBackend)
    tracker.backend.close()


def test_implicit_model_steps_keep_prior_histograms(tracker: ExperimentTracker) -> None:
    exp = tracker.start_experiment()
    tracker.log_distribution("weights/dense", [5], step=0)
    model = SimpleNamespace(
        layers=[SimpleNamespace(name="dense", weights=[np.array([3])])],
        trainable_variables=[],
    )
    tracker.log_distributions(model, every_n_steps=1)
    assert [
        (p.step, p.min) for p in tracker.get_distribution_points(exp, "weights/dense")
    ] == [(0, 5), (1, 3)]
    tracker.end_experiment()
