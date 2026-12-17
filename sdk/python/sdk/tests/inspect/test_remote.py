import json
import sqlite3
import sys
import tarfile
from contextlib import closing
from pathlib import Path
from typing import Any

import httpx2
import pytest
from luml_api import LumlClient
from tests.experiments.metric_helpers import LEGACY_INSERT

from luml import inspect, save_experiment, save_tabular_dataset
from luml.artifacts._helpers import add_bytes_to_tar
from luml.artifacts.model import ModelReference
from luml.artifacts.skill import pack_skill
from luml.experiments.backends.migration_runner import ExperimentMigrationRunner
from luml.experiments.tracker import ExperimentTracker
from luml.inspect.__main__ import main
from luml.utils.tar import generate_index

FIXTURES = Path(__file__).parents[1] / "fixtures" / "experiment_snapshots"
ORG = "0199c337-09f2-7af1-af5e-83fd7a5b51a0"
ORBIT = "0199c337-09f3-753e-9def-b27745e69be6"
COLLECTION = "0199c337-09f4-7a01-9f5f-5f68db62cf70"
ID = "0199c337-09f4-7a01-9f5f-5f68a562cf70"
ROOT = f"luml://{ORG}/{ORBIT}/{COLLECTION}"
URI = f"{ROOT}/{ID}"
PREFIX = f"/v1/organizations/{ORG}/orbits/{ORBIT}"
DETAIL = f"{PREFIX}/collections/{COLLECTION}/artifacts/{ID}"
TRACE_ID = "0af7651916cd43dd8448eb211c80319c"


class Platform:
    def __init__(self) -> None:
        self.token: str = "test-key"
        self.data: bytes = b""
        self.index: dict[str, tuple[int, int]] = {}
        self.record: dict[str, Any] = {}
        self.ranges: list[tuple[int, int]] = []
        self.paths: list[str] = []
        self.status: int = 206

    def publish(self, path: Path) -> None:
        self.data = path.read_bytes()
        with tarfile.open(path) as archive:
            self.index = generate_index(archive)
        start, length = self.index["manifest.json"]
        manifest = json.loads(self.data[start : start + length])
        self.record = {
            "id": ID,
            "name": "published",
            "collection_id": COLLECTION,
            "file_name": path.name,
            "manifest": manifest,
            "file_index": dict(reversed(self.index.items())),
            "type": manifest.get("artifact_type", "model"),
            "extra_values": {},
            "tags": ["test", "latest"],
            "file_hash": "hash",
            "bucket_location": "location",
            "unique_identifier": "unique",
            "status": "uploaded",
            "created_at": "2026-01-01",
            "size": len(self.data),
        }
        self.ranges.clear()
        self.paths.clear()

    def respond(self, request: httpx2.Request) -> httpx2.Response:
        assert request.method == "GET"
        if request.url.host == "bucket.test":
            assert "authorization" not in request.headers
            span = request.headers["range"].removeprefix("bytes=")
            start, end = map(int, span.split("-"))
            self.ranges.append((start, end - start + 1))
            return httpx2.Response(
                self.status,
                content=self.data[start : end + 1],
                headers={"Content-Range": f"bytes {span}/{self.record['size']}"},
            )
        assert request.url.host == "platform.test"
        assert request.headers["authorization"] == f"Bearer {self.token}"
        path = request.url.path
        self.paths.append(path)
        if path == DETAIL:
            return httpx2.Response(200, json=self.record)
        if path == DETAIL + "/download-url":
            return httpx2.Response(
                200, json={"url": "https://bucket.test/artifact?private"}
            )
        if path == PREFIX + "/artifacts":
            assert request.url.params["collection_ids"] == COLLECTION
            offset = int(request.url.params.get("cursor", "0"))
            return httpx2.Response(
                200,
                json={
                    "items": [
                        dict(
                            self.record,
                            name=f"model-{offset}",
                            manifest={},
                            file_index={},
                        )
                    ],
                    "cursor": str(offset + 1) if offset < 2 else None,
                },
            )
        if path == f"{PREFIX}/artifacts/{ID}/lineage":
            nodes = [
                {
                    "id": key,
                    "artifact_id": key,
                    "type": "model",
                    "name": key,
                    "collection_name": "models",
                    "x": None,
                    "y": None,
                    "is_deleted": False,
                    "data": None,
                }
                for key in ("first", ID, "last")
            ]
            edges = [
                {
                    "id": key,
                    "source": source,
                    "target": target,
                    "created_by_user": "author",
                    "created_via": "api",
                    "created_at": "2026",
                }
                for key, source, target in [("1", "first", ID), ("2", ID, "last")]
            ]
            return httpx2.Response(
                200,
                json={
                    "nodes": nodes,
                    "edges": edges,
                    "depth": None,
                    "focal_artifact_id": ID,
                    "truncated": True,
                },
            )
        pytest.fail(f"Unexpected platform request {path}")


