import json
import sqlite3
import tarfile
from pathlib import Path

import pytest

from luml.experiments import EvalMedia
from luml.experiments.backends.sqlite import SQLiteBackend
from luml.experiments.tracker import ExperimentTracker
from tests.artifacts.snapshot_helpers import extract_snapshot_db, live_database_state
from tests.experiments.metric_helpers import make_revision2_store


def test_media_steps_items_and_export(
    tracker: ExperimentTracker, tmp_path: Path
) -> None:
    exp = tracker.start_experiment()
    tracker.log_dynamic("train/loss", 2)
    tracker.log_image("samples/frame", b"first", step=300, item="a")
    tracker.log_image("samples/frame", b"second", step=300, item="b")
    tracker.log_dynamic("val/loss", 3)
    tracker.log_image("samples/frame", b"third", step=400, item="b")
    tracker.log_image("samples/frame", b"replacement", step=300, item="b")
    tracker.log_image("samples/frame", b"next")
    audio = tmp_path / "voice.MP3"
    audio.write_bytes(b"recording")
    tracker.log_audio("voice", audio)
    tracker.log_video("clip", b"movie")
    tracker.end_experiment()

    items = tracker.get_media_items(exp, "samples/frame")
    assert [(i.step, i.item) for i in items] == [
        (300, "a"),
        (300, "b"),
        (400, "b"),
        (401, ""),
    ]
    assert [tracker.get_attachment(i.file_path, exp) for i in items] == [
        b"first",
        b"replacement",
        b"third",
        b"next",
    ]
    assert all(
        i.size and i.logged_ms and i.file_path.startswith("_media/panels/")
        for i in items
    )
    voice = tracker.get_media_items(exp, "voice")[0]
    assert voice.step == 0
    assert voice.file_path.endswith(".mp3")
    assert tracker.get_media_items(exp, "clip")[0].file_path.endswith(".mp4")
    assert [folder.name for folder in tracker.list_attachments_tree(exp)] == ["_media"]
    assert len(tracker.list_attachments(exp)) == 6

    archive = tmp_path / "experiment.luml"
    tracker.export(str(archive), experiment_id=exp)
    copy = tmp_path / "copy.db"
    extract_snapshot_db(archive, copy)
    with sqlite3.connect(copy) as conn:
        assert conn.execute(
            "SELECT key, kind FROM media_keys ORDER BY id"
        ).fetchall() == [
            ("samples/frame", "image"),
            ("voice", "audio"),
            ("clip", "video"),
        ]
        assert conn.execute("SELECT count(*) FROM media_items").fetchone() == (6,)
    with tarfile.open(archive) as tar:
        index_file = tar.extractfile("attachments.index.json")
        assert index_file is not None
        index = json.load(index_file)
        start, size = index["attachments/" + voice.file_path]
        data = tar.extractfile("attachments.tar")
        assert data is not None
        data.seek(start)
        assert data.read(size) == b"recording"


def test_media_validation_and_legacy_upgrade(tmp_path: Path) -> None:
    path = make_revision2_store(tmp_path, "exp")
    tracker = ExperimentTracker(f"sqlite://{tmp_path}")
    before = live_database_state(path)
    assert tracker.get_media_items("exp", "sample") == []
    with pytest.raises(ValueError, match="active experiment"):
        tracker.log_image("sample", b"image")
    with pytest.raises(TypeError):
        tracker.log_audio(
            "sample",
            b"bytes",
            step=1.5,  # ty: ignore[invalid-argument-type]
            experiment_id="exp",
        )
    with pytest.raises(FileNotFoundError):
        tracker.log_video("sample", tmp_path / "missing.mp4", experiment_id="exp")
    assert live_database_state(path) == before
    tracker.log_image("sample", b"image", experiment_id="exp")
    with pytest.raises(ValueError, match="image"):
        tracker.log_audio("sample", b"bytes", experiment_id="exp")
    for name in ("_media", "./_media/test", "_media\\test", "_media/panels/file"):
        with pytest.raises(ValueError, match="reserved"):
            tracker.log_attachment(name, "bad", experiment_id="exp")
    assert len(tracker.list_attachments("exp")) == 1
    assert isinstance(tracker.backend, SQLiteBackend)
    tracker.backend.close()


