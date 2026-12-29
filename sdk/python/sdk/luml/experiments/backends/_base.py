import dataclasses
from abc import ABC, abstractmethod
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any, Literal

from luml.artifacts._base import _BaseFile
from luml.experiments._distributions import Histogram
from luml.experiments.backends._snapshot import ExperimentSnapshot
from luml.experiments.backends._write_buffer import DEFAULT_FLUSH_INTERVAL
from luml.experiments.backends.data_types import (
    AnnotationKind,
    AnnotationRecord,
    AnnotationSummary,
    AnnotationValueType,
    AttachmentRecord,
    BatchEvalRecord,
    DistributionPanel,
    DistributionPoint,
    EvalColumns,
    EvalRecord,
    EvalTypedColumns,
    Experiment,
    ExperimentData,
    FileNode,
    Group,
    MediaItem,
    MediaPanel,
    MetricBuckets,
    MetricCatalog,
    MetricTimes,
    Model,
    PaginatedResponse,
    RunStatus,
    SpanRecord,
    TraceColumns,
    TraceDetails,
    TraceRecord,
    TraceState,
    TraceTypedColumns,
)
from luml.experiments.checkpoints import Checkpoint


class Backend(ABC):
    @abstractmethod
    def __init__(
        self, config: str, flush_interval: float = DEFAULT_FLUSH_INTERVAL
    ) -> None:
        pass

    @abstractmethod
    def initialize_experiment(
        self,
        experiment_id: str,
        group: str,
        name: str | None = None,
        tags: list[str] | None = None,
        description: str | None = None,
        source: str | None = None,
    ) -> None:
        pass

    @abstractmethod
    def log_static(self, experiment_id: str, key: str, value: Any) -> None:  # noqa: ANN401
        pass

    @abstractmethod
    def log_dynamic(
        self, experiment_id: str, key: str, value: int | float, step: int | None = None
    ) -> None:
        pass

    @abstractmethod
    def log_attachment(
        self,
        experiment_id: str,
        name: str,
        data: Any,  # noqa: ANN401
        binary: bool = False,  # noqa: ANN401
    ) -> None:
        pass

    @abstractmethod
    def log_span(
        self,
        experiment_id: str,
        trace_id: str,
        span_id: str,
        name: str,
        start_time_unix_nano: int,
        end_time_unix_nano: int,
        parent_span_id: str | None = None,
        kind: int = 0,
        status_code: int = 0,
        status_message: str | None = None,
        attributes: dict[str, Any] | None = None,  # noqa: ANN401
        events: list[dict[str, Any]] | None = None,  # noqa: ANN401
        links: list[dict[str, Any]] | None = None,  # noqa: ANN401
        trace_flags: int = 0,
    ) -> None:
        pass

    @abstractmethod
    def log_eval_sample(
        self,
        experiment_id: str,
        eval_id: str,
        dataset_id: str,
        inputs: dict[str, Any],  # noqa: ANN401
        outputs: dict[str, Any] | None = None,  # noqa: ANN401
        references: dict[str, Any] | None = None,  # noqa: ANN401
        scores: dict[str, Any] | None = None,  # noqa: ANN401
        metadata: dict[str, Any] | None = None,  # noqa: ANN401
    ) -> None:
        pass

    @abstractmethod
    def link_eval_sample_to_trace(
        self,
        experiment_id: str,
        eval_dataset_id: str,
        eval_id: str,
        trace_id: str,
    ) -> None:
        pass

    @abstractmethod
    def get_experiment_data(self, experiment_id: str) -> ExperimentData:
        pass

    @abstractmethod
    def get_attachment(self, experiment_id: str, name: str) -> bytes:
        pass

    @abstractmethod
    def list_attachments(self, experiment_id: str) -> list[AttachmentRecord]:
        pass

    @abstractmethod
    def list_attachments_tree(
        self, experiment_id: str, parent_path: str | None = None
    ) -> list[FileNode]:
        pass

    @abstractmethod
    def list_experiments(self) -> list[Experiment]:
        pass

    @abstractmethod
    def get_experiment(self, experiment_id: str) -> Experiment | None:
        pass

    @abstractmethod
    def delete_experiment(self, experiment_id: str) -> None:
        pass

    @abstractmethod
    def update_experiment(
        self,
        experiment_id: str,
        name: str | None = None,
        description: str | None = None,
        tags: list[str] | None = None,
    ) -> Experiment | None:
        pass

    def record_heartbeat(self, experiment_id: str) -> None:
        raise NotImplementedError

    def get_run_status(self, experiment_id: str) -> RunStatus | None:
        raise NotImplementedError

    def log_checkpoint(
        self, experiment_id: str, path: str, step: int | None, fmt: str | None
    ) -> None:
        raise NotImplementedError

    def get_checkpoints(self, experiment_id: str) -> list[Checkpoint]:
        return []

    def find_experiment(self, identifier: str) -> Experiment | None:
        return self.get_experiment(identifier)

    def record_rerun(
        self,
        experiment_id: str,
        parent_id: str,
        parent_name: str,
        checkpoint: Checkpoint,
        source: Experiment | None,
    ) -> None:
        raise NotImplementedError

    def get_rerun(self, experiment_id: str) -> dict[str, Any] | None:
        return None

    def get_reruns(self, experiment_id: str) -> list[dict[str, Any]]:
        return []

    def log_media(
        self,
        experiment_id: str,
        key: str,
        kind: str,
        data: bytes | str | Path,
        step: int | None,
        item: str,
    ) -> None:
        raise NotImplementedError

    def get_media_panels(self, experiment_id: str) -> list[MediaPanel]:
        return []

    def get_media_items(self, experiment_id: str, key: str) -> list[MediaItem]:
        return []

    def log_distributions(
        self,
        experiment_id: str,
        histograms: dict[str, Histogram],
        step: int | None,
        *,
        minimum_step: int = -(2**63),
    ) -> None:
        raise NotImplementedError

    def get_distribution_panels(self, experiment_id: str) -> list[DistributionPanel]:
        return []

    def get_distribution_points(
        self, experiment_id: str, key: str
    ) -> list[DistributionPoint]:
        return []

    def get_metric_panel_keys(self, experiment_id: str) -> list[str]:
        return [metric.key for metric in self.get_metric_catalog(experiment_id).metrics]

    def get_layout(
        self, scope: Literal["experiment", "group"], scope_id: str
    ) -> dict[str, Any] | None:
        raise NotImplementedError

    def set_layout(
        self,
        scope: Literal["experiment", "group"],
        scope_id: str,
        layout: dict[str, Any] | None,
    ) -> None:
        raise NotImplementedError

    @abstractmethod
    def get_experiment_metadata(self, experiment_id: str) -> dict[str, Any]:
        pass

    @abstractmethod
    def set_experiment_metadata(
        self, experiment_id: str, metadata: dict[str, Any]
    ) -> None:
        pass

    @abstractmethod
    def update_experiment_metadata(
        self, experiment_id: str, updates: dict[str, Any]
    ) -> dict[str, Any]:
        pass

    @abstractmethod
    def get_experiment_upload_status(self, experiment_id: str) -> str:
        pass

    @abstractmethod
    def set_experiment_upload_status(self, experiment_id: str, status: str) -> None:
        pass

    @abstractmethod
    def set_remote_artifact(
        self, local_type: str, local_id: str, orbit_id: str, artifact_id: str
    ) -> None:
        pass

    @abstractmethod
    def get_remote_artifact(
        self, local_type: str, local_id: str, orbit_id: str
    ) -> str | None:
        pass

    @abstractmethod
    def delete_remote_artifact(
        self,
        local_type: str,
        local_id: str,
        orbit_id: str,
        *,
        expected_artifact_id: str | None = None,
    ) -> None:
        pass

    @abstractmethod
    def create_group(
        self,
        name: str,
        description: str | None = None,
        tags: list[str] | None = None,
    ) -> Group:
        pass

    @abstractmethod
    def update_group(
        self,
        group_id: str,
        name: str | None = None,
        description: str | None = None,
        tags: list[str] | None = None,
    ) -> Group | None:
        pass

    @abstractmethod
    def delete_group(self, group_id: str) -> None:
        pass

    @abstractmethod
    def list_groups(self) -> list[Group]:
        pass

    @abstractmethod
    def get_group(self, group_id: str) -> Group | None:
        pass

    @abstractmethod
    def list_groups_pagination(
        self,
        limit: int = 20,
        cursor_str: str | None = None,
        sort_by: str = "created_at",
        order: str = "desc",
        search: str | None = None,
    ) -> PaginatedResponse[Group]:
        pass

    @abstractmethod
    def list_group_experiments_pagination(
        self,
        group_id: str,
        limit: int = 20,
        cursor_str: str | None = None,
        sort_by: str = "created_at",
        order: Literal["asc", "desc"] = "desc",
        search: str | None = None,
        json_sort_column: Literal["static_params", "dynamic_params"] | None = None,
    ) -> PaginatedResponse[Experiment]:
        pass

    @abstractmethod
    def list_groups_experiments_pagination(
        self,
        group_ids: list[str],
        limit: int = 20,
        cursor_str: str | None = None,
        sort_by: str = "created_at",
        order: Literal["asc", "desc"] = "desc",
        search: str | None = None,
        json_sort_column: Literal["static_params", "dynamic_params"] | None = None,
    ) -> PaginatedResponse[Experiment]:
        pass

    @abstractmethod
    def get_group_experiments_static_params_keys(self, group_id: str) -> list[str]:
        pass

    @abstractmethod
    def get_group_experiments_dynamic_metrics_keys(self, group_id: str) -> list[str]:
        pass

    @abstractmethod
    def resolve_experiment_sort_column(self, group_id: str, sort_by: str) -> str | None:
        pass

    @abstractmethod
    def resolve_groups_experiment_sort_column(
        self, group_ids: list[str], sort_by: str
    ) -> str | None:
        pass

    @abstractmethod
    def list_experiment_models(self, experiment_id: str) -> list[Model]:
        pass

    @abstractmethod
    def end_experiment(self, experiment_id: str) -> None:
        pass

    @abstractmethod
    def fail_experiment(self, experiment_id: str) -> None:
        pass

    @abstractmethod
    def log_model(
        self,
        experiment_id: str,
        model_path: str,
        name: str | None = None,
        tags: list[str] | None = None,
        source: str | None = None,
        description: str | None = None,
    ) -> tuple[Model, str]:
        pass

    @abstractmethod
    def get_models(self, experiment_id: str) -> list[Model]:
        pass

    @abstractmethod
    def get_model(self, model_id: str) -> Model:
        pass

    @abstractmethod
    def get_model_card(self, model_id: str) -> bytes:
        pass

    @abstractmethod
    def update_model(
        self,
        model_id: str,
        name: str | None = None,
        tags: list[str] | None = None,
        description: str | None = None,
    ) -> Model | None:
        pass

    @abstractmethod
    def delete_model(self, model_id: str) -> None:
        pass

    @abstractmethod
    def export_experiment_db(self, experiment_id: str) -> _BaseFile:
        pass

    @abstractmethod
    def snapshot_experiment(
        self, experiment_id: str
    ) -> AbstractContextManager[ExperimentSnapshot]:
        pass

    @abstractmethod
    def export_attachments(
        self, experiment_id: str
    ) -> tuple[_BaseFile, _BaseFile] | None:
        pass

    @abstractmethod
    def get_experiment_metric_history(
        self, experiment_id: str, key: str
    ) -> list[dict[str, Any]]:
        pass

    @abstractmethod
    def get_experiment_traces(
        self,
        experiment_id: str,
        limit: int = 20,
        cursor_str: str | None = None,
        sort_by: Literal[
            "execution_time", "span_count", "created_at"
        ] = "execution_time",
        order: Literal["asc", "desc"] = "desc",
        search: str | None = None,
        filters: list[str] | None = None,
        states: list[TraceState] | None = None,
    ) -> PaginatedResponse[TraceRecord]:
        pass

    @abstractmethod
    def get_experiment_traces_all(
        self,
        experiment_id: str,
        sort_by: str = "execution_time",
        order: Literal["asc", "desc"] = "desc",
        search: str | None = None,
        filters: list[str] | None = None,
        states: list[TraceState] | None = None,
    ) -> list[TraceRecord]:
        pass

    @abstractmethod
    def get_trace(self, experiment_id: str, trace_id: str) -> TraceDetails | None:
        pass

    def get_trace_structure(
        self, experiment_id: str, trace_id: str
    ) -> TraceDetails | None:
        """The trace's span tree without span payloads, or None if the trace does not
        exist.

        `attributes`, `events`, `links` and `status_message` are None on every span.
        None here means "not loaded", not "empty": `get_span` loads one span's payload.
        """
        trace = self.get_trace(experiment_id, trace_id)
        if trace is None:
            return None
        return TraceDetails(
            trace_id=trace.trace_id,
            spans=[
                dataclasses.replace(
                    span,
                    status_message=None,
                    attributes=None,
                    events=None,
                    links=None,
                )
                for span in trace.spans
            ],
        )

    def get_span(
        self, experiment_id: str, trace_id: str, span_id: str
    ) -> SpanRecord | None:
        """One span with its full payload and annotation count, or None if the trace
        has no span with this id."""
        trace = self.get_trace(experiment_id, trace_id)
        if trace is None:
            return None
        return next((span for span in trace.spans if span.span_id == span_id), None)

    @abstractmethod
    def check_experiments_exists(self, experiment_ids: list[str]) -> None:
        pass

    @abstractmethod
    def get_eval(self, experiment_id: str, eval_id: str) -> EvalRecord | None:
        pass

    @abstractmethod
    def get_experiment_evals(
        self,
        experiment_id: str,
        limit: int = 20,
        cursor_str: str | None = None,
        sort_by: str = "created_at",
        order: Literal["asc", "desc"] = "desc",
        dataset_id: str | None = None,
        json_sort_column: str | None = None,
        search: str | None = None,
        filters: list[str] | None = None,
    ) -> PaginatedResponse[EvalRecord]:
        pass

    @abstractmethod
    def get_experiment_evals_all(
        self,
        experiment_id: str,
        sort_by: str = "created_at",
        order: Literal["asc", "desc"] = "desc",
        dataset_id: str | None = None,
        json_sort_column: str | None = None,
        search: str | None = None,
        filters: list[str] | None = None,
    ) -> list[EvalRecord]:
        pass

    @abstractmethod
    def get_batch_experiment_evals(
        self,
        experiment_ids: list[str],
        limit: int = 20,
        cursor_str: str | None = None,
        dataset_id: str | None = None,
        search: str | None = None,
        filters: list[str] | None = None,
        score: str | None = None,
        order: Literal["asc", "desc"] = "asc",
    ) -> PaginatedResponse[BatchEvalRecord]:
        pass

    @abstractmethod
    def get_experiment_eval_columns(
        self, experiment_id: str, dataset_id: str | None = None
    ) -> EvalColumns:
        pass

    @abstractmethod
    def get_experiment_eval_typed_columns(
        self, experiment_id: str, dataset_id: str | None = None
    ) -> EvalTypedColumns:
        pass

    @abstractmethod
    def get_experiment_trace_columns(self, experiment_id: str) -> TraceColumns:
        pass

    @abstractmethod
    def get_experiment_trace_typed_columns(
        self, experiment_id: str
    ) -> TraceTypedColumns:
        pass

    @abstractmethod
    def get_experiment_eval_dataset_ids(self, experiment_id: str) -> list[str]:
        pass

    @abstractmethod
    def resolve_evals_sort_column(self, experiment_id: str, sort_by: str) -> str | None:
        pass

    @abstractmethod
    def log_eval_annotation(
        self,
        experiment_id: str,
        dataset_id: str,
        eval_id: str,
        name: str,
        annotation_kind: AnnotationKind,
        value_type: AnnotationValueType,
        value: int | bool | str,
        user: str,
        rationale: str | None = None,
    ) -> AnnotationRecord:
        pass

    @abstractmethod
    def get_eval_annotations(
        self, experiment_id: str, dataset_id: str, eval_id: str
    ) -> list[AnnotationRecord]:
        pass

    @abstractmethod
    def log_span_annotation(
        self,
        experiment_id: str,
        trace_id: str,
        span_id: str,
        name: str,
        annotation_kind: AnnotationKind,
        value_type: AnnotationValueType,
        value: int | bool | str,
        user: str,
        rationale: str | None = None,
    ) -> AnnotationRecord:
        pass

    @abstractmethod
    def get_span_annotations(
        self, experiment_id: str, trace_id: str, span_id: str
    ) -> list[AnnotationRecord]:
        pass

    @abstractmethod
    def update_annotation(
        self,
        experiment_id: str,
        annotation_id: str,
        target: Literal["eval", "span"],
        value: int | bool | str | None = None,
        rationale: str | None = None,
    ) -> AnnotationRecord:
        pass

    @abstractmethod
    def delete_annotation(
        self, experiment_id: str, annotation_id: str, target: Literal["eval", "span"]
    ) -> None:
        pass

    @abstractmethod
    def get_eval_annotation_summary(
        self, experiment_id: str, dataset_id: str
    ) -> AnnotationSummary:
        pass

    @abstractmethod
    def get_trace_annotation_summary(
        self, experiment_id: str, trace_id: str
    ) -> AnnotationSummary:
        pass

    @abstractmethod
    def get_all_traces_annotation_summary(
        self, experiment_id: str
    ) -> AnnotationSummary:
        pass

    @abstractmethod
    def get_experiment_ddl_version(self, experiment_id: str) -> int:
        pass

    @abstractmethod
    def get_metric_catalog(self, experiment_id: str) -> MetricCatalog:
        pass

    def get_first_metric_time_ms(self, experiment_id: str) -> int | None:
        raise NotImplementedError

    def get_timed_metric_buckets(
        self,
        experiment_id: str,
        key: str,
        level: int,
        start_step: int | None = None,
        end_step: int | None = None,
    ) -> tuple[MetricBuckets, MetricTimes]:
        raise NotImplementedError

    @abstractmethod
    def get_metric_buckets(
        self,
        experiment_id: str,
        key: str,
        level: int,
        start_step: int | None = None,
        end_step: int | None = None,
    ) -> MetricBuckets:
        pass

    @abstractmethod
    def get_evals_average_scores(
        self,
        experiment_id: str,
        dataset_id: str | None = None,
        search: str | None = None,
        filters: list[str] | None = None,
    ) -> dict[str, float]:
        pass

    @abstractmethod
    def get_traces_annotation_summaries(
        self, experiment_id: str, trace_ids: list[str]
    ) -> dict[str, AnnotationSummary]:
        pass

    @abstractmethod
    def validate_experiments_search(self, search: str | None = None) -> None:
        pass

    @abstractmethod
    def validate_evals_filter(self, search: str | None = None) -> None:
        pass

    @abstractmethod
    def validate_traces_filter(self, search: str | None = None) -> None:
        pass

    @abstractmethod
    def get_evals_annotation_summaries(
        self, experiment_id: str, eval_ids: list[str]
    ) -> dict[str, AnnotationSummary]:
        pass
