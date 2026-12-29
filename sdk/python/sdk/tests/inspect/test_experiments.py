import io
import json
import sqlite3
import tarfile
from contextlib import closing
from pathlib import Path

import pytest
from tests.conftest import _symlink_dir
from tests.experiments.metric_helpers import LEGACY_INSERT, make_revision2_store

from luml import inspect, save_experiment
from luml.artifacts._helpers import add_bytes_to_tar
from luml.artifacts.model import ModelReference
from luml.experiments.backends._exceptions import ExperimentReaderTooOldError
from luml.experiments.backends.sqlite import SQLiteBackend
from luml.experiments.tracker import ExperimentTracker

FIXTURES = Path(__file__).parents[1] / "fixtures" / "experiment_snapshots"
TRACE_ID = "0af7651916cd43dd8448eb211c80319c"


def test_live_store_export_and_embedded_snapshot_agree(
    tracker: ExperimentTracker, tmp_path: Path
) -> None:
    store = tmp_path / "experiments"
    run = tracker.start_experiment(name="trial", tags=["test"])
    tracker.log_static("config", {"depth": 3, "enabled": False})
    tracker.log_dynamic("loss", 4.0, step=10)
    tracker.log_dynamic("loss", 2.0, step=-1)
    tracker.log_dynamic("loss", 1.0, step=10)
    tracker.log_span("abc", "span", "predict", 2, 8, status_code=1)
    tracker.log_eval_sample("e", "test", {"x": 1}, scores={"score": 0.9})
    tracker.log_attachment("logs/test.txt", "hello")
    tracker.end_experiment()

    path = tmp_path / "exp.luml"
    save_experiment(tracker, run, str(path))
    model = ModelReference(str(tmp_path / "model.luml"))
    with tarfile.open(model.path, "w") as archive:
        add_bytes_to_tar(archive, "manifest.json", b'{"variant": "pyfunc"}')
    tracker.link_to_model(model, run)

    assert inspect.list_experiments(db=store)["items"][0]["id"] == run
    assert inspect.show(run, db=store)["name"] == "trial"
    assert inspect.show(path)["tags"] == ["test"]
    assert inspect.params(run, db=store)["items"] == [
        {"key": "config", "value": {"depth": 3, "enabled": False}}
    ]
    assert inspect.metrics(run, db=store)["items"] == [
        {
            "key": "loss",
            "first_step": -1,
            "last_step": 10,
            "count": 2,
            "min": 1.0,
            "max": 2.0,
            "mean": 1.5,
            "final": 1.0,
        }
    ]
    for read in (
        inspect.params,
        inspect.metrics,
        inspect.evals,
        inspect.traces,
        inspect.attachments,
    ):
        assert read(run, db=store) == read(path) == read(model.path)
    for source in (run, path, model.path):
        assert inspect.trace(source, "abc", db=store) == inspect.trace(path, "abc")
        assert inspect.history(source, "loss", db=store) == inspect.history(
            path, "loss"
        )
        content = inspect.attachment(source, "logs/test.txt", db=store)
        assert content["content"] == "hello"


@pytest.mark.parametrize(
    "name",
    [
        "a_premigration_legacy_indexes",
        "b_premigration",
        "e_baseline_quirk",
        "f_model_sdk_0_5_0",
        "g_raw_sdk_0_5_0",
        "h_raw_model_sdk_0_5_0",
        "i_gen2_sdk_0_6_0",
        "j_gen2_model_sdk_0_6_0",
        "p_gen2_rev4_sdk_0_6_0",
    ],
)
def test_released_experiments_and_models(name: str) -> None:
    path = FIXTURES / f"{name}.tar"
    expected = json.loads(path.with_suffix(".json").read_text())
    assert inspect.show(path)["kind"] == expected["artifact_kind"]
    params = {p["key"]: p["value"] for p in inspect.params(path)["items"]}
    assert params == expected["expected"]["static_params"]
    metrics = {m["key"]: m for m in inspect.metrics(path)["items"]}
    assert metrics["val_accuracy"]["max"] == 25
    assert metrics["val_accuracy"]["final"] == 0.89
    assert metrics["val_accuracy"]["count"] == 40
    assert inspect.attachment(path, "notes.txt")["content"].startswith("fixture")
    summaries = inspect.traces(path)
    summary = next(t for t in summaries["items"] if t["trace_id"] == TRACE_ID)
    assert summary["execution_time"] == 900_000_000
    assert summary["state"] == 1
    assert summary["span_count"] == 4
    spans = inspect.trace(path, TRACE_ID, limit=3)
    assert spans["omitted"] == 1
    assert spans["items"][0]["attributes"]["user.city"] == "Zürich"
    assert spans["items"][2]["events"][0]["name"] == "retry"
    samples = inspect.evals(path, dataset="qa_set", limit=1)
    assert samples["omitted"] == 2
    sample = samples["items"][0]
    assert sample["scores"] == {"exact_match": 1.0, "relevance": 0.9}
    assert sample["traces"]["items"] == [{"trace_id": TRACE_ID}]
    if "eval_annotations" in expected["tables"]:
        assert sample["annotations"]["items"][0]["value"] is True
        assert spans["items"][1]["annotations"]["items"][0]["name"] == "correct"
    else:
        assert sample["annotations"]["items"] == []


