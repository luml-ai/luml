from pathlib import Path
from typing import Any

from luml.experiments.tracker import ExperimentTracker

from lumlflow.flow.errors import FlowError
from lumlflow.infra.exceptions import ApplicationError, NotFound
from lumlflow.schemas.models import Model, ModelDetails, UpdateModel
from lumlflow.settings import get_tracker


def _opens_in_file_viewer(path: Path) -> bool:
    from lumlflow.flow.daemon.archives import luml_file

    try:
        luml_file(str(path))
    except FlowError:
        return False
    return True


class ModelsHandler:
    def __init__(self, tracker: ExperimentTracker | None = None) -> None:
        self.tracker = tracker or get_tracker()

    def list_experiment_models(self, experiment_id: str) -> list[Model]:
        try:
            models = self.tracker.list_experiment_models(experiment_id)
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e
        return [Model.model_validate(m) for m in models]

    def update_model(self, model_id: str, body: UpdateModel) -> Model:
        try:
            self.tracker.get_model(model_id)
        except ValueError as e:
            raise NotFound("Model not found") from e
        try:
            model = self.tracker.update_model(
                model_id, name=body.name, tags=body.tags, description=body.description
            )
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e
        if not model:
            raise NotFound("Model not found")
        return Model.model_validate(model)

    def get_model(self, model_id: str) -> ModelDetails:
        model = self._get_model(model_id)
        details = ModelDetails.model_validate(model)
        try:
            path, inspection = self._inspect(model.path, include_graph=False)
        except FlowError:
            return details
        details.has_graph = "model_graph_summary" in inspection
        if inspection["kind"] == "model" and _opens_in_file_viewer(path):
            details.file_path = str(path)
        return details

    def get_model_graph(self, model_id: str) -> dict[str, Any]:
        model = self._get_model(model_id)
        try:
            _, inspection = self._inspect(model.path)
        except FlowError as e:
            raise NotFound(f"Cannot read the model file: {e}") from e
        if "model_graph" not in inspection:
            raise NotFound("This model has no graph")
        return {
            "model_graph": inspection["model_graph"],
            "weights_summary": inspection.get("weights_summary"),
        }

    def _get_model(self, model_id: str) -> Any:  # noqa: ANN401
        try:
            return self.tracker.get_model(model_id)
        except ValueError as e:
            raise NotFound("Model not found") from e
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

    def _inspect(
        self, stored_path: str | None, *, include_graph: bool = True
    ) -> tuple[Path, dict[str, Any]]:
        from lumlflow.flow.daemon.archives import inspect_archive

        if not stored_path:
            raise FlowError("the model has no file")
        store = Path(self.tracker.backend.base_path).resolve()
        path = store / stored_path
        return path, inspect_archive(path, include_graph=include_graph)

    def get_model_card(self, model_id: str) -> bytes:
        try:
            return self.tracker.get_model_card(model_id)
        except ValueError as e:
            raise NotFound(str(e)) from e
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

    def delete_model(self, model_id: str) -> None:
        try:
            self.tracker.get_model(model_id)
        except ValueError as e:
            raise NotFound("Model not found") from e
        try:
            self.tracker.delete_model(model_id)
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e
