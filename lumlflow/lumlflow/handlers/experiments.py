import re
from collections import defaultdict
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import asdict
from math import ceil
from pathlib import Path, PureWindowsPath
from typing import cast

from luml.experiments.backends import SQLiteBackend
from luml.experiments.backends._exceptions import (
    ExperimentReaderTooOldError,
    InvalidBucketLevelError,
    TooManyBucketsError,
)
from luml.experiments.backends.data_types import DistributionPoint, MediaItem, RunStatus
from luml.experiments.backends.data_types import TraceState as SdkTraceState
from luml.experiments.backends.metric_store import MAX_BUCKET_LEVEL
from luml.experiments.tracker import ExperimentTracker

from lumlflow.infra.exceptions import ApplicationError, CodedError, NotFound
from lumlflow.schemas.annotations import AnnotationSummary
from lumlflow.schemas.base import SortOrder
from lumlflow.schemas.experiments import (
    AttachmentRecord,
    BatchEval,
    CheckpointInfo,
    Eval,
    EvalColumns,
    EvalTypedColumns,
    Experiment,
    ExperimentDetails,
    ExperimentMetricHistory,
    ExperimentStatus,
    FileNode,
    MetricBucket,
    MetricBuckets,
    MetricBucketSeries,
    MetricBucketsRequest,
    MetricCatalog,
    MetricPoint,
    MetricSummary,
    PaginatedBatchEvals,
    PaginatedEvals,
    PaginatedTraces,
    Rerun,
    RerunLink,
    SearchValidationResult,
    Span,
    Trace,
    TraceColumns,
    TraceDetails,
    TracesSortBy,
    TraceState,
    TraceTypedColumns,
    UpdateExperiment,
)
from lumlflow.schemas.layouts import ExperimentLayout, UpdateLayout
from lumlflow.schemas.models import Model
from lumlflow.settings import get_tracker

# A chart request is tens of keys at ~2,000 buckets; this bound keeps a
# response under ~10 MB so a runaway request cannot exhaust server memory.
MAX_BUCKETS_PER_REQUEST = 200_000


@contextmanager
def _metric_read_errors() -> Generator[None, None, None]:
    try:
        yield
    except ExperimentReaderTooOldError as e:
        raise CodedError("needs-newer-reader", e.message, status_code=409) from e
    except InvalidBucketLevelError as e:
        raise CodedError("invalid-level", e.message, status_code=422) from e
    except TooManyBucketsError as e:
        raise CodedError("too-many-buckets", e.message, status_code=422) from e
    except ApplicationError:
        raise
    except Exception as e:
        raise ApplicationError(str(e), status_code=500) from e


