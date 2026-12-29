import math
import os
from datetime import datetime
from enum import IntEnum, StrEnum
from typing import Annotated, Any, NamedTuple

from luml.experiments.backends.data_types import DistributionPanel, MediaPanel
from pydantic import BaseModel, Field, PlainSerializer, field_validator

from lumlflow.schemas.annotations import AnnotationSummary
from lumlflow.schemas.base import BaseOrmConfig
from lumlflow.schemas.models import Model


class ExperimentStatus(StrEnum):
    ACTIVE = "active"
    COMPLETED = "completed"
    ERROR = "error"


class _ExperimentBase(BaseModel, BaseOrmConfig):
    id: str
    name: str
    status: ExperimentStatus
    duration: float | None = None
    description: str | None = None
    tags: list[str] | None = None
    static_params: dict[str, Any] | None = None
    dynamic_params: dict[str, Any] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    group_name: str | None = None
    group_id: str | None = None
    source: str | None = None

    @field_validator("source", mode="before")
    @classmethod
    def _extract_filename(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return os.path.basename(v) or v


class Experiment(_ExperimentBase): ...


class ExperimentMetaData(BaseModel, BaseOrmConfig):
    name: str
    status: ExperimentStatus
    group_id: str
    tags: list[str] | None = None
    duration: float | None = None
    description: str | None = None
    created_at: datetime


class ExperimentData(BaseModel, BaseOrmConfig):
    experiment_id: str
    metadata: ExperimentMetaData
    static_params: dict[str, Any] | None = None
    dynamic_metrics: dict[str, Any] | None = None
    attachments: dict[str, Any] | None = None


class RerunLink(BaseModel):
    id: str
    name: str
    group_id: str | None
    step: int


class Rerun(RerunLink):
    time_shift_ms: int | None = None
    origin_ms: int | None = None
    copied_ms: dict[str, int] = Field(default_factory=dict)
    previous_shifts: list[tuple[int, int]] = Field(default_factory=list)


class CheckpointInfo(BaseModel):
    step: int
    path: str
    size: int | None
    format: str | None
    logged_ms: int | None
    exists: bool | None
    reruns: list[RerunLink]


class ExperimentDetails(Experiment):
    models: list[Model] | None = None
    rerun: RerunLink | None = None


class UpdateExperiment(BaseModel):
    name: str | None = None
    description: str | None = None
    tags: list[str] | None = None


class ExperimentsSortBy(StrEnum):
    NAME = "name"
    CREATED_AT = "created_at"
    DURATION = "duration"
    MODELS = "models"


class PaginatedExperiments(BaseModel):
    items: list[ExperimentDetails]
    cursor: str | None = None


class MetricPoint(BaseModel):
    value: float
    step: int
    logged_at: datetime | None = None


class ExperimentMetricHistory(BaseModel):
    experiment_id: str
    key: str
    subsampled: bool = False
    history: list[MetricPoint]


def _encode_non_finite(value: float | None) -> float | str | None:
    if value is None or math.isfinite(value):
        return value
    return "Infinity" if value > 0 else "-Infinity"


# JSON has no infinities: they travel as the strings "Infinity" and "-Infinity",
# which Pydantic also parses back to floats.
WireFloat = Annotated[
    float | None, PlainSerializer(_encode_non_finite, when_used="json")
]


class MetricSummary(BaseModel):
    key: str
    first_step: int
    last_step: int
    count: int | None
    min: WireFloat
    max: WireFloat
    # Changes with every committed write to the metric; None where the store does
    # not track it (schema revisions 2 and 3), so a reader must assume a change.
    writes: int | None = None


class MetricCatalog(BaseModel):
    revision: int
    bucket_min_level: int | None
    bucket_max_level: int | None
    skipped_rows: int
    metrics: list[MetricSummary]
    distributions: list[DistributionPanel] = Field(default_factory=list)
    media: list[MediaPanel] = Field(default_factory=list)
    checkpoints: list[CheckpointInfo] = Field(default_factory=list)
    rerun: Rerun | None = None


MAX_KEYS_PER_BUCKET_REQUEST = 1000


class MetricBucketsRequest(BaseModel):
    # Each key is its own read under the tracker lock, and keys without points
    # add nothing to the bucket bound, so the key count needs its own limit.
    keys: list[str] = Field(max_length=MAX_KEYS_PER_BUCKET_REQUEST)
    start_step: int | None = None
    end_step: int | None = None
    level: int
    include_time: bool = False


class MetricBucket(NamedTuple):
    """Sent as a JSON array; `sum` covers finite values only."""

    bucket: int
    first_step: int
    last_step: int
    # Shadows `tuple.count` on purpose: the field names follow the contract.
    count: int
    finite_count: int
    min: WireFloat
    max: WireFloat
    sum: float | None


class MetricBucketSeries(BaseModel):
    key: str
    first_step: int | None
    last_step: int | None
    buckets: list[MetricBucket]
    skipped_rows: int
    logged_ms: list[tuple[int | None, int | None]] | None = None


class MetricBuckets(BaseModel):
    level: int
    series: list[MetricBucketSeries]
    start_ms: int | None = None


class Span(BaseModel, BaseOrmConfig):
    span_id: str
    parent_span_id: str | None = None
    name: str
    kind: int
    dfs_span_type: int
    start_time_unix_nano: int
    end_time_unix_nano: int
    status_code: int | None = None
    status_message: str | None = None
    attributes: dict[str, Any] | None = None
    events: list[dict[str, Any]] | None = None
    links: list[dict[str, Any]] | None = None
    trace_flags: int | None = None
    annotation_count: int = 0


class TraceDetails(BaseModel):
    trace_id: str
    spans: list[Span]
    annotations: AnnotationSummary | None = None


class TracesSortBy(StrEnum):
    EXECUTION_TIME = "execution_time"
    SPAN_COUNT = "span_count"
    CREATED_AT = "created_at"


class TraceState(IntEnum):
    STATE_UNSPECIFIED = 0
    OK = 1
    ERROR = 2
    IN_PROGRESS = 3


class Trace(BaseModel, BaseOrmConfig):
    trace_id: str
    execution_time: float  # nanoseconds
    span_count: int
    created_at: datetime
    state: TraceState = TraceState.STATE_UNSPECIFIED
    evals: list[str] = []
    annotations: AnnotationSummary | None = None


class PaginatedTraces(BaseModel):
    items: list[Trace]
    cursor: str | None = None


class EvalsSortBy(StrEnum):
    CREATED_AT = "created_at"
    UPDATED_AT = "updated_at"
    DATASET_ID = "dataset_id"


class Eval(BaseModel, BaseOrmConfig):
    id: str
    dataset_id: str
    inputs: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    outputs: dict[str, Any] | None = None
    refs: dict[str, Any] | None = None
    scores: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None
    trace_ids: list[str] = []
    annotations: AnnotationSummary | None = None


class BatchEval(Eval):
    experiment_id: str


class PaginatedEvals(BaseModel):
    items: list[Eval]
    cursor: str | None = None


class PaginatedBatchEvals(BaseModel):
    items: list[BatchEval]
    cursor: str | None = None


class ColumnType(StrEnum):
    STRING = "string"
    NUMBER = "number"
    BOOLEAN = "boolean"
    UNKNOWN = "unknown"


class AttachmentRecord(BaseModel, BaseOrmConfig):
    id: str | None
    name: str
    file_path: str
    created_at: datetime


class FileNodeType(StrEnum):
    FILE = "file"
    FOLDER = "folder"


class FileNode(BaseModel, BaseOrmConfig):
    name: str
    type: FileNodeType
    path: str | None = None
    size: int | None = None


class ColumnField(BaseModel, BaseOrmConfig):
    name: str
    type: ColumnType


class EvalColumns(BaseModel, BaseOrmConfig):
    inputs: list[str]
    outputs: list[str]
    refs: list[str]
    scores: list[str]
    metadata: list[str]


class EvalTypedColumns(BaseModel, BaseOrmConfig):
    inputs: list[ColumnField]
    outputs: list[ColumnField]
    refs: list[ColumnField]
    scores: list[ColumnField]
    metadata: list[ColumnField]
    annotations_feedback: list[ColumnField] = []
    annotations_expectations: list[ColumnField] = []


class TraceColumns(BaseModel, BaseOrmConfig):
    attributes: list[str]


class TraceTypedColumns(BaseModel, BaseOrmConfig):
    attributes: list[ColumnField]
    annotations_feedback: list[ColumnField] = []
    annotations_expectations: list[ColumnField] = []


class SearchValidationResult(BaseModel):
    valid: bool = True
    error: str | None = None
