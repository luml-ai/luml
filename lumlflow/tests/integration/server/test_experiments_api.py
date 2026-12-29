from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from luml.experiments import EvalMedia
from luml.experiments.tracker import ExperimentTracker
from lumlflow.service import AppService


@pytest.fixture()
def tracker(tmp_path: Path) -> ExperimentTracker:
    return ExperimentTracker(f"sqlite://{tmp_path / 'experiments'}")


@pytest.fixture()
def client(tracker: ExperimentTracker) -> TestClient:
    init_patch = "lumlflow.api.experiments.ExperimentsHandler.__init__"
    with patch(init_patch, lambda self: None):
        app = AppService()

    from lumlflow.api.experiment_groups import groups_handler
    from lumlflow.api.experiments import experiments_handler
    from lumlflow.api.experiments_evals import experiments_handler as evals_handler

    evals_handler.tracker = tracker
    experiments_handler.tracker = tracker
    groups_handler.tracker = tracker
    return TestClient(
        app, headers={"Authorization": f"Bearer {app.state.session_token}"}
    )


def test_eval_media_in_list_details_export_and_comparison(
    tracker: ExperimentTracker, client: TestClient
) -> None:
    experiments = {}
    for content in (b"first", b"second"):
        exp = tracker.start_experiment()
        tracker.log_eval_sample(
            "sample",
            "speech",
            {"path": "voice.wav"},
            outputs={"voice": EvalMedia("audio", content)},
        )
        tracker.end_experiment()
        experiments[exp] = content
        base = f"/api/experiments/{exp}/evals"
        (row,) = client.get(base).json()["items"]
        assert row["inputs"] == {"path": "voice.wav"}
        assert client.get(base + "/sample").json()["outputs"] == row["outputs"]
        assert client.get(base + "/all").json()[0]["outputs"] == row["outputs"]
    response = client.get(
        "/api/experiments/evals/compare", params={"experiment_ids": list(experiments)}
    )
    rows = response.json()["items"]
    assert {row["experiment_id"] for row in rows} == set(experiments)
    for row in rows:
        exp = row["experiment_id"]
        media = row["outputs"]["voice"]["_media"]
        assert media["kind"] == "audio"
        assert media["size"] == len(experiments[exp])
        file = client.get(
            f"/api/experiments/{exp}/attachments/content",
            params={"file_path": media["file_path"]},
        )
        assert file.content == experiments[exp]


def test_lumlflow_metadata_is_served_on_experiment_payloads(
    tracker: ExperimentTracker, client: TestClient
) -> None:
    group = tracker.create_group("churn")
    experiment_id = tracker.start_experiment(name="evaluate", group=group.name)
    identity = {
        "flow": "churn",
        "flow_id": "flow-1",
        "path": "/workspace/churn.flow",
        "slug": "evaluate",
        "uid": "cell-1",
        "lane": "main",
        "version_id": "version-1",
        "run_id": "run-1",
    }
    tracker.set_experiment_metadata(experiment_id, {"lumlflow": identity})

    list_response = client.get(
        "/api/groups/experiments", params={"group_ids": group.id}
    )
    detail_response = client.get(f"/api/experiments/{experiment_id}")

    assert list_response.status_code == 200
    assert list_response.json()["items"][0]["metadata"] == {"lumlflow": identity}
    assert detail_response.status_code == 200
    assert detail_response.json()["metadata"] == {"lumlflow": identity}


