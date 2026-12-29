import io
import json
import tarfile
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from fnnx.extras.builder import PyfuncBuilder
from luml.experiments.tracker import ExperimentTracker
from luml.integrations.sklearn.packaging._template import SKlearnPyFunc
from lumlflow.handlers.models import ModelsHandler
from lumlflow.infra.exceptions import NotFound
from lumlflow.schemas.models import UpdateModel
from lumlflow.service import AppService


@pytest.fixture
def tracker(tmp_path: Path) -> ExperimentTracker:
    return ExperimentTracker(f"sqlite://{tmp_path / 'experiments'}")


@pytest.fixture
def handler(tracker: ExperimentTracker) -> ModelsHandler:
    return ModelsHandler(tracker=tracker)


@pytest.fixture
def seeded(
    tmp_path: Path, tracker: ExperimentTracker, handler: ModelsHandler
) -> tuple[ModelsHandler, str, str]:
    exp_id = tracker.start_experiment(name="test-exp")
    model_file = tmp_path / "model.luml"
    model_file.write_bytes(b"fake-model-data")
    model, _ = tracker.backend.log_model(
        exp_id, str(model_file), name="m1", tags=["v1"]
    )
    return handler, exp_id, model.id


@pytest.fixture
def seed_with_card(
    tmp_path: Path, tracker: ExperimentTracker, handler: ModelsHandler
) -> tuple[ModelsHandler, str, bytes]:
    exp_id = tracker.start_experiment(name="card-exp")

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zf.writestr("index.html", b"<html>model card</html>")
    zip_data = zip_buf.getvalue()

    luml_file = tmp_path / "model.luml"
    with tarfile.open(luml_file, "w") as tar:
        info = tarfile.TarInfo(name="meta_artifacts/model_card.zip")
        info.size = len(zip_data)
        tar.addfile(info, io.BytesIO(zip_data))

    model, _ = tracker.backend.log_model(exp_id, str(luml_file), name="card-model")
    return handler, model.id, zip_data


class TestListModels:
    def test_empty(self, tracker: ExperimentTracker, handler: ModelsHandler) -> None:
        exp_id = tracker.start_experiment(name="empty")
        result = handler.list_experiment_models(exp_id)
        assert result == []

    def test_with_data(self, seeded: tuple[ModelsHandler, str, str]) -> None:
        handler, exp_id, _ = seeded
        result = handler.list_experiment_models(exp_id)
        assert len(result) == 1
        assert result[0].name == "m1"


class TestUpdateModel:
    def test_update_name(self, seeded: tuple[ModelsHandler, str, str]) -> None:
        handler, _, model_id = seeded
        updated = handler.update_model(model_id, UpdateModel(name="new-name"))
        assert updated.name == "new-name"

    def test_update_tags(self, seeded: tuple[ModelsHandler, str, str]) -> None:
        handler, _, model_id = seeded
        updated = handler.update_model(model_id, UpdateModel(tags=["a", "b"]))
        assert updated.tags == ["a", "b"]

    def test_not_found(self, handler: ModelsHandler) -> None:
        with pytest.raises(NotFound):
            handler.update_model("nonexistent", UpdateModel(name="x"))


class TestGetModel:
    def test_success(self, seeded: tuple[ModelsHandler, str, str]) -> None:
        handler, _, model_id = seeded
        model = handler.get_model(model_id)
        assert model.id == model_id
        assert model.name == "m1"

    def test_not_found(self, handler: ModelsHandler) -> None:
        with pytest.raises(NotFound):
            handler.get_model("nonexistent")


class TestGetModelCard:
    def test_success(self, seed_with_card: tuple[ModelsHandler, str, bytes]) -> None:
        handler, model_id, zip_data = seed_with_card
        assert handler.get_model_card(model_id) == zip_data

    def test_not_found(self, handler: ModelsHandler) -> None:
        with pytest.raises(NotFound):
            handler.get_model_card("nonexistent")


GRAPH = {
    "nodes": [{"id": "x", "type": "input"}, {"id": "fc", "type": "Linear"}],
    "edges": [{"from": "x", "to": "fc", "shape": [1, 2]}],
}
SUMMARY = {
    "layers": [
        {
            "name": "fc.bias",
            "shape": [1],
            "parameters": 1,
            "mean": 0.5,
            "std": 0,
            "min": 0.5,
            "max": 0.5,
            "counts": [1],
        }
    ]
}