def test_rejected_replacement_keeps_the_existing_attachment(tmp_path: Path) -> None:
    tracker = ExperimentTracker(f"sqlite://{tmp_path}")
    exp = tracker.start_experiment()
    tracker.log_image("frame", b"first", step=3)
    tracker.log_attachment("xmedia/other", "unrelated")
    assert [f.name for f in tracker.list_attachments_tree(exp, "_media")] == ["panels"]
    folder = tmp_path / exp
    with sqlite3.connect(folder / "exp.db") as db:
        db.execute("""
            CREATE TRIGGER reject BEFORE INSERT ON media_items
            BEGIN SELECT RAISE(ABORT, 'rejected'); END
        """)
    with pytest.raises(sqlite3.IntegrityError, match="rejected"):
        tracker.log_image("frame", b"second", step=3)
    (item,) = tracker.get_media_items(exp, "frame")
    assert tracker.get_attachment(item.file_path) == b"first"
    assert list((folder / "attachments" / "_media" / "panels").iterdir()) == [
        folder / "attachments" / item.file_path
    ]
    tracker.end_experiment()
    assert isinstance(tracker.backend, SQLiteBackend)
    tracker.backend.close()


def test_eval_media_stays_with_its_sample_and_export(
    tracker: ExperimentTracker, tmp_path: Path
) -> None:
    exp = tracker.start_experiment()
    voice = tmp_path / "voice.MP3"
    voice.write_bytes(b"recording")
    inputs = {"path": str(voice), "voice": EvalMedia("audio", voice)}
    tracker.log_eval_sample(
        "../sample",
        "dataset",
        inputs,
        outputs={"frame": EvalMedia("image", b"frame")},
        references={"clip": EvalMedia("video", b"movie")},
        scores={"quality": 1},
    )
    assert isinstance(inputs["voice"], EvalMedia)
    tracker.end_experiment()
    assert tracker.get_media_panels(exp) == []
    sample = tracker.get_experiment_evals(exp).items[0]
    assert sample.inputs["path"] == str(voice)
    assert sample.outputs
    assert sample.refs
    assert sample.scores == {"quality": 1}
    archive = tmp_path / "experiment.luml"
    tracker.export(str(archive), experiment_id=exp)
    copy = tmp_path / "copy.db"
    extract_snapshot_db(archive, copy)
    with sqlite3.connect(copy) as conn, tarfile.open(archive) as tar:
        fields = conn.execute("SELECT inputs, outputs, refs FROM evals").fetchone()
        assert list(map(json.loads, fields)) == [
            sample.inputs,
            sample.outputs,
            sample.refs,
        ]
        index_file = tar.extractfile("attachments.index.json")
        data = tar.extractfile("attachments.tar")
        assert index_file
        assert data
        index = json.load(index_file)
        for value, kind, extension, content in (
            (sample.inputs["voice"], "audio", ".mp3", b"recording"),
            (sample.outputs["frame"], "image", ".png", b"frame"),
            (sample.refs["clip"], "video", ".mp4", b"movie"),
        ):
            name = value["_media"]["file_path"]
            assert name.startswith("_media/evals/")
            assert name.endswith(extension)
            assert value == {
                "_media": {"kind": kind, "file_path": name, "size": len(content)}
            }
            assert tracker.get_attachment(name, exp) == content
            start, size = index["attachments/" + name]
            data.seek(start)
            assert data.read(size) == content


def test_eval_replacement_is_atomic_and_scoped_to_dataset(
    tracker: ExperimentTracker, tmp_path: Path
) -> None:
    exp = tracker.start_experiment()
    for dataset in ("one", "two"):
        tracker.log_eval_sample("1", dataset, {"x": EvalMedia("image", b"old")})
    original = tracker.list_attachments(exp)
    assert len(original) == 2
    with pytest.raises(ValueError, match="Unsupported"):
        tracker.log_eval_sample(
            "1",
            "one",
            {"x": EvalMedia("audio", b"new")},
            outputs={"y": EvalMedia("video", "clip.png")},
        )
    folder = tmp_path / "experiments" / exp
    with sqlite3.connect(folder / "exp.db") as db:
        db.execute("""
            CREATE TRIGGER reject BEFORE INSERT ON evals
            BEGIN SELECT RAISE(ABORT, 'rejected'); END
        """)
    with pytest.raises(sqlite3.IntegrityError, match="rejected"):
        tracker.log_eval_sample("1", "one", {"x": EvalMedia("image", b"new")})
    assert tracker.list_attachments(exp) == original
    assert len(list((folder / "attachments").rglob("*.*"))) == 2
    with sqlite3.connect(folder / "exp.db") as db:
        db.execute("DROP TRIGGER reject")
    tracker.log_eval_sample("1", "one", {"x": EvalMedia("image", b"new")})
    tracker.log_eval_sample("1", "two", {"x": "text"})
    (remaining,) = tracker.list_attachments(exp)
    assert tracker.get_attachment(remaining.name) == b"new"
    assert all(not (folder / "attachments" / old.name).exists() for old in original)