@pytest.fixture
def platform(monkeypatch: pytest.MonkeyPatch) -> Platform:
    service = Platform()

    def serve(
        transport: httpx2.HTTPTransport, request: httpx2.Request
    ) -> httpx2.Response:
        return service.respond(request)

    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", serve)
    monkeypatch.setenv("LUML_BASE_URL", "https://platform.test")
    monkeypatch.setenv("LUML_API_KEY", service.token)
    monkeypatch.delenv("LUML_WORK_TOKEN", raising=False)
    return service


def test_twenty_gigabyte_experiment_reads_only_metric_pages(platform: Platform) -> None:
    path = FIXTURES / "p_gen2_rev4_sdk_0_6_0.tar"
    platform.publish(path)
    platform.record["size"] = 20 * 1024**3
    platform.record["file_index"]["attachments.tar"] = (
        len(platform.data),
        19 * 1024**3,
    )
    start, length = platform.index["exp.db"]
    assert inspect.metrics(URI) == inspect.metrics(path)
    assert 0 < sum(n for _, n in platform.ranges) < min(length, 3 * 1024**2)
    assert all(start <= pos < pos + n <= start + length for pos, n in platform.ranges)
    assert platform.paths == [DETAIL, DETAIL + "/download-url"]


@pytest.mark.parametrize(
    ("revision", "keys", "steps", "limit"), [(4, 256, 160, 20), (2, 32, 1280, 1)]
)
def test_metric_summary_transfer_is_bounded_for_wide_experiments(
    platform: Platform, tmp_path: Path, revision: int, keys: int, steps: int, limit: int
) -> None:
    path = tmp_path / "wide.tar"
    with closing(sqlite3.connect(":memory:")) as conn:
        conn.execute("PRAGMA page_size = 4096")
        runner = ExperimentMigrationRunner(conn)
        runner.migrate(target_version=2)
        conn.executemany(
            LEGACY_INSERT,
            (
                (f"metric-{key:03}", key + step + 0.5, step, None)
                for key in reversed(range(keys))
                for step in range(steps)
            ),
        )
        conn.commit()
        runner.migrate(target_version=revision)
        if revision == 2:
            conn.execute(LEGACY_INSERT, ("ignored", 0.5, 1.5, None))
        else:
            conn.execute("INSERT INTO metric_keys (key) VALUES ('empty')")
        conn.commit()
        with tarfile.open(path, "w") as archive:
            add_bytes_to_tar(
                archive, "manifest.json", b'{"artifact_type":"experiment"}'
            )
            add_bytes_to_tar(archive, "exp.db", conn.serialize())
    platform.publish(path)
    result = inspect.metrics(URI, limit=limit)
    assert result["omitted"] == keys - limit
    assert [(row["key"], row["final"]) for row in result["items"]] == [
        (f"metric-{key:03}", key + steps - 0.5) for key in range(limit)
    ]
    assert sum(size for _, size in platform.ranges) < 512 * 1024


