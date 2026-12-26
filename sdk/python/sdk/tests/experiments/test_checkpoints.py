import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from luml.artifacts.model import ModelReference
from luml.experiments.tracker import ExperimentTracker
from tests.artifacts.snapshot_helpers import extract_snapshot_db, live_database_state
from tests.experiments.metric_helpers import make_revision2_store


def test_checkpoint_references(tracker: ExperimentTracker, tmp_path: Path) -> None:
    exp = tracker.start_experiment()
    path = tmp_path / "weights.pt"
    path.write_bytes(b"state")
    tracker.log_checkpoint("s3://bucket/old", step=42)
    tracker.log_checkpoint(path, step=42)
    tracker.log_checkpoint("s3://bucket/latest")
    tracker.log_checkpoint("missing", step=2)
    tracker.end_experiment()

    missing, local, remote = tracker.get_checkpoints(exp)
    assert (missing.step, missing.exists, missing.size) == (2, False, None)
    assert (local.step, local.path, local.size, local.exists) == (
        42,
        str(path),
        5,
        True,
    )
    assert local.logged_ms
    assert local.format is None
    assert (remote.step, remote.exists, remote.size) == (43, None, None)
    path.unlink()
    assert tracker.get_checkpoints(exp)[1].exists is False


def test_history_and_implicit_steps(tracker: ExperimentTracker) -> None:
    parent = tracker.start_experiment("tts-ft-v2", group="tts")
    tracker.log_dynamic("system/cpu", 1, step=0)
    tracker.log_dynamic("loss", 4, step=0)
    tracker.log_distribution("weights/a", [1], step=10)
    tracker.log_image("media", b"sample", step=30)
    tracker.log_dynamic("sparse", 1, step=5)
    tracker.log_dynamic("loss", 3, step=750)
    tracker.log_checkpoint("s3://bucket/750", step=750)
    tracker.log_dynamic("loss", 2, step=760)
    tracker.log_dynamic("later", 3, step=760)
    tracker.log_distribution("weights/a", [2], step=775)
    tracker.log_distribution("weights/b", [3], step=775)
    tracker.log_checkpoint("s3://bucket/800", step=800)
    tracker.fail_experiment()

    ckpt = tracker.resume_from("tts-ft-v2", step=750)
    assert ckpt.path == "s3://bucket/750"
    child = tracker.current_experiment_id
    assert child
    assert child != parent
    assert tracker.get_experiment_record(child).group_name == "tts"
    assert tracker.get_experiment_layout(child) is None
    assert tracker.get_reruns(parent)[0]["id"] == child
    assert tracker.get_rerun(child)["time_shift_ms"] is not None
    assert tracker.get_media_panels(child) == []
    assert tracker.list_attachments(child) == []
    assert tracker.get_checkpoints(child) == []
    tracker.log_checkpoint("gs://bucket/new")
    assert tracker.get_checkpoints(child)[0].step == 751
    assert tracker.get_metric_panel_keys(child) == ["loss", "sparse"]
    assert [(p.key, p.position) for p in tracker.get_distribution_panels(child)] == [
        ("weights/a", 2)
    ]
    assert [p.step for p in tracker.get_distribution_points(child, "weights/a")] == [10]
    assert [p.key for p in tracker.get_metric_catalog(child).metrics] == [
        "loss",
        "sparse",
    ]
    tracker.log_dynamic("loss", 1)
    tracker.log_dynamic("loss", 0)
    tracker.log_dynamic("sparse", 3)
    tracker.log_dynamic("new", 1, step=500)
    tracker.log_dynamic("new", 2)
    tracker.log_image("sample", b"img")
    tracker.log_distribution("weights/a", [3])
    tracker.log_distribution("other", [4])
    tracker.end_experiment()
    assert [
        p["step"] for p in tracker.get_experiment_metric_history(child, "loss")
    ] == [0, 750, 751, 752]
    assert [
        p["step"] for p in tracker.get_experiment_metric_history(parent, "loss")
    ] == [0, 750, 760]
    assert [p["step"] for p in tracker.get_experiment_metric_history(child, "new")] == [
        500,
        751,
    ]
    assert tracker.get_experiment_metric_history(child, "sparse")[-1]["step"] == 751
    assert tracker.get_media_items(child, "sample")[0].step == 751
    for key in ("weights/a", "other"):
        assert tracker.get_distribution_points(child, key)[-1].step == 751
    assert tracker.get_metric_buckets(child, "loss", level=12).buckets[0].sum == 8