def test_history_and_summary_across_generations() -> None:
    legacy = FIXTURES / "l_gen1_twin.tar"
    current = FIXTURES / "m_gen2_twin.tar"
    for path in (legacy, current):
        metrics = inspect.metrics(path)
        json.dumps(metrics, allow_nan=False)
        unstable = metrics["items"][0]
        assert unstable["key"] == "k"
        assert unstable["mean"] == 1.0
        assert unstable["max"] == unstable["final"] == "Infinity"
        history = inspect.history(path, "k", level=0, limit=2)
        assert history["omitted"] == 1
        assert history["items"][0]["mean"] == 1.0
        assert history["items"][1]["mean"] is None
        sparse = inspect.history(path, "sparse/negative", limit=5)
        assert sparse["first_step"] == -1_000_000
        assert sparse["items"][-1]["last_step"] == 1_000_003
        assert len(sparse["items"]) <= 5
    assert inspect.history(legacy, "k") == inspect.history(current, "k")


def _export_legacy_run(
    store: Path, rows: list[tuple[str, float, int | bytes, str | None]]
) -> Path:
    db = make_revision2_store(store, "run")
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.executemany(LEGACY_INSERT, rows)
    path = store / "run.luml"
    tracker = ExperimentTracker(f"sqlite://{store}")
    save_experiment(tracker, "run", str(path))
    return path


def test_legacy_binary_steps_and_collisions_match_export(tmp_path: Path) -> None:
    early = "2026-01-02 03:04:05.001"
    late = "2026-01-02 03:04:05.002"
    path = _export_legacy_run(
        tmp_path,
        [
            ("binary", 7.0, (3).to_bytes(8, "little"), None),
            ("mixed", 1.0, 0, early),
            ("mixed", 2.0, b"\x00", late),
            ("mixed", 3.0, 1, early),
            ("mixed", 4.0, b"\x01\x00", early + "9"),
            ("mixed", 5.0, (2).to_bytes(4, "little"), None),
            ("mixed", 6.0, (2).to_bytes(8, "little"), late),
        ],
    )
    db = tmp_path / "run" / "exp.db"
    before = db.read_bytes()
    summaries = inspect.metrics("run", db=tmp_path)
    assert summaries == inspect.metrics(path)
    assert [(m["key"], m["count"], m["final"]) for m in summaries["items"]] == [
        ("binary", 1, 7.0),
        ("mixed", 3, 6.0),
    ]
    binary = inspect.history("run", "binary", db=tmp_path)
    assert binary == inspect.history(path, "binary")
    assert binary["first_step"] == binary["last_step"] == 3
    mixed = inspect.history("run", "mixed", level=0, db=tmp_path)
    assert mixed == inspect.history(path, "mixed", level=0)
    assert [b["mean"] for b in mixed["items"]] == [2.0, 3.0, 6.0]
    assert db.read_bytes() == before