class ExperimentsHandler:
    def __init__(self, tracker: ExperimentTracker | None = None) -> None:
        self.tracker = tracker or get_tracker()

    def get_experiment(self, experiment_id: str) -> ExperimentDetails:
        experiment = self.tracker.get_experiment_record(experiment_id)
        if not experiment:
            raise NotFound("Experiment not found")

        try:
            models = self.tracker.get_models(experiment_id)
            parent = self.tracker.get_rerun(experiment_id)
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

        return ExperimentDetails(
            id=experiment.id,
            name=experiment.name,
            status=ExperimentStatus(experiment.status),
            group_id=experiment.group_id or "",
            created_at=experiment.created_at,
            duration=experiment.duration,
            description=experiment.description,
            tags=experiment.tags,
            static_params=experiment.static_params,
            dynamic_params=experiment.dynamic_params,
            metadata=experiment.metadata,
            group_name=experiment.group_name,
            source=experiment.source if hasattr(experiment, "source") else "",
            models=[Model.model_validate(m) for m in models],
            rerun=RerunLink.model_validate(parent) if parent else None,
        )

    def get_reruns(self, experiment_id: str) -> list[RerunLink]:
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")
        return [
            RerunLink.model_validate(run)
            for run in self.tracker.get_reruns(experiment_id)
        ]

    def get_run_status(self, experiment_id: str) -> RunStatus:
        with _metric_read_errors():
            status = self.tracker.get_run_status(experiment_id)
        if status is None:
            raise NotFound("Experiment not found")
        return status

    def get_layout(self, experiment_id: str) -> ExperimentLayout:
        experiment = self.tracker.get_experiment_record(experiment_id)
        if not experiment:
            raise NotFound("Experiment not found")
        return ExperimentLayout(
            group_id=experiment.group_id or "",
            group_name=experiment.group_name or "",
            group_layout=self.tracker.get_group_layout(experiment.group_id)
            if experiment.group_id
            else None,
            layout=self.tracker.get_experiment_layout(experiment_id),
        )

    def set_layout(self, experiment_id: str, body: UpdateLayout) -> None:
        try:
            self.tracker.set_experiment_layout(
                experiment_id, body.model_dump()["layout"]
            )
        except ValueError as exc:
            raise NotFound("Experiment not found") from exc

    def delete_experiment(self, experiment_id: str) -> None:
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")

        models = self.tracker.get_models(experiment_id)

        if models and len(models) > 0:
            raise ApplicationError(
                "Cannot delete an experiment that has linked models", status_code=409
            )

        try:
            self.tracker.delete_experiment(experiment_id)
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

    def get_experiment_metric_history(
        self, experiment_id: str, key: str, max_points: int = 1000
    ) -> ExperimentMetricHistory:
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")
        try:
            raw = self.tracker.get_experiment_metric_history(experiment_id, key)
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

        subsampled = False

        if len(raw) > max_points:
            step = ceil(len(raw) / max_points)
            raw = raw[::step]
            subsampled = True

        return ExperimentMetricHistory(
            experiment_id=experiment_id,
            key=key,
            subsampled=subsampled,
            history=[MetricPoint(**p) for p in raw],
        )

    def get_metric_catalog(
        self, experiment_id: str, *, logged: bool = False
    ) -> MetricCatalog:
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")
        with _metric_read_errors():
            catalog = self.tracker.get_metric_catalog(experiment_id)
            media = []
            distributions = []
            checkpoints = []
            parent = None
            if logged:
                parent = self.tracker.get_rerun(experiment_id)
                checkpoints = self.tracker.get_checkpoints(experiment_id)
                distributions = self.tracker.get_distribution_panels(experiment_id)
                media = self.tracker.get_media_panels(experiment_id)
                keys = self.tracker.get_metric_panel_keys(experiment_id)
                order = {key: i for i, key in enumerate(keys)}
                catalog.metrics.sort(
                    key=lambda metric: order.get(metric.key, len(keys))
                )
        result = MetricCatalog(
            revision=catalog.revision,
            bucket_min_level=catalog.bucket_min_level,
            bucket_max_level=catalog.bucket_max_level,
            skipped_rows=catalog.skipped_rows,
            metrics=[MetricSummary(**asdict(metric)) for metric in catalog.metrics],
        )

        if distributions:
            result.distributions = distributions
        if media:
            result.media = media
        if parent:
            result.rerun = Rerun.model_validate(parent)
        if checkpoints:
            by_step: dict[int, list[RerunLink]] = defaultdict(list)
            for run in self.get_reruns(experiment_id):
                by_step[run.step].append(run)
            result.checkpoints = [
                CheckpointInfo(**asdict(c), exists=c.exists, reruns=by_step[c.step])
                for c in checkpoints
            ]
        return result

    def get_media_items(self, experiment_id: str, key: str) -> list[MediaItem]:
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")
        with _metric_read_errors():
            return self.tracker.get_media_items(experiment_id, key)

    def get_distribution_points(
        self, experiment_id: str, key: str
    ) -> list[DistributionPoint]:
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")
        with _metric_read_errors():
            return self.tracker.get_distribution_points(experiment_id, key)

    def get_metric_buckets(
        self, experiment_id: str, request: MetricBucketsRequest
    ) -> MetricBuckets:
        experiment = self.tracker.get_experiment_record(experiment_id)
        if not experiment:
            raise NotFound("Experiment not found")
        response = MetricBuckets(level=request.level, series=[])
        total_buckets = 0
        with _metric_read_errors():
            # Checked up front so an empty key list still rejects a bad level.
            if not 0 <= request.level <= MAX_BUCKET_LEVEL:
                raise InvalidBucketLevelError(request.level, MAX_BUCKET_LEVEL)
            if request.include_time:
                response.start_ms = (
                    int(experiment.created_at.timestamp() * 1000)
                    if experiment.created_at is not None
                    else self.tracker.get_first_metric_time_ms(experiment_id)
                )
            for key in dict.fromkeys(request.keys):
                logged_ms = None
                if request.include_time:
                    result, logged_ms = self.tracker.get_timed_metric_buckets(
                        experiment_id,
                        key,
                        request.level,
                        request.start_step,
                        request.end_step,
                    )
                else:
                    result = self.tracker.get_metric_buckets(
                        experiment_id,
                        key,
                        level=request.level,
                        start_step=request.start_step,
                        end_step=request.end_step,
                    )
                total_buckets += len(result.buckets)
                if total_buckets > MAX_BUCKETS_PER_REQUEST:
                    raise TooManyBucketsError(MAX_BUCKETS_PER_REQUEST)
                series = MetricBucketSeries(
                    key=key,
                    first_step=result.first_step,
                    last_step=result.last_step,
                    buckets=[
                        MetricBucket(**asdict(bucket)) for bucket in result.buckets
                    ],
                    skipped_rows=result.skipped_rows,
                )
                if logged_ms is not None:
                    series.logged_ms = logged_ms
                response.series.append(series)
        return response

    def get_experiment_traces(
        self,
        experiment_id: str,
        limit: int = 20,
        cursor: str | None = None,
        sort_by: TracesSortBy = TracesSortBy.EXECUTION_TIME,
        order: SortOrder = SortOrder.DESC,
        search: str | None = None,
        filters: list[str] | None = None,
        states: list[TraceState] | None = None,
    ) -> PaginatedTraces:
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")

        try:
            sdk_states = [SdkTraceState(s.value) for s in states] if states else None
            result = self.tracker.get_experiment_traces(
                experiment_id,
                limit=limit,
                cursor_str=cursor,
                sort_by=sort_by.value,
                order=order.value,
                search=search,
                filters=filters,
                states=sdk_states,
            )
        except ValueError as e:
            raise ApplicationError(str(e), status_code=400) from e
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

        trace_ids = [t.trace_id for t in result.items]
        summaries = self.tracker.get_traces_annotation_summaries(
            experiment_id, trace_ids
        )

        traces = []
        for t in result.items:
            trace = Trace.model_validate(t)
            summary = summaries.get(t.trace_id)
            if summary is not None:
                trace.annotations = AnnotationSummary.model_validate(summary)
            traces.append(trace)

        return PaginatedTraces(
            items=traces,
            cursor=result.cursor,
        )

    def get_experiment_traces_all(
        self,
        experiment_id: str,
        sort_by: TracesSortBy = TracesSortBy.EXECUTION_TIME,
        order: SortOrder = SortOrder.DESC,
        search: str | None = None,
        filters: list[str] | None = None,
        states: list[TraceState] | None = None,
    ) -> list[Trace]:
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")

        try:
            sdk_states = [SdkTraceState(s.value) for s in states] if states else None
            result = self.tracker.get_experiment_traces_all(
                experiment_id,
                sort_by=sort_by.value,
                order=order.value,
                search=search,
                filters=filters,
                states=sdk_states,
            )
        except ValueError as e:
            raise ApplicationError(str(e), status_code=400) from e
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

        traces = []
        for t in result:
            trace = Trace.model_validate(t)
            if t.annotations is not None:
                trace.annotations = AnnotationSummary.model_validate(t.annotations)
            traces.append(trace)

        return traces

    def get_trace(
        self, experiment_id: str, trace_id: str, *, payloads: bool = True
    ) -> TraceDetails:
        """Without `payloads` the spans carry no attributes, events, links or
        status message; `get_span` loads one span in full."""
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")

        read_trace = (
            self.tracker.get_trace if payloads else self.tracker.get_trace_structure
        )
        try:
            result = read_trace(experiment_id, trace_id)
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

        if result is None:
            raise NotFound("Trace not found")

        summary = self.tracker.get_trace_annotation_summary(experiment_id, trace_id)

        return TraceDetails(
            trace_id=result.trace_id,
            spans=[Span.model_validate(s) for s in result.spans],
            annotations=AnnotationSummary.model_validate(summary),
        )

    def get_span(self, experiment_id: str, trace_id: str, span_id: str) -> Span:
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")

        try:
            result = self.tracker.get_span(experiment_id, trace_id, span_id)
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

        if result is None:
            raise NotFound("Span not found")

        return Span.model_validate(result)

    def get_eval(self, experiment_id: str, eval_id: str) -> Eval:
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")

        try:
            result = self.tracker.get_eval(experiment_id, eval_id)
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

        if result is None:
            raise NotFound("Eval not found")

        eval_summaries = self.tracker.get_evals_annotation_summaries(
            experiment_id, [eval_id]
        )
        annotations_summary = None
        if eval_summaries:
            annotations_summary = eval_summaries.get(eval_id) or next(
                iter(eval_summaries.values()), None
            )

        eval_rec = Eval.model_validate(result)

        if annotations_summary is not None:
            eval_rec.annotations = AnnotationSummary.model_validate(annotations_summary)

        return eval_rec

    def get_experiment_evals(
        self,
        experiment_id: str,
        limit: int = 20,
        cursor: str | None = None,
        sort_by: str = "created_at",
        order: SortOrder = SortOrder.DESC,
        dataset_id: str | None = None,
        search: str | None = None,
        filters: list[str] | None = None,
    ) -> PaginatedEvals:
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")

        try:
            json_sort_column = self.tracker.resolve_evals_sort_column(
                experiment_id, sort_by
            )
        except ValueError as e:
            raise ApplicationError(str(e), status_code=400) from e

        try:
            result = self.tracker.get_experiment_evals(
                experiment_id,
                limit=limit,
                cursor_str=cursor,
                sort_by=sort_by,
                order=order.value,
                dataset_id=dataset_id,
                json_sort_column=json_sort_column,
                search=search,
                filters=filters,
            )
        except ValueError as e:
            raise ApplicationError(str(e), status_code=400) from e
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

        return PaginatedEvals(
            items=[Eval.model_validate(e) for e in result.items],
            cursor=result.cursor,
        )

    def get_experiment_evals_for_compare(
        self,
        experiment_ids: list[str],
        limit: int = 20,
        cursor: str | None = None,
        dataset_id: str | None = None,
        search: str | None = None,
        filters: list[str] | None = None,
        score: str | None = None,
        order: SortOrder = SortOrder.ASC,
    ) -> PaginatedBatchEvals:
        try:
            self.tracker.check_experiments_exists(experiment_ids)
        except ValueError as e:
            raise NotFound(str(e)) from e

        try:
            result = self.tracker.get_batch_experiment_evals(
                experiment_ids,
                limit=limit,
                cursor_str=cursor,
                dataset_id=dataset_id,
                score=score,
                order=order.value,
                search=search,
                filters=filters,
            )
        except ValueError as e:
            raise ApplicationError(str(e), status_code=400) from e
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

        return PaginatedBatchEvals(
            items=[BatchEval.model_validate(e) for e in result.items],
            cursor=result.cursor,
        )

    def get_experiment_evals_all(
        self,
        experiment_id: str,
        sort_by: str = "created_at",
        order: SortOrder = SortOrder.DESC,
        dataset_id: str | None = None,
        search: str | None = None,
        filters: list[str] | None = None,
    ) -> list[Eval]:
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")

        try:
            json_sort_column = self.tracker.resolve_evals_sort_column(
                experiment_id, sort_by
            )

        except ValueError as e:
            raise ApplicationError(str(e), status_code=400) from e

        try:
            result = self.tracker.get_experiment_evals_all(
                experiment_id,
                sort_by=sort_by,
                order=order.value,
                dataset_id=dataset_id,
                json_sort_column=json_sort_column,
                search=search,
                filters=filters,
            )
        except ValueError as e:
            raise ApplicationError(str(e), status_code=400) from e
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

        return [Eval.model_validate(e) for e in result]

    def get_experiment_eval_dataset_ids(self, experiment_id: str) -> list[str]:
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")

        try:
            return self.tracker.get_experiment_eval_dataset_ids(experiment_id)
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

    def get_experiment_trace_columns(self, experiment_id: str) -> TraceColumns:
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")

        try:
            result = self.tracker.get_experiment_trace_columns(experiment_id)
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

        return TraceColumns.model_validate(result)

    def get_experiment_trace_typed_columns(
        self, experiment_id: str
    ) -> TraceTypedColumns:
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")

        try:
            result = self.tracker.get_experiment_trace_typed_columns(experiment_id)
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

        return TraceTypedColumns.model_validate(result)

    def get_experiment_eval_typed_columns(
        self, experiment_id: str, dataset_id: str | None = None
    ) -> EvalTypedColumns:
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")

        try:
            result = self.tracker.get_experiment_eval_typed_columns(
                experiment_id, dataset_id
            )
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

        return EvalTypedColumns.model_validate(result)

    def get_experiment_eval_columns(
        self, experiment_id: str, dataset_id: str | None = None
    ) -> EvalColumns:
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")

        try:
            result = self.tracker.get_experiment_eval_columns(experiment_id, dataset_id)
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

        return EvalColumns.model_validate(result)

    def get_experiment_eval_average_scores(
        self,
        experiment_id: str,
        dataset_id: str | None = None,
        search: str | None = None,
        filters: list[str] | None = None,
    ) -> dict[str, float]:
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")

        try:
            return self.tracker.get_experiment_evals_average_scores(
                experiment_id, dataset_id, search, filters
            )
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

    def update_experiment(
        self, experiment_id: str, body: UpdateExperiment
    ) -> Experiment:
        try:
            experiment = self.tracker.update_experiment(
                experiment_id,
                name=body.name,
                description=body.description,
                tags=body.tags,
            )
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

        if not experiment:
            raise NotFound("Experiment not found")

        return Experiment.model_validate(experiment)

    def get_attachment(self, experiment_id: str, file_path: str) -> bytes:
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")
        try:
            return self.tracker.get_attachment(file_path, experiment_id=experiment_id)
        except ValueError as e:
            raise NotFound(str(e)) from e
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

    def attachment_path(self, experiment_id: str, file_path: str) -> Path:
        name = PureWindowsPath(file_path)
        if (
            not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", experiment_id)
            or name.anchor
            or ".." in name.parts
        ):
            raise NotFound("Invalid attachment path")
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")
        try:
            store = cast(SQLiteBackend, self.tracker.backend).base_path.resolve()
            # An experiment folder may link elsewhere in the store, e.g. archive/.
            root = (store / experiment_id / "attachments").resolve()
            path = (root / file_path).resolve()
            if (
                not root.is_relative_to(store)
                or not path.is_relative_to(root)
                or not path.is_file()
            ):
                raise NotFound("Attachment not found")
        except (OSError, RuntimeError, ValueError) as error:
            raise NotFound("Invalid attachment path") from error
        return path

    def list_attachments(self, experiment_id: str) -> list[AttachmentRecord]:
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")

        try:
            result = self.tracker.list_attachments(experiment_id)
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e

        return [AttachmentRecord.model_validate(a) for a in result]

    def list_attachments_tree(
        self, experiment_id: str, parent_path: str | None = None
    ) -> list[FileNode]:
        if not self.tracker.get_experiment_record(experiment_id):
            raise NotFound("Experiment not found")
        try:
            result = self.tracker.list_attachments_tree(
                experiment_id, parent_path=parent_path
            )
        except ValueError as e:
            raise NotFound(str(e)) from e
        except Exception as e:
            raise ApplicationError(str(e), status_code=500) from e
        return [FileNode.model_validate(n) for n in result]

    def validate_evals_filter(
        self, filter_strings: list[str]
    ) -> list[SearchValidationResult]:
        results = []
        for s in filter_strings:
            try:
                self.tracker.validate_evals_filter(s)
                results.append(SearchValidationResult())
            except Exception as e:
                results.append(SearchValidationResult(valid=False, error=str(e)))
        return results

    def validate_traces_filter(
        self, filter_strings: list[str]
    ) -> list[SearchValidationResult]:
        results = []
        for s in filter_strings:
            try:
                self.tracker.validate_traces_filter(s)
                results.append(SearchValidationResult())
            except Exception as e:
                results.append(SearchValidationResult(valid=False, error=str(e)))
        return results