def test_rerun_logs_selected_layers_through_step_800(
    tracker: ExperimentTracker,
) -> None:
    layers = ["encoder", "decoder", "projection"]
    weights = [[1], [2], [3]]
    gradients = [[-1], [-2], [-3]]
    model = SimpleNamespace(
        layers=[
            SimpleNamespace(name=name, weights=[weight])
            for name, weight in zip(layers, weights, strict=True)
        ],
        trainable_variables=weights,
    )
    parent = tracker.start_experiment("tts-ft-v2")
    for step in (700, 750, 800):
        tracker.log_distributions(
            model, step=step, every_n_steps=50, gradients=gradients
        )
        if step == 750:
            tracker.log_checkpoint("s3://bucket/750", step=750)
    tracker.fail_experiment()
    original = {
        key: tracker.get_distribution_points(parent, key)
        for layer in layers
        for key in (f"weights/{layer}", f"gradients/{layer}")
    }

    tracker.resume_from("tts-ft-v2", step=750)
    child = tracker.current_experiment_id
    assert child
    for key, points in original.items():
        assert [p.step for p in points] == [700, 750, 800]
        assert tracker.get_distribution_points(child, key) == points[:2]

    for _ in range(50):
        tracker.log_distributions(
            model,
            layers=["decoder", "projection"],
            every_n_steps=1,
            gradients=gradients,
        )
    tracker.end_experiment()

    for key, points in original.items():
        rerun = tracker.get_distribution_points(child, key)
        assert rerun[:2] == points[:2]
        expected = [] if key.endswith("/encoder") else list(range(751, 801))
        assert [p.step for p in rerun[2:]] == expected
        assert tracker.get_distribution_points(parent, key) == points


def test_rerun_steps_follow_each_selected_distribution(
    tracker: ExperimentTracker,
) -> None:
    encoder, decoder = [1], [2]
    model = SimpleNamespace(
        layers=[
            SimpleNamespace(name="encoder", weights=[encoder]),
            SimpleNamespace(name="decoder", weights=[decoder]),
        ],
        trainable_variables=[encoder, decoder],
    )
    tracker.resume_from("remote", step=750, path="gs://bucket/750")
    child = tracker.current_experiment_id
    assert child
    tracker.log_distributions(model, layers=["encoder"], every_n_steps=1)
    tracker.log_distributions(
        model, layers=["decoder"], gradients=[None, [-2]], every_n_steps=1
    )
    tracker.log_distributions(model, gradients=[[-1], [-2]], every_n_steps=1)
    tracker.log_distributions(model, layers=["encoder"], every_n_steps=2)
    tracker.log_distributions(model, gradients=[[-1], [-2]], every_n_steps=2)
    tracker.log_distributions(model, layers=["decoder"], step=800, every_n_steps=2)
    tracker.end_experiment()

    def steps(key: str) -> list[int]:
        return [p.step for p in tracker.get_distribution_points(child, key)]

    assert steps("weights/encoder") == [751, 752, 754]
    assert steps("gradients/encoder") == [751, 752]
    assert steps("weights/decoder") == [751, 752, 800]
    assert steps("gradients/decoder") == [751, 752]


def test_no_copy_and_nonlocal(tracker: ExperimentTracker) -> None:
    parent = tracker.start_experiment(group="tts")
    tracker.log_dynamic("loss", 3)
    tracker.log_checkpoint("s3://bucket/file", step=9)
    tracker.end_experiment()
    with pytest.raises(ValueError, match="checkpoint"):
        tracker.resume_from(parent, step=10)
    with pytest.raises(ValueError, match="nonlocal"):
        tracker.resume_from("unknown", step=5)
    assert len(tracker.list_experiments()) == 1
    assert tracker.current_experiment_id is None

    assert tracker.resume_from(parent, group="asr", copy_history=False).step == 9
    child = tracker.current_experiment_id
    assert child
    assert tracker.get_metric_panel_keys(child) == []
    assert tracker.get_experiment_record(child).group_name == "asr"
    assert tracker.get_rerun(child).get("time_shift_ms") is None
    tracker.log_dynamic("loss", 2)
    tracker.end_experiment()
    assert tracker.get_experiment_metric_history(child, "loss")[0]["step"] == 10

    remote = tracker.resume_from("remote", step=750, path="gs://other/file")
    assert remote.path == "gs://other/file"
    child = tracker.current_experiment_id
    assert child
    assert tracker.get_experiment_record(child).group_name == "default"
    assert tracker.get_rerun(child)["name"] == "remote"
    assert tracker.get_rerun(child)["group_id"] is None
    tracker.log_distribution("act", [1])
    tracker.log_image("img", b"sample")
    tracker.end_experiment()
    assert tracker.get_distribution_points(child, "act")[0].step == 751
    assert tracker.get_media_items(child, "img")[0].step == 751