@pytest.mark.parametrize(("middle", "last", "level"), [(1, 64, 4), (64, 256, 5)])
def test_legacy_mean_across_buckets_matches_export(
    tmp_path: Path, middle: int, last: int, level: int
) -> None:
    path = _export_legacy_run(
        tmp_path,
        [("x", 1e17, 0, None), ("x", 1.0, middle, None), ("x", -1e17, last, None)],
    )
    summary = inspect.metrics("run", db=tmp_path)
    assert summary == inspect.metrics(path)
    assert summary["items"][0]["mean"] == 0.0
    for resolution in (level, 13):
        history = inspect.history("run", "x", level=resolution, db=tmp_path)
        assert history == inspect.history(path, "x", level=resolution)
        assert history["items"][0]["mean"] == 0.0


def test_compare_aligns_different_keys_before_limiting() -> None:
    first = str(FIXTURES / "l_gen1_twin.tar")
    second = str(FIXTURES / "f_model_sdk_0_5_0.tar")
    result = inspect.compare([first, second])
    metrics = {m["key"]: m["values"] for m in result["metrics"]["items"]}
    assert metrics["loss"][second] is None
    assert metrics["train_loss"][first] is None
    assert metrics["train_loss"][second]["final"] == 0.032846
    assert result["params"]["items"][0]["values"][first] == {"dropout": 0.1, "seed": 7}
    page = inspect.compare([first, second], limit=1)
    assert page["metrics"]["omitted"] == len(metrics) - 1
    with pytest.raises(ValueError, match="at least two"):
        inspect.compare([first])


def test_inspection_never_initializes_or_changes_the_store(tmp_path: Path) -> None:
    store = tmp_path / "db ? #"
    with pytest.raises(FileNotFoundError):
        inspect.list_experiments(db=store)
    assert not store.exists()
    with ExperimentTracker(f"sqlite://{store}", flush_interval=0) as tracker:
        run = tracker.start_experiment(name="live")
        tracker.log_dynamic("loss", 3, step=0)
        live = {p: p.read_bytes() for p in store.rglob("*") if p.is_file()}
        assert inspect.show(run, db=store)["metrics"]["items"][0]["mean"] == 3
        assert {p: p.read_bytes() for p in store.rglob("*") if p.is_file()} == live
    assert isinstance(tracker.backend, SQLiteBackend)
    tracker.backend.close()
    before = {p: p.read_bytes() for p in store.rglob("*") if p.is_file()}
    assert inspect.show(run, db=store)["status"] == "completed"
    assert inspect.metrics(run, db=store)["items"][0]["final"] == 3
    assert {p: p.read_bytes() for p in store.rglob("*") if p.is_file()} == before
    with pytest.raises(FileNotFoundError):
        inspect.metrics("unknown", db=store)
    assert not (store / "unknown").exists()


def test_unsafe_attachment_names_and_links(
    tracker_with_experiment: tuple[ExperimentTracker, str], tmp_path: Path
) -> None:
    tracker, run = tracker_with_experiment
    store = tmp_path / "experiments"
    tracker.log_attachment("ok", "safe")
    _symlink_dir(store / run / "attachments" / "link", tmp_path)
    for name in ("../meta.db", r"..\meta.db", "/etc/passwd", "link/secret"):
        with pytest.raises(ValueError, match="(?i)attachment"):
            inspect.attachment(run, name, db=store)
        with pytest.raises(ValueError, match="(?i)attachment"):
            inspect.attachment(FIXTURES / "b_premigration.tar", name)


def test_export_reads_attachment_by_listed_alias(
    tracker_with_experiment: tuple[ExperimentTracker, str], tmp_path: Path
) -> None:
    tracker, run = tracker_with_experiment
    store = tmp_path / "experiments"
    root = store / run / "attachments"
    (root / "logs").mkdir()
    _symlink_dir(root / "cache", root / "logs")
    tracker.log_attachment("cache/out.txt", "result")
    tracker.end_experiment()
    path = tmp_path / "run.luml"
    save_experiment(tracker, run, str(path))

    name = inspect.attachments(path)["items"][0]["name"]
    assert name == "cache/out.txt"
    assert inspect.attachment(path, name) == inspect.attachment(run, name, db=store)
    assert inspect.attachment(path, "logs/out.txt")["content"] == "result"


