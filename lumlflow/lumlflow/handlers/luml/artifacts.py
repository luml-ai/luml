import inspect
import os
import shutil
import tempfile
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager, closing, nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

import httpx2
from luml.artifacts.experiment import save_experiment
from luml.artifacts.model import ModelReference
from luml.experiments.backends.data_types import Model as DbModel
from luml.experiments.backends.sqlite import SQLiteBackend
from luml.experiments.tracker import ExperimentTracker
from luml_api import LumlClient
from luml_api._exceptions import ConflictError, LumlAPIError, NotFoundError
from luml_api.utils.progress import BaseProgressHandler

from lumlflow.flow.daemon import client as daemon
from lumlflow.flow.store.flowstore import store_dir
from lumlflow.handlers.luml.base_luml import (
    BaseLumlHandler,
    luml_refused,
    unreachable_luml,
    upload_failure,
)
from lumlflow.infra.exceptions import ApplicationError, NotFound
from lumlflow.infra.progress_store import ProgressStore
from lumlflow.schemas.luml import (
    Artifact,
    ArtifactIn,
    RemoteSnapshot,
    UploadArtifactForm,
    UploadFileForm,
    UploadModelForm,
    UploadPreview,
    UploadPreviewItem,
    UploadType,
)

_CONDITIONAL_REMOTE_DELETE = (
    "expected_artifact_id"
    in inspect.signature(ExperimentTracker.delete_remote_artifact).parameters
)


@dataclass(frozen=True)
class UploadPlan:
    models: bool
    embed: bool
    experiment: bool


def upload_plan(
    upload_type: UploadType, embed_experiment: bool, models: int
) -> UploadPlan:
    """What one upload sends, given how many models the experiment has.

    `auto` embeds the experiment into every model it sends. With more than
    one model the experiment also goes on its own, and with none it is all
    that goes.
    """

    match upload_type:
        case UploadType.EXPERIMENT:
            return UploadPlan(models=False, embed=False, experiment=True)
        case UploadType.MODEL:
            return UploadPlan(models=True, embed=embed_experiment, experiment=False)
        case UploadType.AUTO:
            return UploadPlan(models=True, embed=models > 0, experiment=models != 1)


def _numbered(data: UploadArtifactForm, index: int) -> UploadArtifactForm:
    """The form for the `index`-th of several models, told apart by a suffix.

    Every model of one upload shares the name the user typed and lands in the
    same collection. Without a typed name each keeps its own.
    """

    if not data.artifact.name:
        return data
    name = f"{data.artifact.name}_{index}"
    artifact = data.artifact.model_copy(update={"name": name})
    return data.model_copy(update={"artifact": artifact})


@dataclass(frozen=True)
class _NotebookModel:
    id: str
    size: int
    flow: Path

    @classmethod
    def discover(cls, experiment_id: str, path: str) -> list["_NotebookModel"]:
        flow = Path(path)
        if not store_dir(flow).is_dir():
            return []
        with daemon.connect(flow.parent) as connection:
            sizes = connection.call(
                "experiment.models", {"flow": path, "experiment_id": experiment_id}
            )
        return [cls(name, size, flow) for name, size in sizes.items()]

    def package(self, experiment_id: str) -> Path:
        with daemon.connect(self.flow.parent) as connection:
            result = connection.call(
                "experiment.models",
                {
                    "flow": str(self.flow),
                    "experiment_id": experiment_id,
                    "model": self.id,
                },
            )
        return Path(result["path"])


_Model = DbModel | tuple[Path, str] | _NotebookModel


@dataclass
class _Run:
    data: UploadArtifactForm
    plan: UploadPlan
    models: Sequence[_Model]
    parent: str | None = None
    parent_artifact: str | None = None
    children: list[str] = field(default_factory=list)
    existing: str | None = None
    partial: str | None = None
    archive: str | None = None
    sent: set[str] = field(default_factory=set)

    def remaining(self) -> list[tuple[int, _Model | None]]:
        """The archive (no model), then unsent models in their original positions."""
        if self.existing:
            return []
        parts: list[tuple[int, _Model | None]] = []
        if self.plan.experiment and not self.archive:
            parts.append((0, None))
        for index, model in enumerate(self.models, 1):
            key = model[1] if isinstance(model, tuple) else model.id
            if key not in self.sent:
                parts.append((index, model))
        return parts

    def origin(self, model_id: str | None = None) -> dict[str, str]:
        origin = {"id": self.data.experiment_id}
        if self.parent:
            origin["rerun_of"] = self.parent
        if model_id:
            origin["model_id"] = model_id
        return origin