def test_chain_export_and_deletion(
    tracker: ExperimentTracker,
    tmp_path: Path,
    dummy_model_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    a = tracker.start_experiment("A")
    start = int(tracker.get_experiment_record(a).created_at.timestamp() * 1000)
    now = start + 100
    monkeypatch.setattr("luml.experiments.backends.sqlite._utc_now_ms", lambda: now)
    tracker.log_dynamic("loss", 3)
    tracker.log_checkpoint("s3://bucket/a", step=0)
    tracker.end_experiment()
    now += 86_400_000
    tracker.resume_from(a, name="B")
    b = tracker.current_experiment_id
    assert b
    now += 200
    tracker.log_dynamic("loss", 2)
    tracker.log_checkpoint("s3://bucket/b", step=1)
    tracker.end_experiment()
    now += 3_600_000
    tracker.resume_from(b)
    c = tracker.current_experiment_id
    assert c
    now += 50
    tracker.log_dynamic("loss", 1)
    tracker.log_checkpoint("s3://bucket/c", step=2)
    tracker.end_experiment()
    tracker.update_experiment(b, name="renamed")
    rerun = tracker.get_rerun(c)
    assert rerun["name"] == "renamed"
    assert rerun["copied_ms"] == {"loss": 300}
    assert rerun["time_shift_ms"] == 3_600_000
    assert rerun["previous_shifts"] == [[0, 86_400_000]]
    archive = tmp_path / "experiment.luml"
    tracker.export(str(archive), experiment_id=c)
    tracker.update_experiment(b, name="second rename")
    tracker.link_to_model(ModelReference(str(dummy_model_file)), c)
    for artifact, expected in [
        (archive, "renamed"),
        (dummy_model_file, "second rename"),
    ]:
        copy = artifact.with_suffix(".db")
        extract_snapshot_db(artifact, copy)
        with sqlite3.connect(copy) as conn:
            info = dict(conn.execute("SELECT key, value FROM experiment_info"))
            assert info["rerun_of_name"] == expected
            assert info["rerun_of_id"] == b
            assert info["rerun_step"] == "1"
            assert info["rerun_time_shift_ms"] == "3600000"
            assert conn.execute("SELECT path FROM checkpoints").fetchall() == [
                ("s3://bucket/c",)
            ]
    tracker.delete_experiment(b)
    assert tracker.get_reruns(a) == []
    assert tracker.get_rerun(c)["id"] == b
    assert tracker.get_rerun(c)["group_id"] is None
    assert [p["value"] for p in tracker.get_experiment_metric_history(c, "loss")] == [
        3,
        2,
        1,
    ]


def test_checkpoint_legacy_validation_and_ambiguous_names(tmp_path: Path) -> None:
    path = make_revision2_store(tmp_path, "legacy")
    tracker = ExperimentTracker(f"sqlite://{tmp_path}", system_metrics=False)
    before = live_database_state(path)
    assert tracker.get_checkpoints("legacy") == []
    with pytest.raises(ValueError, match="active"):
        tracker.log_checkpoint("file.pt")
    with pytest.raises(ValueError, match="path"):
        tracker.log_checkpoint("", experiment_id="legacy")
    assert before == live_database_state(path)
    tracker.log_checkpoint("file.pt", experiment_id="legacy")
    assert tracker.get_checkpoints("legacy")[0].step == 0
    for _ in range(2):
        tracker.start_experiment("repeated")
        tracker.end_experiment()
    with pytest.raises(ValueError, match="Ambiguous"):
        tracker.resume_from("repeated")


def test_failed_copy_does_not_replace_active_experiment(
    tracker: ExperimentTracker, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = tracker.start_experiment()
    tracker.log_dynamic("loss", 1)
    tracker.log_checkpoint("s3://bucket/model", step=3)

    def fail_copy(*args) -> None:
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr("luml.experiments.backends.sqlite.refresh_buckets", fail_copy)
    with pytest.raises(sqlite3.OperationalError, match="disk full"):
        tracker.resume_from(original)
    assert tracker.current_experiment_id == original
    assert [r.id for r in tracker.list_experiments()] == [original]
    tracker.end_experiment()