def _log_package(
    tracker: ExperimentTracker, folder: Path, previews: dict[str, object]
) -> tuple[str, Path]:
    path = folder / "net.luml"
    PyfuncBuilder(SKlearnPyFunc, model_name="Net").save(str(path))
    entries = [
        {
            "id": key,
            "producer": "luml.ai",
            "producer_version": "1",
            "producer_tags": [f"luml.ai::{key}:v1"],
            "payload": {},
        }
        for key in previews
    ]
    members = {"meta-extra.json": entries} | {
        f"meta_artifacts/{key}/{key}.json": value for key, value in previews.items()
    }
    with tarfile.open(path, "a") as tar:
        for name, value in members.items():
            data = json.dumps(value).encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    exp_id = tracker.start_experiment(name="graph-exp")
    model, stored = tracker.backend.log_model(exp_id, str(path))
    return model.id, Path(stored).resolve()


class TestModelGraph:
    def test_with_graph(
        self, tmp_path: Path, tracker: ExperimentTracker, handler: ModelsHandler
    ) -> None:
        previews = {"model_graph": GRAPH, "weights_summary": SUMMARY}
        model_id, stored = _log_package(tracker, tmp_path, previews)
        model = handler.get_model(model_id)
        assert model.has_graph
        assert model.file_path == str(stored)
        assert handler.get_model_graph(model_id) == previews

    def test_graph_without_weights(
        self, tmp_path: Path, tracker: ExperimentTracker, handler: ModelsHandler
    ) -> None:
        model_id, _ = _log_package(tracker, tmp_path, {"model_graph": GRAPH})
        assert handler.get_model_graph(model_id) == {
            "model_graph": GRAPH,
            "weights_summary": None,
        }

    def test_without_graph(
        self, tmp_path: Path, tracker: ExperimentTracker, handler: ModelsHandler
    ) -> None:
        model_id, stored = _log_package(tracker, tmp_path, {"weights_summary": SUMMARY})
        model = handler.get_model(model_id)
        assert not model.has_graph
        assert model.file_path == str(stored)
        with pytest.raises(NotFound, match="no graph"):
            handler.get_model_graph(model_id)

    def test_missing_file(
        self, tmp_path: Path, tracker: ExperimentTracker, handler: ModelsHandler
    ) -> None:
        model_id, stored = _log_package(tracker, tmp_path, {"model_graph": GRAPH})
        stored.unlink()
        model = handler.get_model(model_id)
        assert (model.has_graph, model.file_path) == (False, None)
        with pytest.raises(NotFound, match="Cannot read"):
            handler.get_model_graph(model_id)

    def test_unreadable_file(self, seeded: tuple[ModelsHandler, str, str]) -> None:
        handler, _, model_id = seeded
        model = handler.get_model(model_id)
        assert (model.has_graph, model.file_path) == (False, None)

    def test_store_the_file_viewer_refuses(self, tmp_path: Path) -> None:
        tracker = ExperimentTracker(f"sqlite://{tmp_path / 'net.flow' / 'store'}")
        model_id, _ = _log_package(tracker, tmp_path, {"model_graph": GRAPH})
        model = ModelsHandler(tracker=tracker).get_model(model_id)
        assert (model.has_graph, model.file_path) == (True, None)

    def test_unknown_model(self, handler: ModelsHandler) -> None:
        with pytest.raises(NotFound):
            handler.get_model_graph("nonexistent")

    def test_routes(
        self,
        tmp_path: Path,
        tracker: ExperimentTracker,
        handler: ModelsHandler,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr("lumlflow.api.models.models_handler", handler)
        model_id, stored = _log_package(tracker, tmp_path, {"model_graph": GRAPH})
        app = AppService()
        client = TestClient(
            app, headers={"Authorization": f"Bearer {app.state.session_token}"}
        )
        url = f"/api/models/{model_id}"
        details = client.get(url).json()
        assert (details["has_graph"], details["file_path"]) == (True, str(stored))
        assert client.get(f"{url}/graph").json()["model_graph"] == GRAPH
        assert client.get("/api/models/nonexistent/graph").status_code == 404


class TestDeleteModel:
    def test_delete(self, seeded: tuple[ModelsHandler, str, str]) -> None:
        handler, exp_id, model_id = seeded
        handler.delete_model(model_id)
        assert handler.list_experiment_models(exp_id) == []

    def test_not_found(self, handler: ModelsHandler) -> None:
        with pytest.raises(NotFound):
            handler.delete_model("nonexistent")
