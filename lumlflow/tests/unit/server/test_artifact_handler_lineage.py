from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx2
import pytest
from luml.experiments.backends.data_types import Model as DbModel
from luml.experiments.tracker import ExperimentTracker
from luml_api._exceptions import NotFoundError
from lumlflow.handlers.luml.artifacts import ArtifactHandler
from lumlflow.infra.progress_store import ProgressStore
from lumlflow.schemas.luml import (
    ArtifactIn,
    UploadArtifactForm,
    UploadModelForm,
    UploadType,
)


@pytest.fixture
def tracker(tmp_path: Path) -> ExperimentTracker:
    return ExperimentTracker(f"sqlite://{tmp_path / 'experiments'}")


@pytest.fixture
def handler(tracker: ExperimentTracker) -> ArtifactHandler:
    artifact_handler = ArtifactHandler(progress_store=ProgressStore())
    artifact_handler.tracker = tracker
    return artifact_handler


@pytest.fixture(params=["current", "legacy"])
def sdk(
    request: pytest.FixtureRequest,
    tracker: ExperimentTracker,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if request.param == "legacy":
        delete = tracker.delete_remote_artifact

        def legacy_delete(local_type: str, local_id: str, orbit_id: str) -> None:
            delete(local_type, local_id, orbit_id)

        monkeypatch.setattr(tracker, "delete_remote_artifact", legacy_delete)
        monkeypatch.setattr(
            "lumlflow.handlers.luml.artifacts._CONDITIONAL_REMOTE_DELETE", False
        )


def _seed_experiment(
    tracker: ExperimentTracker, tmp_path: Path, model_names: list[str]
) -> tuple[str, list[DbModel]]:
    tracker.create_group("group")
    experiment_id = tracker.start_experiment(name="experiment", group="group")
    models = []
    for name in model_names:
        source = tmp_path / f"{name}.luml"
        source.write_bytes(name.encode())
        model, _ = tracker.backend.log_model(experiment_id, str(source), name=name)
        models.append(model)
    return experiment_id, models


def _artifact_form(
    experiment_id: str,
    upload_type: UploadType,
    *,
    orbit_id: str = "orbit-1",
) -> UploadArtifactForm:
    return UploadArtifactForm(
        upload_type=upload_type,
        experiment_id=experiment_id,
        organization_id="organization-1",
        orbit_id=orbit_id,
        collection_id="collection-1",
        artifact=ArtifactIn(),
    )


def _model_form(
    experiment_id: str, model_id: str, *, orbit_id: str = "orbit-1"
) -> UploadModelForm:
    return UploadModelForm(
        model_id=model_id,
        experiment_id=experiment_id,
        organization_id="organization-1",
        orbit_id=orbit_id,
        collection_id="collection-1",
        artifact=ArtifactIn(),
    )


def _uploaded_artifact(artifact_id: str) -> MagicMock:
    artifact = MagicMock()
    artifact.id = artifact_id
    artifact.model_dump.return_value = {"id": artifact_id}
    return artifact


def _not_found_error(
    detail: str = "Artifact not found", method: str = "POST"
) -> NotFoundError:
    request = httpx2.Request(method, "https://api.luml.test/artifacts")
    response = httpx2.Response(404, request=request)
    return NotFoundError(
        detail,
        response=response,
        body={"detail": detail},
    )


def _start_job(handler: ArtifactHandler, job_id: str) -> None:
    handler.progress_store.create(job_id)


class TestOrderedPublish:
    def test_auto_uploads_experiment_before_models_and_remembers_all(
        self,
        handler: ArtifactHandler,
        tracker: ExperimentTracker,
        tmp_path: Path,
    ) -> None:
        experiment_id, models = _seed_experiment(
            tracker, tmp_path, ["model-1", "model-2"]
        )
        client = MagicMock()
        client.artifacts.upload.side_effect = [
            _uploaded_artifact("experiment-artifact"),
            _uploaded_artifact("model-artifact-1"),
            _uploaded_artifact("model-artifact-2"),
        ]
        _start_job(handler, "job-auto-many")

        with (
            patch.object(handler, "_get_luml_client", return_value=client),
            patch("lumlflow.handlers.luml.artifacts.save_experiment"),
            patch.object(tracker, "link_to_model"),
        ):
            handler.upload_artifact(
                _artifact_form(experiment_id, UploadType.AUTO),
                "job-auto-many",
            )

        calls = client.artifacts.upload.call_args_list
        assert [item.kwargs["name"] for item in calls] == [
            "experiment",
            "model-1",
            "model-2",
        ]
        assert calls[0].kwargs.get("lineage_inputs") is None
        assert calls[1].kwargs["lineage_inputs"] == ["experiment-artifact"]
        assert calls[2].kwargs["lineage_inputs"] == ["experiment-artifact"]
        assert (
            tracker.get_remote_artifact("experiment", experiment_id, "orbit-1")
            == "experiment-artifact"
        )
        assert (
            tracker.get_remote_artifact("model", models[0].id, "orbit-1")
            == "model-artifact-1"
        )
        assert (
            tracker.get_remote_artifact("model", models[1].id, "orbit-1")
            == "model-artifact-2"
        )
        job = handler.progress_store.get("job-auto-many")
        assert job is not None
        assert job.status == "complete"
        assert job.result == [
            {"id": "experiment-artifact"},
            {"id": "model-artifact-1"},
            {"id": "model-artifact-2"},
        ]

    def test_model_mode_with_no_models_fails_instead_of_sending_nothing(
        self,
        handler: ArtifactHandler,
        tracker: ExperimentTracker,
        tmp_path: Path,
    ) -> None:
        experiment_id, _ = _seed_experiment(tracker, tmp_path, [])
        client = MagicMock()
        _start_job(handler, "job-empty")

        with patch.object(handler, "_get_luml_client", return_value=client):
            handler.upload_artifact(
                _artifact_form(experiment_id, UploadType.MODEL), "job-empty"
            )

        job = handler.progress_store.get("job-empty")
        assert job is not None
        assert job.status == "error"
        assert job.error is not None
        assert "no models to upload" in job.error
        client.artifacts.upload.assert_not_called()

    def test_model_mode_without_mapping_uploads_models_unlinked(
        self,
        handler: ArtifactHandler,
        tracker: ExperimentTracker,
        tmp_path: Path,
    ) -> None:
        experiment_id, models = _seed_experiment(
            tracker, tmp_path, ["model-1", "model-2"]
        )
        client = MagicMock()
        client.artifacts.upload.side_effect = [
            _uploaded_artifact("model-artifact-1"),
            _uploaded_artifact("model-artifact-2"),
        ]
        _start_job(handler, "job-models")

        with patch.object(handler, "_get_luml_client", return_value=client):
            handler.upload_artifact(
                _artifact_form(experiment_id, UploadType.MODEL), "job-models"
            )

        calls = client.artifacts.upload.call_args_list
        assert len(calls) == 2
        assert all(item.kwargs.get("lineage_inputs") is None for item in calls)
        assert (
            tracker.get_remote_artifact("experiment", experiment_id, "orbit-1") is None
        )
        assert (
            tracker.get_remote_artifact("model", models[0].id, "orbit-1")
            == "model-artifact-1"
        )
        assert (
            tracker.get_remote_artifact("model", models[1].id, "orbit-1")
            == "model-artifact-2"
        )

    @pytest.mark.parametrize(
        ("remembered_id", "expected_lineage"),
        [(None, None), ("experiment-artifact", ["experiment-artifact"])],
    )
    def test_auto_single_model_embeds_and_uses_optional_mapping(
        self,
        handler: ArtifactHandler,
        tracker: ExperimentTracker,
        tmp_path: Path,
        remembered_id: str | None,
        expected_lineage: list[str] | None,
    ) -> None:
        experiment_id, models = _seed_experiment(tracker, tmp_path, ["model"])
        if remembered_id is not None:
            tracker.set_remote_artifact(
                "experiment", experiment_id, "orbit-1", remembered_id
            )
        client = MagicMock()
        client.artifacts.upload.return_value = _uploaded_artifact("model-artifact")
        _start_job(handler, "job-auto-one")

        with (
            patch.object(handler, "_get_luml_client", return_value=client),
            patch.object(tracker, "link_to_model") as link_to_model,
        ):
            handler.upload_artifact(
                _artifact_form(experiment_id, UploadType.AUTO),
                "job-auto-one",
            )

        link_to_model.assert_called_once()
        kwargs = client.artifacts.upload.call_args.kwargs
        if expected_lineage is None:
            assert kwargs.get("lineage_inputs") is None
        else:
            assert kwargs["lineage_inputs"] == expected_lineage
        assert (
            tracker.get_remote_artifact("model", models[0].id, "orbit-1")
            == "model-artifact"
        )


class TestRememberedExperiment:
    def test_upload_model_uses_remembered_experiment_without_lookup(
        self,
        handler: ArtifactHandler,
        tracker: ExperimentTracker,
        tmp_path: Path,
    ) -> None:
        experiment_id, models = _seed_experiment(tracker, tmp_path, ["model"])
        tracker.set_remote_artifact(
            "experiment", experiment_id, "orbit-1", "experiment-artifact"
        )
        client = MagicMock()
        client.artifacts.upload.return_value = _uploaded_artifact("model-artifact")
        _start_job(handler, "job-single")

        with patch.object(handler, "_get_luml_client", return_value=client):
            handler.upload_model(_model_form(experiment_id, models[0].id), "job-single")

        client.artifacts.upload.assert_called_once()
        assert client.artifacts.upload.call_args.kwargs["lineage_inputs"] == [
            "experiment-artifact"
        ]
        assert [item[0] for item in client.artifacts.method_calls] == ["upload"]
        assert (
            tracker.get_remote_artifact("model", models[0].id, "orbit-1")
            == "model-artifact"
        )

    def test_upload_model_without_mapping_does_not_query_platform(
        self,
        handler: ArtifactHandler,
        tracker: ExperimentTracker,
        tmp_path: Path,
    ) -> None:
        experiment_id, models = _seed_experiment(tracker, tmp_path, ["model"])
        client = MagicMock()
        client.artifacts.upload.return_value = _uploaded_artifact("model-artifact")
        _start_job(handler, "job-no-mapping")

        with patch.object(handler, "_get_luml_client", return_value=client):
            handler.upload_model(
                _model_form(experiment_id, models[0].id), "job-no-mapping"
            )

        client.artifacts.upload.assert_called_once()
        assert client.artifacts.upload.call_args.kwargs.get("lineage_inputs") is None
        assert [item[0] for item in client.artifacts.method_calls] == ["upload"]

    @pytest.mark.usefixtures("sdk")
    def test_stale_mapping_is_deleted_and_upload_retried_without_lineage(
        self,
        handler: ArtifactHandler,
        tracker: ExperimentTracker,
        tmp_path: Path,
    ) -> None:
        experiment_id, models = _seed_experiment(tracker, tmp_path, ["model"])
        tracker.set_remote_artifact(
            "experiment", experiment_id, "orbit-1", "stale-artifact"
        )
        client = MagicMock()
        client.artifacts.upload.side_effect = [
            _not_found_error(),
            _uploaded_artifact("model-artifact"),
        ]
        client.artifacts.get_lineage.side_effect = _not_found_error(method="GET")
        _start_job(handler, "job-stale")

        with patch.object(handler, "_get_luml_client", return_value=client):
            handler.upload_model(_model_form(experiment_id, models[0].id), "job-stale")

        calls = client.artifacts.upload.call_args_list
        assert len(calls) == 2
        assert calls[0].kwargs["lineage_inputs"] == ["stale-artifact"]
        assert calls[1].kwargs.get("lineage_inputs") is None
        assert (
            tracker.get_remote_artifact("experiment", experiment_id, "orbit-1") is None
        )
        assert (
            tracker.get_remote_artifact("model", models[0].id, "orbit-1")
            == "model-artifact"
        )
        job = handler.progress_store.get("job-stale")
        assert job is not None
        assert job.status == "complete"

    @pytest.mark.usefixtures("sdk")
    def test_stale_fallback_preserves_republished_experiment_mapping(
        self,
        handler: ArtifactHandler,
        tracker: ExperimentTracker,
        tmp_path: Path,
    ) -> None:
        experiment_id, models = _seed_experiment(tracker, tmp_path, ["model"])
        tracker.set_remote_artifact(
            "experiment", experiment_id, "orbit-1", "stale-artifact"
        )
        client = MagicMock()
        client.artifacts.upload.side_effect = [
            _not_found_error(),
            _uploaded_artifact("model-artifact"),
            _uploaded_artifact("next-model-artifact"),
        ]

        def republish_during_lookup(*args: object, **kwargs: object) -> None:
            tracker.set_remote_artifact(
                "experiment", experiment_id, "orbit-1", "new-experiment-artifact"
            )
            raise _not_found_error(method="GET")

        client.artifacts.get_lineage.side_effect = republish_during_lookup
        _start_job(handler, "job-stale-republished")
        _start_job(handler, "job-next-model")

        with patch.object(handler, "_get_luml_client", return_value=client):
            handler.upload_model(
                _model_form(experiment_id, models[0].id), "job-stale-republished"
            )
            assert (
                tracker.get_remote_artifact("experiment", experiment_id, "orbit-1")
                == "new-experiment-artifact"
            )
            handler.upload_model(
                _model_form(experiment_id, models[0].id), "job-next-model"
            )

        calls = client.artifacts.upload.call_args_list
        assert [call.kwargs["lineage_inputs"] for call in calls] == [
            ["stale-artifact"],
            ["new-experiment-artifact"],
            ["new-experiment-artifact"],
        ]
        client.artifacts.get_lineage.assert_called_once_with("stale-artifact", depth=1)
        for job_id in ["job-stale-republished", "job-next-model"]:
            job = handler.progress_store.get(job_id)
            assert job is not None
            assert job.status == "complete"

    def test_mapping_from_another_orbit_is_ignored(
        self,
        handler: ArtifactHandler,
        tracker: ExperimentTracker,
        tmp_path: Path,
    ) -> None:
        experiment_id, models = _seed_experiment(tracker, tmp_path, ["model"])
        tracker.set_remote_artifact(
            "experiment", experiment_id, "orbit-x", "foreign-artifact"
        )
        client = MagicMock()
        client.artifacts.upload.return_value = _uploaded_artifact("model-artifact")
        _start_job(handler, "job-other-orbit")

        with patch.object(handler, "_get_luml_client", return_value=client):
            handler.upload_model(
                _model_form(experiment_id, models[0].id, orbit_id="orbit-y"),
                "job-other-orbit",
            )

        assert client.artifacts.upload.call_args.kwargs.get("lineage_inputs") is None
        assert (
            tracker.get_remote_artifact("experiment", experiment_id, "orbit-x")
            == "foreign-artifact"
        )
        assert (
            tracker.get_remote_artifact("experiment", experiment_id, "orbit-y") is None
        )
        assert (
            tracker.get_remote_artifact("model", models[0].id, "orbit-y")
            == "model-artifact"
        )


class TestLinkingFailures:
    @pytest.mark.parametrize(
        ("error", "test_id"),
        [
            (_not_found_error("Collection not found"), "unrelated-create-error"),
            (_not_found_error(method="PATCH"), "error-after-create"),
        ],
    )
    def test_unrelated_not_found_is_not_treated_as_a_stale_mapping(
        self,
        handler: ArtifactHandler,
        tracker: ExperimentTracker,
        tmp_path: Path,
        error: NotFoundError,
        test_id: str,
    ) -> None:
        experiment_id, models = _seed_experiment(tracker, tmp_path, ["model"])
        tracker.set_remote_artifact(
            "experiment", experiment_id, "orbit-1", "experiment-artifact"
        )
        client = MagicMock()
        client.artifacts.upload.side_effect = error
        # The remembered experiment still exists on the platform.
        client.artifacts.get_lineage.return_value = MagicMock()
        job_id = f"job-{test_id}"
        _start_job(handler, job_id)

        with patch.object(handler, "_get_luml_client", return_value=client):
            handler.upload_model(_model_form(experiment_id, models[0].id), job_id)

        client.artifacts.upload.assert_called_once()
        assert (
            tracker.get_remote_artifact("experiment", experiment_id, "orbit-1")
            == "experiment-artifact"
        )
        job = handler.progress_store.get(job_id)
        assert job is not None
        assert job.status == "error"
        assert str(error) in (job.error or "")

    def test_job_experiment_not_found_is_not_retried(
        self,
        handler: ArtifactHandler,
        tracker: ExperimentTracker,
        tmp_path: Path,
    ) -> None:
        experiment_id, models = _seed_experiment(
            tracker, tmp_path, ["model-1", "model-2"]
        )
        client = MagicMock()
        client.artifacts.upload.side_effect = [
            _uploaded_artifact("experiment-artifact"),
            _uploaded_artifact("model-artifact-1"),
            _not_found_error(),
        ]
        _start_job(handler, "job-link-error")

        with (
            patch.object(handler, "_get_luml_client", return_value=client),
            patch("lumlflow.handlers.luml.artifacts.save_experiment"),
            patch.object(tracker, "link_to_model"),
        ):
            handler.upload_artifact(
                _artifact_form(experiment_id, UploadType.AUTO),
                "job-link-error",
            )

        assert client.artifacts.upload.call_count == 3
        assert (
            tracker.get_remote_artifact("experiment", experiment_id, "orbit-1")
            == "experiment-artifact"
        )
        assert (
            tracker.get_remote_artifact("model", models[0].id, "orbit-1")
            == "model-artifact-1"
        )
        assert tracker.get_remote_artifact("model", models[1].id, "orbit-1") is None
        job = handler.progress_store.get("job-link-error")
        assert job is not None
        assert job.status == "error"
        assert "Artifact not found" in (job.error or "")


@pytest.fixture
def chain(tracker: ExperimentTracker, tmp_path: Path) -> list[str]:
    import tarfile

    checkpoint = tmp_path / "weights.pt"
    checkpoint.write_bytes(b"checkpoint contents" * 100000)
    model = tmp_path / "model.luml"
    with tarfile.open(model, "w"):
        pass
    ids = []
    for name in ["A", "B", "C"]:
        if ids:
            tracker.resume_from(ids[-1], name=name)
        else:
            tracker.start_experiment(name=name)
        key = tracker.current_experiment_id
        assert key
        ids.append(key)
        tracker.backend.log_model(key, str(model), name="model")
        tracker.log_checkpoint(checkpoint, step=750)
        tracker.end_experiment()
    return ids


def test_chain_preview_and_auto_upload(
    tracker: ExperimentTracker, handler: ArtifactHandler, chain: list[str]
) -> None:
    import tarfile

    a, b, c = chain
    client = MagicMock()
    client.post.return_value = []
    members = []

    def upload(**kwargs):
        path = Path(kwargs["file_path"])
        with tarfile.open(path) as tar:
            members.append(tar.getnames())
        assert b"checkpoint contents" not in path.read_bytes()
        return _uploaded_artifact("remote-" + kwargs["name"])

    client.artifacts.upload.side_effect = upload
    form = _artifact_form(c, UploadType.AUTO)
    form.include_ancestors = True
    with patch.object(handler, "_get_luml_client", return_value=client):
        preview = handler.preview_upload(c, "org", "orbit-1", UploadType.AUTO, False)
        assert preview
        assert [i.name for i in preview.items] == ["A", "B", "C"]
        standalone = handler.preview_upload(
            c, "org", "orbit-1", UploadType.EXPERIMENT, False
        )
        assert standalone
        for key, item, archive in zip(
            chain, preview.items, standalone.items, strict=True
        ):
            model = tracker.get_models(key)[0]
            assert item.kinds == ["model"] and archive.size > 0
            assert item.size == archive.size + model.size
        _start_job(handler, "auto")
        handler.upload_artifact(form, "auto")
    job = handler.progress_store.get("auto")
    assert job and job.status == "complete", job
    assert len(members) == 3
    assert all(any("/exp.db" in name for name in files) for files in members)
    calls = [call.kwargs for call in client.artifacts.upload.call_args_list]
    assert [call["name"] for call in calls] == ["A", "B", "C"]
    assert all(call["collection_id"] == form.collection_id for call in calls)
    assert [call["lineage_inputs"] for call in calls] == [
        None,
        ["remote-A"],
        ["remote-B"],
    ]
    assert [call["experiment_origin"].get("rerun_of") for call in calls] == [None, a, b]
    assert tracker.get_remote_artifact("embedded", b, "orbit-1") == "remote-B"


def test_custom_chain_stops_and_retries_without_resending(
    handler: ArtifactHandler, chain: list[str]
) -> None:
    a, _, c = chain
    form = _artifact_form(c, UploadType.EXPERIMENT)
    form.include_ancestors = True
    client = MagicMock()
    failed = _uploaded_artifact("failed")
    failed.status = "upload_failed"
    client.artifacts.upload.side_effect = [
        _uploaded_artifact("a"),
        failed,
        _uploaded_artifact("b"),
        _uploaded_artifact("c"),
    ]
    with patch.object(handler, "_get_luml_client", return_value=client):
        _start_job(handler, "first")
        handler.upload_artifact(form, "first")
        assert handler.progress_store.get("first").status == "error"
        assert client.artifacts.upload.call_count == 2
        client.post.return_value = [
            {"artifact_id": "a", "type": "experiment", "origin": {"id": a}}
        ]
        preview = handler.preview_upload(
            c, "org", "orbit-1", UploadType.EXPERIMENT, False
        )
        assert preview
        assert preview.items[0].uploaded and preview.items[0].size == 0
        assert all(item.kinds == ["experiment"] for item in preview.items[1:])
        _start_job(handler, "retry")
        handler.upload_artifact(form, "retry")
    calls = [call.kwargs for call in client.artifacts.upload.call_args_list]
    assert [call["name"] for call in calls] == ["A", "B", "B", "C"]
    assert calls[-1]["lineage_inputs"] == ["b"]
    assert all("model_id" not in call["experiment_origin"] for call in calls)


def test_parent_from_another_tracker_and_late_upload(
    handler: ArtifactHandler, chain: list[str]
) -> None:
    a, b, c = chain
    client = MagicMock()
    client.post.return_value = [
        {"artifact_id": "parent-model", "type": "model", "origin": {"id": a}},
        {
            "artifact_id": "child",
            "type": "experiment",
            "origin": {"id": c, "rerun_of": b},
        },
    ]
    client.artifacts.upload.return_value = _uploaded_artifact("new-B")
    form = _artifact_form(b, UploadType.AUTO)
    assert not form.include_ancestors
    with patch.object(handler, "_get_luml_client", return_value=client):
        _start_job(handler, "late")
        handler.upload_artifact(form, "late")
    client.artifacts.upload.assert_called_once()
    assert client.artifacts.upload.call_args.kwargs["lineage_inputs"] == [
        "parent-model"
    ]
    client.artifacts.log_lineage.assert_called_once_with("new-B", ["child"])


def test_missing_parent_stops_chain_and_foreign_mapping_is_ignored(
    handler: ArtifactHandler, tracker: ExperimentTracker, chain: list[str]
) -> None:
    a, b, c = chain
    tracker.delete_experiment(a)
    tracker.set_remote_artifact("experiment", a, "other-orbit", "foreign")
    client = MagicMock()
    client.artifacts.upload.side_effect = [
        _uploaded_artifact("b"),
        _uploaded_artifact("c"),
    ]
    form = _artifact_form(c, UploadType.EXPERIMENT)
    form.include_ancestors = True
    with patch.object(handler, "_get_luml_client", return_value=client):
        near = handler.preview_upload(b, "org", "orbit-1", UploadType.AUTO, False)
        assert near and near.missing == "A" and len(near.items) == 1
        far = handler.preview_upload(c, "org", "orbit-1", UploadType.EXPERIMENT, False)
        assert far and far.missing == "A" and len(far.items) == 2
        _start_job(handler, "missing")
        handler.upload_artifact(form, "missing")
    assert [
        call.kwargs["lineage_inputs"] for call in client.artifacts.upload.call_args_list
    ] == [None, ["b"]]


def test_retry_resumes_an_incomplete_multi_model_ancestor(
    handler: ArtifactHandler,
    tracker: ExperimentTracker,
    chain: list[str],
    tmp_path: Path,
) -> None:
    a, b, _ = chain
    tracker.backend.log_model(a, str(tmp_path / "model.luml"), name="extra")
    client = MagicMock()
    sent = []
    client.post.side_effect = lambda *args, **kwargs: list(sent)

    def upload(**kwargs):
        name = kwargs["name"]
        if name == "A_2" and client.artifacts.upload.call_count == 3:
            raise OSError("upload interrupted")
        sent.append(
            {
                "artifact_id": name,
                "type": "experiment" if name == "A" else "model",
                "origin": kwargs["experiment_origin"],
            }
        )
        return _uploaded_artifact(name)

    client.artifacts.upload.side_effect = upload
    form = _artifact_form(b, UploadType.AUTO)
    form.include_ancestors = True
    with patch.object(handler, "_get_luml_client", return_value=client):
        for job in ("interrupted", "resumed"):
            _start_job(handler, job)
            handler.upload_artifact(form, job)
    assert handler.progress_store.get("interrupted").status == "error"
    assert handler.progress_store.get("resumed").status == "complete"
    calls = [call.kwargs for call in client.artifacts.upload.call_args_list]
    assert [call["name"] for call in calls] == ["A", "A_1", "A_2", "A_2", "B"]
    assert calls[-1]["lineage_inputs"] == ["A"]
    assert calls[-2]["lineage_inputs"] == ["A"]