@pytest.mark.parametrize(
    "filename",
    [
        "a_premigration_legacy_indexes.tar",
        "d_sdk_0_5_0.tar",
        "g_raw_sdk_0_5_0.tar",
        "j_gen2_model_sdk_0_6_0.tar",
    ],
)
def test_released_snapshots_and_models(platform: Platform, filename: str) -> None:
    path = FIXTURES / filename
    platform.publish(path)
    member = next(
        name for name in platform.index if name.endswith(("exp.db", "exp.db.zip"))
    )
    assert inspect.metrics(URI) == inspect.metrics(path)
    if member.endswith(".zip"):
        assert platform.ranges == [platform.index[member]]
    assert inspect.traces(URI) == inspect.traces(path)
    assert inspect.trace(URI, TRACE_ID) == inspect.trace(path, TRACE_ID)
    assert inspect.params(URI) == inspect.params(path)
    assert inspect.history(URI, "val_accuracy") == inspect.history(path, "val_accuracy")
    assert inspect.evals(URI, dataset="qa_set", limit=1) == inspect.evals(
        path, dataset="qa_set", limit=1
    )
    assert inspect.attachments(URI) == inspect.attachments(path)
    platform.ranges.clear()
    assert inspect.attachment(URI, "notes.txt") == inspect.attachment(path, "notes.txt")
    tar = next(name for name in platform.index if name.endswith("attachments.tar"))
    assert platform.index[tar] not in platform.ranges
    if filename != "a_premigration_legacy_indexes.tar":
        assert len(platform.ranges) == 2


def test_live_export_and_platform_agree(
    tracker: ExperimentTracker, tmp_path: Path, platform: Platform
) -> None:
    run = tracker.start_experiment(name="trial")
    tracker.log_static("config", {"depth": 3})
    tracker.log_dynamic("loss", 4.0, step=-1)
    tracker.log_dynamic("loss", 1.0, step=10)
    tracker.log_span("abc", "span", "predict", 2, 8, status_code=1)
    tracker.log_eval_sample("e", "test", {"x": 1}, scores={"score": 0.9})
    tracker.log_attachment("logs/test.txt", "hello")
    tracker.end_experiment()
    path = tmp_path / "run.tar"
    save_experiment(tracker, run, str(path))
    platform.publish(path)
    db = tmp_path / "experiments"
    for read in (
        inspect.params,
        inspect.metrics,
        inspect.traces,
        inspect.evals,
        inspect.attachments,
    ):
        assert read(run, db=db) == read(path) == read(URI)
    assert inspect.history(run, "loss", db=db) == inspect.history(URI, "loss")
    assert inspect.attachment(URI, "logs/test.txt")["content"] == "hello"
    comparison = inspect.compare([run, path, URI], db=db)
    assert comparison["params"]["items"][0]["values"] == {
        key: {"depth": 3} for key in (run, str(path), URI)
    }
    assert comparison["metrics"]["items"][0]["values"][URI]["final"] == 1


def test_remote_metadata_requires_no_bucket_and_respects_tar_order(
    platform: Platform,
) -> None:
    path = FIXTURES / "j_gen2_model_sdk_0_6_0.tar"
    platform.publish(path)
    assert inspect.manifest(URI) == inspect.manifest(path)
    assert inspect.members(URI) == inspect.members(path)
    summary = inspect.show(URI, limit=1)
    assert summary["kind"] == "model"
    assert summary["size"] == path.stat().st_size
    assert summary["name"] == "published"
    assert summary["tags"] == {"items": ["test"], "omitted": 1}
    assert platform.paths == [DETAIL] * 3
    assert inspect.metadata(URI) == inspect.metadata(path)