def test_export_rejects_unsafe_recorded_attachment_path(tmp_path: Path) -> None:
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.executescript("""
            CREATE TABLE static_params(key TEXT);
            CREATE TABLE attachments(name TEXT, file_path TEXT);
            INSERT INTO attachments VALUES ('alias', '../outside');
        """)
        database = conn.serialize()
    files = io.BytesIO()
    with tarfile.open(fileobj=files, mode="w") as archive:
        add_bytes_to_tar(archive, "attachments/../outside", b"unreachable")
    path = tmp_path / "unsafe.luml"
    with tarfile.open(path, "w") as archive:
        add_bytes_to_tar(archive, "manifest.json", b'{"artifact_type":"experiment"}')
        add_bytes_to_tar(archive, "exp.db", database)
        add_bytes_to_tar(archive, "attachments.tar", files.getvalue())

    with pytest.raises(ValueError, match="(?i)attachment"):
        inspect.attachment(path, "alias")


def test_missing_or_unreadable_data() -> None:
    source = FIXTURES / "d_sdk_0_5_0.tar"
    with pytest.raises(ValueError, match="metric"):
        inspect.history(source, "absent")
    with pytest.raises(ValueError, match="trace"):
        inspect.trace(source, "absent")
    with pytest.raises(ValueError, match="limit"):
        inspect.metrics(source, limit=-1)
    with pytest.raises((ValueError, sqlite3.DatabaseError), match="experiment"):
        inspect.metrics(FIXTURES / "a_premigration_wal_lost.tar")


def test_legacy_store_is_read_without_migration_and_newer_reader_is_checked(
    tmp_path: Path,
) -> None:
    db = tmp_path / "run" / "exp.db"
    db.parent.mkdir()
    with closing(sqlite3.connect(db)) as conn:
        conn.executescript("""
            CREATE TABLE static_params(key TEXT, value TEXT, value_type TEXT);
            INSERT INTO static_params VALUES ('enabled', 'False', 'bool');
            CREATE TABLE dynamic_metrics(key TEXT, step INTEGER, value REAL);
            INSERT INTO dynamic_metrics VALUES
                ('x', 1, 5), ('x', 2, 1), ('x', 3.5, 200);
        """)
        before = db.read_bytes()
        assert inspect.params("run", db=tmp_path)["items"][0]["value"] is False
        metric = inspect.metrics("run", db=tmp_path)["items"][0]
        assert metric["mean"] == 3
        assert metric["final"] == 1
        assert db.read_bytes() == before
        conn.executescript("""
            CREATE TABLE exp_schema_info(key TEXT, value TEXT);
            INSERT INTO exp_schema_info VALUES ('min_reader_revision', '9999');
        """)
    with pytest.raises(ExperimentReaderTooOldError):
        inspect.metrics("run", db=tmp_path)


def test_empty_lists_and_eval_annotations_stay_with_their_dataset(
    tracker: ExperimentTracker,
    tmp_path: Path,
) -> None:
    db = tmp_path / "experiments"
    run = tracker.start_experiment()
    for read in (
        inspect.params,
        inspect.metrics,
        inspect.traces,
        inspect.attachments,
        inspect.evals,
    ):
        assert read(run, db=db) == {"items": [], "omitted": 0}
    for dataset, value in (("train", True), ("test", False)):
        tracker.log_eval_sample("same", dataset, {"text": "test"})
        tracker.log_eval_annotation(
            dataset, "same", "ok", "feedback", "bool", value, "reviewer"
        )
    tracker.end_experiment()
    assert inspect.evals(run, db=db, dataset="' OR 1=1 --")["items"] == []
    samples = inspect.evals(run, db=db)["items"]
    assert {
        row["dataset_id"]: row["annotations"]["items"][0]["value"] for row in samples
    } == {"train": True, "test": False}


def test_live_commits_cannot_mix_with_an_in_progress_read(
    tracker: ExperimentTracker,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run = tracker.start_experiment()
    tracker.log_static("initial", 1)
    convert = SQLiteBackend._convert_static_param_value

    def write_during_read(value: str, kind: str) -> object:
        tracker.log_static("concurrent", 2)
        return convert(value, kind)

    monkeypatch.setattr(
        SQLiteBackend, "_convert_static_param_value", staticmethod(write_during_read)
    )
    with pytest.raises(sqlite3.OperationalError, match="changed"):
        inspect.params(run, db=tmp_path / "experiments")