def test_group_and_experiment_layouts_are_independent(
    tracker: ExperimentTracker, client: TestClient
) -> None:
    group = tracker.create_group("tts")
    first = tracker.start_experiment(name="first", group=group.name)
    second = tracker.start_experiment(name="second", group=group.name)
    shared = f"/api/groups/{group.id}/layout"
    own = f"/api/experiments/{first}/layout"
    other = f"/api/experiments/{second}/layout"
    identity = {"group_id": group.id, "group_name": group.name}
    layout = {"pinned": ["train/loss"], "hidden": ["system/disk"]}

    assert client.get(own).json() == {**identity, "layout": None, "group_layout": None}
    assert client.put(shared, json={"layout": layout}).status_code == 204
    assert client.get(shared).json() == {**identity, "group_layout": layout}
    assert client.get(own).json()["group_layout"] == layout

    assert client.put(own, json={"layout": layout}).status_code == 204
    changed = {"wide": ["val/loss"]}
    assert client.put(shared, json={"layout": changed}).status_code == 204
    assert client.get(own).json() == {
        **identity,
        "layout": layout,
        "group_layout": changed,
    }
    assert client.get(other).json() == {
        **identity,
        "layout": None,
        "group_layout": changed,
    }

    # Reset keeps the override. Removing it follows the group again.
    assert client.put(own, json={"layout": {}}).status_code == 204
    assert client.get(own).json()["layout"] == {}
    assert client.put(own, json={"layout": None}).status_code == 204
    assert client.get(own).json() == client.get(other).json()
    assert client.put(shared, json={"layout": None}).status_code == 204
    assert client.get(own).json()["group_layout"] is None


@pytest.mark.parametrize("resource", ["experiments", "groups"])
def test_layout_rejects_missing_records_and_invalid_payloads(
    client: TestClient, resource: str
) -> None:
    url = f"/api/{resource}/missing/layout"
    assert client.get(url).status_code == 404
    assert client.put(url, json={"layout": None}).status_code == 404
    assert client.put(url, json={"layout": {"pinned": "x"}}).status_code == 422
    assert client.put(url, json={}).status_code == 422


class TestMetricKeyWithSlash:
    def test_metric_key_with_slash(
        self, tracker: ExperimentTracker, client: TestClient
    ) -> None:
        exp_id = tracker.start_experiment(name="test")
        tracker.log_dynamic("train/loss", 0.5, step=1, experiment_id=exp_id)
        tracker.log_dynamic("train/loss", 0.3, step=2, experiment_id=exp_id)
        tracker.end_experiment(exp_id)

        response = client.get(f"/api/experiments/{exp_id}/metrics/train%2Floss")
        assert response.status_code == 200
        data = response.json()
        assert data["key"] == "train/loss"
        assert len(data["history"]) == 2

    def test_metric_key_with_multiple_slashes(
        self, tracker: ExperimentTracker, client: TestClient
    ) -> None:
        exp_id = tracker.start_experiment(name="test")
        tracker.log_dynamic("a/b/c/loss", 0.5, step=1, experiment_id=exp_id)
        tracker.end_experiment(exp_id)

        response = client.get(f"/api/experiments/{exp_id}/metrics/a%2Fb%2Fc%2Floss")
        assert response.status_code == 200
        data = response.json()
        assert data["key"] == "a/b/c/loss"

    def test_metric_key_without_slash(
        self, tracker: ExperimentTracker, client: TestClient
    ) -> None:
        exp_id = tracker.start_experiment(name="test")
        tracker.log_dynamic("accuracy", 0.9, step=1, experiment_id=exp_id)
        tracker.end_experiment(exp_id)

        response = client.get(f"/api/experiments/{exp_id}/metrics/accuracy")
        assert response.status_code == 200
        data = response.json()
        assert data["key"] == "accuracy"


def test_compare_evals_by_first_model_score(
    tracker: ExperimentTracker, client: TestClient
) -> None:
    from lumlflow.api.experiments_evals import experiments_handler

    experiments_handler.tracker = tracker
    models: list[str] = []
    for model, values in [("first", [1, 2]), ("other", [9, 0])]:
        models.append(tracker.start_experiment(name=model))
        for key, value in zip(["a", "b"], values, strict=True):
            tracker.log_eval_sample(
                eval_id=key, dataset_id="ds", inputs={}, scores={"accuracy": value}
            )
    response = client.get(
        "/api/experiments/evals/compare",
        params={
            "experiment_ids": models,
            "dataset_id": "ds",
            "score": "accuracy",
            "order": "desc",
            "limit": 1,
        },
    )
    assert response.status_code == 200
    assert [row["id"] for row in response.json()["items"]] == ["b", "b"]
    assert response.json()["cursor"] == "b"