def test_reuse_open_api_reference(platform: Platform) -> None:
    path = FIXTURES / "j_gen2_model_sdk_0_6_0.tar"
    platform.publish(path)
    platform.token = "work_test"
    with (
        LumlClient(api_key=platform.token, organization=ORG, orbit=ORBIT) as client,
        client.artifacts.open_remote(ID, collection_id=COLLECTION) as remote,
    ):
        assert inspect.metrics(remote) == inspect.metrics(path)
        assert inspect.traces(remote) == inspect.traces(path)
        assert inspect.attachment(remote, "notes.txt") == inspect.attachment(
            path, "notes.txt"
        )
        comparison = inspect.compare([remote, path])
        values = comparison["metrics"]["items"][0]["values"]
        assert values[ID] == values[str(path)]
    assert platform.paths == [DETAIL, DETAIL + "/download-url"]


@pytest.mark.parametrize("entry", [[-1, 1], [1, 10**12], [True, 1], [2], None])
def test_bad_attachment_offsets_never_read_another_member(
    platform: Platform, entry: list[int] | None
) -> None:
    platform.publish(FIXTURES / "i_gen2_sdk_0_6_0.tar")
    data = json.dumps({"attachments/notes.txt": entry}).encode()
    start, size = platform.index["attachments.index.json"]
    platform.data = (
        platform.data[:start] + data.ljust(size) + platform.data[start + size :]
    )
    with pytest.raises(ValueError, match="range"):
        inspect.attachment(URI, "notes.txt")
    assert platform.ranges == [(start, size)]


def test_unindexed_and_missing_attachments(platform: Platform) -> None:
    path = FIXTURES / "i_gen2_sdk_0_6_0.tar"
    platform.publish(path)
    del platform.record["file_index"]["attachments.index.json"]
    assert inspect.attachment(URI, "notes.txt") == inspect.attachment(path, "notes.txt")
    assert platform.index["attachments.tar"] not in platform.ranges
    del platform.record["file_index"]["attachments.tar"]
    with pytest.raises(ValueError, match="not found"):
        inspect.attachment(URI, "notes.txt")


def test_card_skill_and_dataset_fetch_only_selected_members(
    platform: Platform, tmp_path: Path
) -> None:
    path = tmp_path / "model.tar"
    with tarfile.open(path, "w") as archive:
        add_bytes_to_tar(archive, "manifest.json", b'{"variant":"pyfunc"}')
    ModelReference(str(path)).add_model_card("<p>Test</p>")
    platform.publish(path)
    assert inspect.card(URI) == inspect.card(path)
    card = next(k for k in platform.index if k.endswith("card.zip"))
    assert platform.ranges == [platform.index[card]]

    folder = tmp_path / "src"
    folder.mkdir()
    (folder / "SKILL.md").write_text("---\nname: read\ndescription: Check rows\n---\n")
    (folder / "data").write_bytes(b"\xff")
    skill = pack_skill(folder, tmp_path / "reader.luml")
    platform.publish(Path(skill.path))
    assert inspect.files(URI) == inspect.files(skill)
    with pytest.raises(ValueError, match="path"):
        inspect.file(URI, "../manifest.json")
    assert inspect.file(URI, "data") == inspect.file(skill, "data")
    assert platform.ranges == [platform.index["skill/data"]]

    csv = tmp_path / "input.csv"
    csv.write_text("x\n1\n2\n")
    dataset = save_tabular_dataset(
        {"train": csv, "test": csv},
        file_format="csv",
        description="two rows",
        output_path=str(tmp_path / "data.tar"),
    )
    platform.publish(Path(dataset.path))
    chunk = "data/default/test/chunk_000.csv"
    assert inspect.show(URI)["description"] == "two rows"
    assert inspect.preview(URI, chunk, limit=1) == inspect.preview(
        dataset, chunk, limit=1
    )
    assert platform.ranges == [platform.index[chunk]]


def test_default_preview_uses_archive_order_when_platform_reorders_splits(
    platform: Platform, tmp_path: Path
) -> None:
    train = tmp_path / "train.csv"
    train.write_text("x\ntraining\n")
    test = tmp_path / "test.csv"
    test.write_text("x\ntesting\n")
    dataset = save_tabular_dataset(
        {"train": train, "test": test},
        file_format="csv",
        output_path=str(tmp_path / "data.tar"),
    )
    platform.publish(Path(dataset.path))
    splits = platform.record["manifest"]["payload"]["subsets"]["default"]["splits"]
    splits["train"] = splits.pop("train")
    expected = {"items": [{"x": "training"}], "omitted": 0}
    assert inspect.preview(URI) == inspect.preview(dataset) == expected
    assert platform.ranges == [platform.index["data/default/train/chunk_000.csv"]]