class ArtifactHandler(BaseLumlHandler):
    def __init__(
        self,
        progress_store: ProgressStore | None = None,
        *,
        tracker_lock: AbstractContextManager | None = None,
    ):
        super().__init__()
        self.progress_store = progress_store or ProgressStore()
        self._tracker_lock = tracker_lock if tracker_lock is not None else nullcontext()

    def _local_chain(
        self,
        data: UploadArtifactForm,
        models: Sequence[_Model],
    ) -> tuple[list[_Run], str | None]:
        """Walk only local references, stopping at the first missing experiment."""
        runs: list[_Run] = []
        ids: set[str] = set()
        missing = None
        form = data.model_copy(deep=True)
        while True:
            with self._tracker_lock:
                key = form.experiment_id
                if key in ids:
                    raise ApplicationError("Circular experiment history")
                ids.add(key)
                plan = upload_plan(form.upload_type, form.embed_experiment, len(models))
                run = _Run(form, plan, models if plan.models else [])
                runs.append(run)
                if not (plan.embed or plan.experiment):
                    break
                parent = self.tracker.get_rerun(key)
                if not parent:
                    break
                run.parent = parent["id"]
                if not data.include_ancestors:
                    break
                if not form.artifact.name:
                    target = self.tracker.get_experiment_record(key)
                    if not target:
                        raise NotFound("Experiment not found")
                    form.artifact.name = target.name
                record = self.tracker.get_experiment_record(parent["id"])
                if record is None:
                    missing = parent["name"]
                    break
                form = data.model_copy(
                    update={
                        "experiment_id": record.id,
                        "artifact": ArtifactIn(name=record.name),
                        "upload_type": UploadType.AUTO
                        if data.upload_type == UploadType.AUTO
                        else UploadType.EXPERIMENT,
                    }
                )
                models = self.tracker.get_models(record.id)
            if not models and form.upload_type == UploadType.AUTO:
                source = record.metadata.get("lumlflow")
                if isinstance(source, dict) and isinstance(source.get("path"), str):
                    models = _NotebookModel.discover(record.id, source["path"])

        return list(reversed(runs)), missing

    def _resolve_snapshots(self, client: LumlClient, runs: list[_Run]) -> None:
        """Prefer standalone snapshots to embedded copies in the same orbit."""
        data = runs[-1].data
        ids = {run.data.experiment_id for run in runs}
        if runs[0].parent:
            ids.add(runs[0].parent)
        # A tracker may have been moved, or the parent uploaded on another machine.
        remote = client.post(
            f"/v1/organizations/{client.organization}/orbits/{client.orbit}/lineage/experiments",
            json={"ids": sorted(ids)},
        )
        archives: dict[str, str] = {}
        embedded: dict[str, str] = {}
        sent_models: dict[str, set[str]] = {}
        children: dict[str, list[str]] = {}
        for entry in remote:
            item = RemoteSnapshot.model_validate(entry)
            key, artifact_id = item.experiment_id, item.artifact_id
            if item.type == "experiment":
                archives.setdefault(key, artifact_id)
            else:
                embedded.setdefault(key, artifact_id)
                if item.model_id:
                    sent_models.setdefault(key, set()).add(item.model_id)
            if item.rerun_of:
                children.setdefault(item.rerun_of, []).append(artifact_id)

        # Older uploads only have a tracker-side mapping. Check it before
        # skipping an ancestor, since its artifact could have been deleted.
        for key in ids - archives.keys() - embedded.keys():
            if key == data.experiment_id and not data.include_ancestors:
                continue
            with self._tracker_lock:
                known = self.tracker.get_remote_artifact(
                    "experiment", key, data.orbit_id
                )
                model = self.tracker.get_remote_artifact("embedded", key, data.orbit_id)
            if known and not self._artifact_is_gone(client, known):
                archives[key] = known
            elif model and not self._artifact_is_gone(client, model):
                embedded[key] = model

        snapshots = embedded | archives
        for run in runs:
            key = run.data.experiment_id
            run.children = children.get(key, [])
            if run.parent:
                run.parent_artifact = snapshots.get(run.parent)
            if not data.include_ancestors or key not in snapshots:
                continue
            with self._tracker_lock:
                partial = self.tracker.get_remote_artifact(
                    "partial", key, data.orbit_id
                )
            if partial == snapshots[key]:
                run.partial = partial
                run.archive = archives.get(key)
                run.sent = sent_models.get(key, set())
            else:
                run.existing = snapshots[key]

    def preview_upload(
        self,
        experiment_id: str,
        organization_id: str,
        orbit_id: str,
        upload_type: UploadType,
        embed_experiment: bool,
        model_id: str | None = None,
    ) -> UploadPreview | None:
        with self._tracker_lock:
            record = self.tracker.get_experiment_record(experiment_id)
            if not record:
                raise NotFound("Experiment not found")
            models = self.tracker.get_models(experiment_id)
            if model_id:
                models = [model for model in models if model.id == model_id]
        data = UploadArtifactForm(
            experiment_id=experiment_id,
            organization_id=organization_id,
            orbit_id=orbit_id,
            collection_id="",
            artifact=ArtifactIn(name=record.name),
            upload_type=upload_type,
            embed_experiment=embed_experiment,
            include_ancestors=True,
        )
        runs, missing = self._local_chain(data, models)
        if not runs[-1].parent:
            return None
        try:
            with closing(self._get_luml_client(organization_id, orbit_id)) as client:
                self._resolve_snapshots(client, runs)
        except httpx2.TransportError as e:
            raise unreachable_luml(e) from e
        except LumlAPIError as e:
            raise luml_refused(e) from e
        items = []
        for run in runs:
            key = run.data.experiment_id
            item = UploadPreviewItem(
                name=run.data.artifact.name or key,
                size=0,
                kinds=[],
                uploaded=bool(run.existing),
            )
            items.append(item)
            if run.existing:
                continue
            with self._tracker_lock:
                backend = cast(SQLiteBackend, self.tracker.backend)
                with backend._get_experiment_connection(key) as db:
                    pages = db.execute("PRAGMA page_count").fetchone()[0]
                    size = pages * db.execute("PRAGMA page_size").fetchone()[0]
                    size += db.execute(
                        "SELECT coalesce(sum(size),0) FROM attachments"
                    ).fetchone()[0]
                for _, model in run.remaining():
                    if model is None:
                        item.kinds.append("experiment")
                        item.size += size
                    elif isinstance(model, (DbModel, _NotebookModel)):
                        if "model" not in item.kinds:
                            item.kinds.append("model")
                        item.size += (model.size or 0) + (size if run.plan.embed else 0)
        return UploadPreview(items=items, missing=missing)

    def _upload_model(
        self,
        data: UploadArtifactForm,
        model: DbModel,
        luml: LumlClient,
        on_progress: BaseProgressHandler,
        run: _Run,
    ) -> Artifact:
        if not model.path:
            raise ApplicationError(
                f"Model '{model.name}' has no file path", status_code=422
            )
        with self._tracker_lock:
            backend = cast(SQLiteBackend, self.tracker.backend)
            model_path = backend.base_path / model.path
        return self._upload_model_file(
            data,
            model_path,
            name=model.name,
            luml=luml,
            on_progress=on_progress,
            model_id=model.id,
            run=run,
        )

    def _upload_model_file(
        self,
        data: UploadArtifactForm,
        model_path: Path,
        name: str,
        luml: LumlClient,
        on_progress: BaseProgressHandler,
        run: _Run,
        model_id: str | None = None,
    ) -> Artifact:
        embed = run.plan.embed
        temp_path: str | None = None

        try:
            if embed:
                fd, temp_path = tempfile.mkstemp(suffix=model_path.suffix)
                os.close(fd)
                shutil.copy2(model_path, temp_path)

                with self._tracker_lock:
                    self.tracker.link_to_model(
                        ModelReference(temp_path), data.experiment_id
                    )
                upload_path = temp_path
            else:
                upload_path = str(model_path)

            with self._tracker_lock:
                experiment_artifact_id = (
                    run.archive
                    or self.tracker.get_remote_artifact(
                        "experiment", data.experiment_id, data.orbit_id
                    )
                )
            remembered_experiment = (
                not run.archive and experiment_artifact_id is not None
            )

            def upload(experiment: str | None) -> Artifact:
                inputs = [experiment] if experiment else []
                if embed and run.parent_artifact:
                    inputs.append(run.parent_artifact)
                return luml.artifacts.upload(
                    file_path=upload_path,
                    name=data.artifact.name or name,
                    description=data.artifact.description,
                    tags=data.artifact.tags,
                    lineage_inputs=inputs or None,
                    experiment_origin=run.origin(model_id or name) if embed else None,
                    collection_id=data.collection_id,
                    on_progress=on_progress,
                )

            try:
                artifact = upload(experiment_artifact_id)
            except NotFoundError:
                # A remembered experiment may have been deleted on the platform
                # since it was uploaded; ask the platform instead of guessing
                # from the error text.
                if not remembered_experiment or not self._artifact_is_gone(
                    luml, experiment_artifact_id
                ):
                    raise
                with self._tracker_lock:
                    self._forget_experiment_artifact(data, experiment_artifact_id)
                    republished = self.tracker.get_remote_artifact(
                        "experiment", data.experiment_id, data.orbit_id
                    )
                artifact = upload(republished)

            if artifact.status == "upload_failed":
                raise ApplicationError(f"Upload failed for {name}")
            if embed:
                with self._tracker_lock:
                    self.tracker.set_remote_artifact(
                        "embedded", data.experiment_id, data.orbit_id, artifact.id
                    )
            if model_id is not None:
                with self._tracker_lock:
                    self.tracker.set_remote_artifact(
                        "model", model_id, data.orbit_id, artifact.id
                    )
            return artifact
        finally:
            if temp_path:
                Path(temp_path).unlink(missing_ok=True)

    def _forget_experiment_artifact(
        self, data: UploadArtifactForm, artifact_id: str | None
    ) -> None:
        if _CONDITIONAL_REMOTE_DELETE:
            self.tracker.delete_remote_artifact(
                "experiment",
                data.experiment_id,
                data.orbit_id,
                expected_artifact_id=artifact_id,
            )
            return
        current = self.tracker.get_remote_artifact(
            "experiment", data.experiment_id, data.orbit_id
        )
        if current == artifact_id:
            self.tracker.delete_remote_artifact(
                "experiment", data.experiment_id, data.orbit_id
            )

    @staticmethod
    def _artifact_is_gone(luml: LumlClient, artifact_id: str | None) -> bool:
        if artifact_id is None:
            return False
        try:
            luml.artifacts.get_lineage(artifact_id, depth=1)
        except NotFoundError:
            return True
        return False

    def _upload_experiment(
        self,
        luml: LumlClient,
        on_progress: BaseProgressHandler,
        run: _Run,
    ) -> Artifact:
        data = run.data
        fd, output_path = tempfile.mkstemp(suffix=".luml")
        os.close(fd)

        try:
            with self._tracker_lock:
                experiment = self.tracker.get_experiment_record(data.experiment_id)
                if not experiment:
                    raise NotFound("Experiment not found")
                save_experiment(
                    cast(ExperimentTracker, self.tracker),
                    data.experiment_id,
                    output_path,
                )

            artifact = luml.artifacts.upload(
                file_path=output_path,
                experiment_origin=run.origin(),
                lineage_inputs=[run.parent_artifact] if run.parent_artifact else None,
                name=data.artifact.name or experiment.name,
                description=data.artifact.description,
                tags=data.artifact.tags,
                collection_id=data.collection_id,
                on_progress=on_progress,
            )
            if artifact.status == "upload_failed":
                raise ApplicationError(f"Upload failed for {experiment.name}")
            with self._tracker_lock:
                self.tracker.set_remote_artifact(
                    "experiment", data.experiment_id, data.orbit_id, artifact.id
                )
            return artifact
        finally:
            Path(output_path).unlink(missing_ok=True)

    def _upload_all(
        self,
        client: LumlClient,
        data: UploadArtifactForm,
        job_id: str,
        models: Sequence[DbModel | tuple[Path, str]],
    ) -> list[Artifact]:
        if data.upload_type == UploadType.MODEL and not models:
            raise ApplicationError(
                "This experiment has no models to upload. "
                "Upload the experiment instead."
            )
        runs, _ = self._local_chain(data, models)
        if runs[-1].plan.embed or runs[-1].plan.experiment:
            self._resolve_snapshots(client, runs)
        total = sum(len(run.remaining()) for run in runs)
        results: list[Artifact] = []
        previous = None
        for run in runs:
            form = run.data
            if previous:
                run.parent_artifact = previous
            previous = run.existing or run.partial
            if run.existing:
                continue
            parts = run.remaining()
            for i, model in parts:
                progress = self.progress_store.make_handler(job_id, len(results), total)
                numbered = _numbered(form, i) if i and len(run.models) > 1 else form
                if model is None:
                    artifact = self._upload_experiment(client, progress, run)
                    run.archive = artifact.id
                elif isinstance(model, _NotebookModel):
                    path = model.package(form.experiment_id)
                    try:
                        artifact = self._upload_model_file(
                            numbered, path, model.id, client, progress, run
                        )
                    finally:
                        path.unlink(missing_ok=True)
                elif isinstance(model, tuple):
                    path, name = model
                    artifact = self._upload_model_file(
                        numbered,
                        path,
                        name,
                        client,
                        progress,
                        run,
                    )
                else:
                    artifact = self._upload_model(
                        numbered,
                        model,
                        client,
                        progress,
                        run,
                    )
                results.append(artifact)
                previous = run.archive or artifact.id
                # A partially published run is not an already uploaded ancestor.
                if (len(parts) > 1 or run.children) and previous != run.partial:
                    run.partial = previous
                    with self._tracker_lock:
                        self.tracker.set_remote_artifact(
                            "partial", form.experiment_id, data.orbit_id, previous
                        )
            if previous and run.children:
                for child in run.children:
                    try:
                        client.artifacts.log_lineage(previous, [child])
                    except ConflictError:
                        # A retry may have linked some children before interruption.
                        graph = client.artifacts.get_lineage(child, depth=1)
                        nodes = {n.id: n.artifact_id for n in graph.nodes}
                        if not any(
                            nodes.get(edge.source) == previous
                            and nodes.get(edge.target) == child
                            for edge in graph.edges
                        ):
                            raise
            if run.partial:
                with self._tracker_lock:
                    self.tracker.delete_remote_artifact(
                        "partial",
                        form.experiment_id,
                        data.orbit_id,
                        expected_artifact_id=run.partial,
                    )
        return results

    def upload_artifact(self, data: UploadArtifactForm, job_id: str) -> None:
        self._run_upload(
            job_id, lambda: self.tracker.get_models(data.experiment_id), data
        )

    def upload_model_files(
        self, data: UploadArtifactForm, job_id: str, models: list[tuple[Path, str]]
    ) -> None:
        """Upload an experiment with the models of the flow cell that ran it.

        A cell that logs its models links them to the experiment, and those
        go just as in `upload_artifact`. One that returns them as `model`
        outputs links none, so they arrive packaged as `(path, name)` files
        instead. Which models go, and whether the experiment is embedded or
        sent beside them, follows the same `upload_plan` either way.
        """

        self._run_upload(
            job_id,
            lambda: models or self.tracker.get_models(data.experiment_id),
            data,
        )

    def _run_upload(
        self,
        job_id: str,
        models: Callable[[], Sequence[DbModel | tuple[Path, str]]],
        data: UploadArtifactForm,
    ) -> None:
        try:
            with self._tracker_lock:
                chosen = models()
            with closing(
                self._get_luml_client(data.organization_id, data.orbit_id)
            ) as client:
                results = self._upload_all(client, data, job_id, chosen)
        except Exception as e:
            self.progress_store.set_error(job_id, *upload_failure(e))
            return

        self.progress_store.set_complete(job_id, [r.model_dump() for r in results])

    def upload_model(self, data: UploadModelForm, job_id: str) -> None:
        """Upload one specific linked model as a cloud artifact.

        Unlike `upload_artifact` with type=model (which pushes every
        linked model), this targets a single model row — the TUI's
        per-model publish. Embedding bundles the experiment into a
        temp copy of the model file, exactly like the bulk path.
        """

        def selected() -> list[DbModel]:
            models = self.tracker.get_models(data.experiment_id)
            for model in models:
                if model.id == data.model_id:
                    return [model]
            raise NotFound(f"Model not found: {data.model_id}")

        form = UploadArtifactForm(
            **data.model_dump(exclude={"model_id"}), upload_type=UploadType.MODEL
        )
        self._run_upload(job_id, selected, form)

    def upload_file(self, data: UploadFileForm, job_id: str) -> None:
        """Upload a user-chosen file from disk as a cloud artifact.

        The manual counterpart of `upload_artifact`: nothing is derived
        from a tracked experiment — the payload is exactly the file at
        `data.file_path`. Progress / completion / errors are reported
        through the shared progress store, same as experiment uploads.
        """

        try:
            path = Path(data.file_path).expanduser()
            if not path.is_file():
                raise NotFound(f"File not found: {path}")
            on_progress = self.progress_store.make_handler(job_id, 0, 1)
            luml = self._get_luml_client(data.organization_id, data.orbit_id)
            artifact = luml.artifacts.upload(
                file_path=str(path),
                name=data.artifact.name or path.stem,
                description=data.artifact.description,
                tags=data.artifact.tags,
                collection_id=data.collection_id,
                on_progress=on_progress,
            )
        except Exception as e:
            self.progress_store.set_error(job_id, *upload_failure(e))
            return

        self.progress_store.set_complete(job_id, [artifact.model_dump()])