def test_scoped_work_session_and_cli(
    platform: Platform,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    platform.publish(FIXTURES / "i_gen2_sdk_0_6_0.tar")
    platform.token = "work_test"
    monkeypatch.setenv("LUML_WORK_TOKEN", platform.token)
    assert main(["artifacts", ROOT, "--limit", "1", "--json"]) == 0
    listing = json.loads(capsys.readouterr().out)
    assert listing == inspect.list_artifacts(ROOT, limit=1)
    assert listing["omitted"] == 2
    assert listing["items"][0]["name"] == "model-0"
    assert main(["lineage", URI, "--limit", "1", "--json"]) == 0
    graph = json.loads(capsys.readouterr().out)
    assert graph == inspect.lineage(URI, limit=1)
    assert graph["truncated"] is True
    assert graph["nodes"]["omitted"] == 2
    assert graph["edges"]["omitted"] == 1
    assert graph["edges"]["items"][0]["target"] == ID
    assert not platform.ranges
    assert main(["metrics", URI, "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == inspect.metrics(URI)
    assert main(["artifacts", ROOT, "--limit", "2"]) == 0
    assert "1 omitted" in capsys.readouterr().out


def test_rejected_range_and_missing_dependency_have_short_errors(
    platform: Platform,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    platform.publish(FIXTURES / "i_gen2_sdk_0_6_0.tar")
    platform.status = 200
    assert main(["metrics", URI]) == 1
    error = capsys.readouterr()
    assert not error.out
    assert "range" in error.err
    assert "private" not in error.err
    assert "Traceback" not in error.err
    assert len(platform.ranges) == 1
    monkeypatch.delitem(sys.modules, "luml.inspect._vfs", raising=False)
    monkeypatch.setitem(sys.modules, "apsw", None)
    with pytest.raises(ImportError, match=r"luml-sdk\[inspect\]"):
        inspect.metrics(URI)
    assert inspect.metrics(FIXTURES / "i_gen2_sdk_0_6_0.tar")["items"]


def test_invalid_work_token_does_not_fall_back_to_api_key(
    platform: Platform,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("LUML_WORK_TOKEN", "invalid-secret")
    assert main(["metrics", URI]) == 1
    error = capsys.readouterr().err
    assert "LUML_WORK_TOKEN" in error
    assert "invalid-secret" not in error
    monkeypatch.delenv("LUML_WORK_TOKEN")
    monkeypatch.delenv("LUML_API_KEY")
    assert main(["metrics", URI]) == 1
    assert "LUML_API_KEY" in capsys.readouterr().err
    assert not platform.paths


def test_denied_work_request_is_not_retried_with_api_key(
    platform: Platform,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def deny(request: httpx2.Request) -> httpx2.Response:
        assert request.headers["authorization"] == "Bearer work_test"
        platform.paths.append(request.url.path)
        return httpx2.Response(403, json={"detail": "private"})

    monkeypatch.setattr(platform, "respond", deny)
    monkeypatch.setenv("LUML_WORK_TOKEN", "work_test")
    assert main(["metrics", URI]) == 1
    error = capsys.readouterr()
    assert not error.out
    assert "403" in error.err
    assert "private" not in error.err
    assert platform.paths == [DETAIL]


@pytest.mark.parametrize(
    "uri", [ROOT, URI + "/../other", URI + "?key=x", "luml://wrong"]
)
def test_invalid_remote_uris_are_rejected_before_io(
    platform: Platform, uri: str
) -> None:
    with pytest.raises(ValueError, match="luml://"):
        inspect.metrics(uri)
    assert not platform.paths
