# flake8: noqa: E501
import contextlib
import functools
import importlib
import inspect
import os
import re
import sys
import uuid
import weakref
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from luml.artifacts._base import FileMap
from luml.artifacts.model import ModelReference
from luml.experiments._distributions import (
    Histogram,
    histogram,
    model_distribution_tensors,
    model_histograms,
)
from luml.experiments.backends import Backend, BackendRegistry
from luml.experiments.backends._write_buffer import (
    DEFAULT_FLUSH_INTERVAL,
    check_bindable,
    defer_while_locked,
)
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
from luml.experiments.checkpoints import Checkpoint, checkpoint_size, save_checkpoint
from luml.experiments.utils import metric_step
from luml.utils.naming import generate_random_name

if TYPE_CHECKING:
    from luml.artifacts.experiment import ExperimentReference
    from luml.experiments._system_metrics import SystemMetrics

_FLAVOR_REGISTRY: dict[str, tuple[str, str]] = {
    "function": ("luml.integrations.function.packaging", "save_function"),
    "keras": ("luml.integrations.keras.packaging", "save_keras"),
    "torch": ("luml.integrations.torch.packaging", "save_torch"),
    "transformers": ("luml.integrations.transformers.packaging", "save_transformers"),
    "onnx": ("luml.integrations.onnx.packaging", "save_onnx"),
    "sklearn": ("luml.integrations.sklearn.packaging", "save_sklearn"),
    "xgboost": ("luml.integrations.xgboost.packaging", "save_xgboost"),
    "lightgbm": ("luml.integrations.lightgbm.packaging", "save_lightgbm"),
    "catboost": ("luml.integrations.catboost.packaging", "save_catboost"),
    "langgraph": ("luml.integrations.langgraph.packaging", "save_langgraph"),
    "pydantic_ai": ("luml.integrations.pydantic_ai.packaging", "save_pydantic_ai"),
    "dspy": ("luml.integrations.dspy.packaging", "save_dspy"),
}

_MODULE_PREFIX_TO_FLAVOR: dict[str, str] = {
    "keras": "keras",
    "torch": "torch",
    "transformers": "transformers",
    "onnx": "onnx",
    "sklearn": "sklearn",
    "xgboost": "xgboost",
    "lightgbm": "lightgbm",
    "catboost": "catboost",
    "langgraph": "langgraph",
    "pydantic_ai": "pydantic_ai",
    "dspy": "dspy",
}


class _ActiveExperiment:
    __slots__ = ("id", "samplers")

    def __init__(self) -> None:
        self.id: str | None = None
        self.samplers: dict[str, SystemMetrics] = {}

    def stop_sampling(self, experiment_id: str) -> None:
        if sampler := self.samplers.pop(experiment_id, None):
            sampler.stop()


def _fail_active_experiment(backend: Backend, active: _ActiveExperiment) -> None:
    # A finalizer can run on a thread that is inside the backend's locks.
    if defer_while_locked(functools.partial(_fail_active_experiment, backend, active)):
        return
    for sampler in active.samplers.values():
        sampler.stop()
    if active.id is None:
        return
    with contextlib.suppress(Exception):
        backend.fail_experiment(active.id)
    active.id = None


class ExperimentTracker:
    """
    Local experiment tracking for ML experiments.

    Tracks metrics, parameters, artifacts, and traces for machine learning experiments.
    Supports multiple backend storage options via connection strings.

    Args:
        connection_string: Backend connection string. Format: 'backend://config'.
            Default is 'sqlite://./experiments' for local SQLite storage.
        flush_interval: Seconds between background commits of buffered metrics,
            spans and eval samples. 0 commits every call immediately.
        system_metrics: Sample system-wide CPU utilization (%) and used memory
            (GB) at startup and every 10 seconds. With nvidia-ml-py and an NVIDIA
            GPU, also log average GPU utilization (%) and total used GPU memory
            (GB). Set to False to disable automatic sampling.

    Example:
    ```python
    tracker = ExperimentTracker("sqlite://./my_experiments")
    exp_id = tracker.start_experiment(
        name="my_experiment", group="my_group", tags=["baseline"]
    )
    tracker.log_static("learning_rate", 0.001)
    tracker.log_dynamic("loss", 0.5, step=1)
    tracker.end_experiment(exp_id)
    ```
    """

    def __init__(
        self,
        connection_string: str = "sqlite://./experiments",
        flush_interval: float = DEFAULT_FLUSH_INTERVAL,
        system_metrics: bool = True,
    ) -> None:
        self.backend = self._parse_connection_string(connection_string, flush_interval)
        self._next_model_steps: dict[str, int] = {}
        self._rerun_model_steps: dict[str, dict[str, int]] = {}
        self._active_experiment = _ActiveExperiment()
        self._system_metrics = system_metrics
        weakref.finalize(
            self, _fail_active_experiment, self.backend, self._active_experiment
        )

    @property
    def current_experiment_id(self) -> str | None:
        return self._active_experiment.id

    @current_experiment_id.setter
    def current_experiment_id(self, experiment_id: str | None) -> None:
        self._active_experiment.id = experiment_id

    def __enter__(self) -> "ExperimentTracker":
        return self

    def __exit__(
        self, exc_type: type | None, exc_val: BaseException | None, exc_tb: object
    ) -> None:
        if self.current_experiment_id:
            if exc_type is not None:
                with contextlib.suppress(Exception):
                    self.fail_experiment()
            else:
                self.end_experiment()

    @staticmethod
    def _parse_connection_string(
        connection_string: str, flush_interval: float = DEFAULT_FLUSH_INTERVAL
    ) -> Backend:
        if "://" not in connection_string:
            raise ValueError("Invalid connection string format. Use 'backend://config'")

        backend_type, config = connection_string.split("://", 1)

        backend_class = BackendRegistry.get_backend(backend_type)
        # Backends registered before buffering existed take only `config`.
        if flush_interval == DEFAULT_FLUSH_INTERVAL:
            return backend_class(config)
        return backend_class(config, flush_interval)

    @staticmethod
    def _detect_source() -> str | None:
        main_module = sys.modules.get("__main__")
        if main_module and hasattr(main_module, "__file__") and main_module.__file__:
            return os.path.abspath(main_module.__file__)
        return None

    def check_experiments_exists(self, experiment_ids: list[str]) -> None:
        self.backend.check_experiments_exists(experiment_ids)

    def start_experiment(
        self,
        name: str | None = None,
        group: str = "default",
        experiment_id: str | None = None,
        tags: list[str] | None = None,
    ) -> str:
        """
        Starts a new experiment by initializing it with the backend and setting
        the experiment's metadata.

        Args:
            name (str | None): The name of the experiment. If not provided,
                a random name in the format "adjective-noun-###" will be generated
            group (str): The group to which the experiment belongs. Defaults to
                "default".
            experiment_id (str | None): A unique identifier for the experiment. If not
                provided, a new UUID will be generated as the experiment ID.
            tags (list[str] | None): A list of tags to associate with the experiment.
                Can be None if no tags are necessary.

        Returns:
            str: The experiment ID.

        Raises:
            ValueError: If an experiment with the given ID already exists.

        Example:
        ```python
        tracker = ExperimentTracker()
        exp_id = tracker.start_experiment(
            "image_classification",
            name="baseline_model",
            tags=["resnet", "baseline"]
        )
        ```
        """
        if experiment_id is None:
            experiment_id = str(uuid.uuid4())

        if name is None:
            name = generate_random_name()

        self.backend.initialize_experiment(
            experiment_id, group, name, tags, source=self._detect_source()
        )
        self._activate(experiment_id)
        return experiment_id

    def _activate(self, experiment_id: str) -> None:
        self.current_experiment_id = experiment_id
        with contextlib.suppress(Exception):
            from luml.experiments._system_metrics import SystemMetrics

            sampler = SystemMetrics(self.backend, experiment_id, self._system_metrics)
            sampler.heartbeat(initial=True)
            if self._system_metrics:
                sampler.sample(initial=True)
            sampler.start()
            self._active_experiment.samplers[experiment_id] = sampler

    def end_experiment(self, experiment_id: str | None = None) -> None:
        """
        End an active experiment tracking session.

        Args:
            experiment_id: ID of experiment to end.
            Uses current experiment if not specified.

        Example:
        ```python
        tracker = ExperimentTracker()
        exp_id = tracker.start_experiment(name="my_exp")
        tracker.end_experiment(exp_id)
        ```
        """
        exp_id = experiment_id or self.current_experiment_id
        if exp_id is None:
            raise ValueError("No active experiment to end.")

        self._active_experiment.stop_sampling(exp_id)
        self.backend.end_experiment(exp_id)

        if exp_id == self.current_experiment_id:
            self.current_experiment_id = None

    def fail_experiment(self, experiment_id: str | None = None) -> None:
        """Mark an experiment as failed due to an error or interruption."""
        exp_id = experiment_id or self.current_experiment_id
        if exp_id is None:
            raise ValueError("No active experiment to fail.")

        self._active_experiment.stop_sampling(exp_id)
        self.backend.fail_experiment(exp_id)

        if exp_id == self.current_experiment_id:
            self.current_experiment_id = None

    def log_static(
        self,
        key: str,
        value: Any,  # noqa: ANN401
        experiment_id: str | None = None,
    ) -> None:
        """
        Log static parameters or metadata (values that don't change during training).

        Args:
            key: Parameter name.
            value: Parameter value (can be any serializable type).
            experiment_id: Experiment ID. Uses current experiment if not specified.

        Example:
        ```python
        tracker = ExperimentTracker()
        exp_id = tracker.start_experiment()
        tracker.log_static("learning_rate", 0.001)
        tracker.log_static("model_architecture", "resnet50")
        tracker.log_static("batch_size", 32)
        ```
        """
        exp_id = experiment_id or self.current_experiment_id
        if exp_id is None:
            raise ValueError("No active experiment. Call start_experiment() first.")
        self.backend.log_static(exp_id, key, value)

    def log_dynamic(
        self,
        key: str,
        value: int | float,
        step: int | None = None,
        experiment_id: str | None = None,
    ) -> None:
        """
        Log time-series metrics (values that change during training).

        Args:
            key: Metric name.
            value: Metric value (numeric).
            step: Training step/epoch number. Must be an integer: a fractional
                step such as 2.5 raises `TypeError`.
            experiment_id: Experiment ID. Uses current experiment if not specified.

        Example:
        ```python
        tracker = ExperimentTracker()
        exp_id = tracker.start_experiment()
        for epoch in range(10):
            loss = train_epoch()
            tracker.log_dynamic("train_loss", loss, step=epoch)
        ```
        """
        exp_id = experiment_id or self.current_experiment_id
        if exp_id is None:
            raise ValueError("No active experiment. Call start_experiment() first.")
        self.backend.log_dynamic(exp_id, key, value, step)

    def log_span(
        self,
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
        experiment_id: str | None = None,
    ) -> None:
        """
        Log an OpenTelemetry-compatible span to the experiment.

        Records a single span representing a unit of work within a trace.
        Spans can be nested via ``parent_span_id`` to form a trace tree.

        Args:
            trace_id (str): Unique identifier for the trace this span belongs to.
            span_id (str): Unique identifier for this span.
            name (str): Human-readable name describing the operation.
            start_time_unix_nano (int): Span start time in nanoseconds since Unix epoch.
            end_time_unix_nano (int): Span end time in nanoseconds since Unix epoch.
            parent_span_id (str | None): Span ID of the parent span, or ``None`` for
                root spans.
            kind (int): Span kind following the OpenTelemetry spec (0=INTERNAL,
                1=SERVER, 2=CLIENT, 3=PRODUCER, 4=CONSUMER). Defaults to 0.
            status_code (int): Status code (0=UNSET, 1=OK, 2=ERROR). Defaults to 0.
            status_message (str | None): Optional status description, typically set
                for error spans.
            attributes (dict[str, Any] | None): Key-value pairs of span attributes.
            events (list[dict[str, Any]] | None): Timestamped event records attached
                to the span.
            links (list[dict[str, Any]] | None): Links to other spans, each containing
                at minimum ``trace_id`` and ``span_id`` keys.
            trace_flags (int): W3C trace flags. Defaults to 0.
            experiment_id (str | None): Experiment ID. Uses current experiment if
                not specified.

        Raises:
            ValueError: If no experiment is active and ``experiment_id`` is not provided.

        Example:
        ```python
        import time

        tracker = ExperimentTracker()
        exp_id = tracker.start_experiment()
        start = time.time_ns()
        # ... do work ...
        end = time.time_ns()
        tracker.log_span(
            trace_id="abc123",
            span_id="span_1",
            name="data_preprocessing",
            start_time_unix_nano=start,
            end_time_unix_nano=end,
            attributes={"input_rows": 1000},
        )
        ```
        """
        exp_id = experiment_id or self.current_experiment_id
        if exp_id is None:
            raise ValueError("No active experiment. Call start_experiment() first.")
        self.backend.log_span(
            exp_id,
            trace_id,
            span_id,
            name,
            start_time_unix_nano,
            end_time_unix_nano,
            parent_span_id,
            kind,
            status_code,
            status_message,
            attributes,
            events,
            links,
            trace_flags,
        )

    def log_eval_sample(
        self,
        eval_id: str,
        dataset_id: str,
        inputs: dict[str, Any],  # noqa: ANN401
        outputs: dict[str, Any] | None = None,  # noqa: ANN401
        references: dict[str, Any] | None = None,  # noqa: ANN401
        scores: dict[str, Any] | None = None,  # noqa: ANN401
        metadata: dict[str, Any] | None = None,  # noqa: ANN401
        experiment_id: str | None = None,
    ) -> None:
        """
        Log a single evaluation sample to the experiment.

        Records one data point from a model evaluation run, including its inputs,
        model outputs, ground-truth references, computed scores, and optional metadata.
        Use ``luml.experiments.EvalMedia(kind, data)`` for image, audio or video
        fields in inputs, outputs or references. Plain paths remain text.

        Args:
            eval_id (str): Unique identifier for this evaluation sample.
            dataset_id (str): Identifier of the evaluation dataset this sample
                belongs to.
            inputs (dict[str, Any]): Input data fed to the model for this sample.
            outputs (dict[str, Any] | None): Model outputs/predictions for this sample.
            references (dict[str, Any] | None): Ground-truth or reference values to
                compare against.
            scores (dict[str, Any] | None): Computed evaluation scores (e.g. accuracy,
                F1, BLEU).
            metadata (dict[str, Any] | None): Additional metadata for the sample (e.g.
                latency, token counts).
            experiment_id (str | None): Experiment ID. Uses current experiment if
                not specified.

        Raises:
            ValueError: If no experiment is active and ``experiment_id`` is not provided.

        Example:
        ```python
        tracker = ExperimentTracker()
        exp_id = tracker.start_experiment()
        tracker.log_eval_sample(
            eval_id="sample_001",
            dataset_id="test_set_v2",
            inputs={"prompt": "Summarize this text..."},
            outputs={"response": "The text discusses..."},
            references={"expected": "A summary of..."},
            scores={"bleu": 0.72, "rouge_l": 0.65},
        )
        ```
        """
        exp_id = experiment_id or self.current_experiment_id
        if exp_id is None:
            raise ValueError("No active experiment. Call start_experiment() first.")
        self.backend.log_eval_sample(
            exp_id,
            eval_id,
            dataset_id,
            inputs,
            outputs,
            references,
            scores,
            metadata,
        )

    def link_eval_sample_to_trace(
        self,
        eval_dataset_id: str,
        eval_id: str,
        trace_id: str,
        experiment_id: str | None = None,
    ) -> None:
        """
        Link an evaluation sample to a trace.

        Associates a previously logged evaluation sample with an execution trace,
        enabling correlation between evaluation results and the traced execution
        that produced them.

        Args:
            eval_dataset_id (str): Identifier of the evaluation dataset the sample
                belongs to.
            eval_id (str): Identifier of the evaluation sample to link.
            trace_id (str): Identifier of the trace to link to.
            experiment_id (str | None): Experiment ID. Uses current experiment if
                not specified.

        Raises:
            ValueError: If no experiment is active and ``experiment_id`` is not provided.

        Example:
        ```python
        tracker = ExperimentTracker()
        exp_id = tracker.start_experiment()
        tracker.log_eval_sample(
            eval_id="sample_001",
            dataset_id="test_set_v2",
            inputs={"prompt": "Hello"},
        )
        tracker.link_eval_sample_to_trace(
            eval_dataset_id="test_set_v2",
            eval_id="sample_001",
            trace_id="trace_abc",
        )
        ```
        """
        exp_id = experiment_id or self.current_experiment_id
        if exp_id is None:
            raise ValueError("No active experiment. Call start_experiment() first.")
        self.backend.link_eval_sample_to_trace(
            exp_id, eval_dataset_id, eval_id, trace_id
        )

    def get_evals_annotation_summaries(
        self, experiment_id: str, eval_ids: list[str]
    ) -> dict[str, AnnotationSummary]:
        """
        Retrieves annotation summaries for a batch of evaluations within an experiment.

        Args:
            experiment_id (str): The unique identifier of the experiment.
            eval_ids (list[str]): A list of evaluation IDs to retrieve summaries for.

        Returns:
            dict[str, AnnotationSummary]: A dictionary mapping each eval ID to its annotation
            summary. Eval IDs with no annotations are excluded from the result.

        Example:
            >>> tracker = ExperimentTracker()
            >>> tracker.get_evals_annotation_summaries("exp-001", ["eval-xyz", "eval-abc"])
            {
                "eval-xyz": AnnotationSummary(
                    feedback=[FeedbackSummaryItem(name="quality", total=2, counts={"true": 1, "false": 1})],
                    expectations=[],
                ),
            }
        """
        return self.backend.get_evals_annotation_summaries(experiment_id, eval_ids)

    def log_checkpoint(
        self,
        path: str | Path,
        step: int | None = None,
        experiment_id: str | None = None,
    ) -> None:
        """Reference a local file or bucket address without copying the file."""
        self._checkpoint(path, step, experiment_id)

    def save_checkpoint(
        self,
        path: str | Path,
        model: object,
        optimizer: object | None = None,
        step: int | None = None,
        *,
        experiment_id: str | None = None,
        **extra,
    ) -> None:
        """Save PyTorch training state or a Keras model and record its path."""
        self._checkpoint(path, step, experiment_id, (model, optimizer, extra))

    def _checkpoint(
        self,
        path: str | Path,
        step: int | None,
        experiment_id: str | None,
        state: tuple[object, object, dict[str, Any]] | None = None,
    ) -> None:
        exp_id = experiment_id or self.current_experiment_id
        if exp_id is None:
            raise ValueError("No active experiment. Call start_experiment() first.")
        path = os.fspath(path)
        if not isinstance(path, str) or not path or "\0" in path:
            raise ValueError("Expected a nonempty checkpoint path")
        if step is not None:
            step = metric_step(step)
            check_bindable((step,))
        fmt = None
        if state is not None:
            self.check_experiments_exists([exp_id])
            fmt = save_checkpoint(path, *state)
        self.backend.log_checkpoint(exp_id, path, step, fmt)

    def get_checkpoints(self, experiment_id: str | None = None) -> list[Checkpoint]:
        """List checkpoint references by step, without loading training state."""
        exp_id = experiment_id or self.current_experiment_id
        if exp_id is None:
            raise ValueError("No active experiment. Call start_experiment() first.")
        return self.backend.get_checkpoints(exp_id)

    def get_rerun(self, experiment_id: str) -> dict[str, Any] | None:
        """Return the immediate parent and the boundary of the copied history."""
        return self.backend.get_rerun(experiment_id)

    def get_reruns(self, experiment_id: str) -> list[dict[str, Any]]:
        """List the experiments started from this experiment's checkpoints."""
        return self.backend.get_reruns(experiment_id)

    def resume_from(
        self,
        experiment_id: str,
        step: int | None = None,
        path: str | Path | None = None,
        *,
        experiment_name: str | None = None,
        group: str | None = None,
        name: str | None = None,
        copy_history: bool = True,
    ) -> Checkpoint:
        """Start a new run from an experiment ID or unique local name.

        For an experiment on another machine supply its ID, step, path and
        optionally experiment_name. The returned reference loads no state.
        """
        if not isinstance(experiment_id, str) or not experiment_id:
            raise ValueError("Expected an experiment ID or name")
        if step is not None:
            step = metric_step(step)
        parent = self.backend.find_experiment(experiment_id)
        if parent is not None:
            experiment_id = parent.id
            experiment_name = parent.name
            group = group or parent.group_name
            checkpoints = self.get_checkpoints(experiment_id)
            matches = [c for c in checkpoints if step is None or c.step == step]
            if not matches:
                raise ValueError(f"No matching checkpoint in {experiment_id}")
            checkpoint = matches[-1]
        else:
            if (
                step is None
                or not path
                or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", experiment_id)
            ):
                raise ValueError(
                    "A nonlocal checkpoint requires an experiment ID, step and path"
                )
            path = os.fspath(path)
            if not isinstance(path, str) or "\0" in path:
                raise ValueError("Invalid checkpoint path")
            checkpoint = Checkpoint(step, path, checkpoint_size(path), None, None)
        check_bindable((checkpoint.step, checkpoint.step + 1))
        child = str(uuid.uuid4())
        parent_name = experiment_name or experiment_id
        self.backend.initialize_experiment(
            child,
            group or "default",
            name or f"{parent_name}-rerun-{checkpoint.step}",
            source=self._detect_source(),
        )
        try:
            self.backend.record_rerun(
                child,
                experiment_id,
                parent_name,
                checkpoint,
                parent if copy_history else None,
            )
        except BaseException:
            self.backend.delete_experiment(child)
            raise
        self._next_model_steps[child] = checkpoint.step + 1
        self._rerun_model_steps[child] = {}
        self._activate(child)
        return checkpoint

    def log_image(
        self,
        key: str,
        data: bytes | str | Path,
        step: int | None = None,
        item: str = "",
        experiment_id: str | None = None,
    ) -> None:
        """Log image from a file or encoded bytes. Name items to share a step."""
        self._log_media(key, "image", data, step, item, experiment_id)

    def log_audio(
        self,
        key: str,
        data: bytes | str | Path,
        step: int | None = None,
        item: str = "",
        experiment_id: str | None = None,
    ) -> None:
        """Log audio from a file or encoded bytes. Name items to share a step."""
        self._log_media(key, "audio", data, step, item, experiment_id)

    def log_video(
        self,
        key: str,
        data: bytes | str | Path,
        step: int | None = None,
        item: str = "",
        experiment_id: str | None = None,
    ) -> None:
        """Log video from a file or encoded bytes. Name items to share a step."""
        self._log_media(key, "video", data, step, item, experiment_id)

    def _log_media(
        self,
        key: str,
        kind: str,
        data: bytes | str | Path,
        step: int | None,
        item: str,
        experiment_id: str | None,
    ) -> None:
        exp_id = experiment_id or self.current_experiment_id
        if exp_id is None:
            raise ValueError("No active experiment. Call start_experiment() first.")
        self.backend.log_media(exp_id, key, kind, data, step, item)

    def get_media_panels(self, experiment_id: str) -> list[MediaPanel]:
        return self.backend.get_media_panels(experiment_id)

    def get_media_items(self, experiment_id: str, key: str) -> list[MediaItem]:
        return self.backend.get_media_items(experiment_id, key)

    def log_distribution(
        self,
        key: str,
        values: object,
        step: int | None = None,
        experiment_id: str | None = None,
    ) -> None:
        """Log a histogram of numeric values, counting NaN and infinity separately."""
        exp_id = experiment_id or self.current_experiment_id
        if exp_id is None:
            raise ValueError("No active experiment. Call start_experiment() first.")
        if not isinstance(key, str) or not key:
            raise ValueError("Expected a nonempty distribution name")
        if step is not None:
            step = metric_step(step)
        self.backend.log_distributions(exp_id, {key: histogram(values)}, step)

    def log_distributions(
        self,
        model: object,
        step: int | None = None,
        *,
        layers: Iterable[str] | None = None,
        every_n_steps: int = 100,
        gradients: Iterable[object] | None = None,
        experiment_id: str | None = None,
    ) -> None:
        """Log weights and available gradients of PyTorch or Keras layers.

        Call after backpropagation. For Keras, pass gradients in the order of
        model.trainable_variables. Omit layers to include every layer.
        """
        exp_id = experiment_id or self.current_experiment_id
        if exp_id is None:
            raise ValueError("No active experiment. Call start_experiment() first.")
        every_n_steps = metric_step(every_n_steps)
        if every_n_steps < 1:
            raise ValueError("every_n_steps must be positive")
        if step is not None:
            step = metric_step(step)
        next_step = self._next_model_steps.get(exp_id, 0)
        if (rerun_steps := self._rerun_model_steps.get(exp_id)) is not None:
            # Count skipped samples only for names present in this call.
            # A gradient can first appear later than its weights.
            batches: dict[int, dict[str, Histogram]] = {}
            updates = {}
            for key, tensors in model_distribution_tensors(model, layers, gradients):
                implicit = rerun_steps.get(key, next_step)
                current = implicit if step is None else step
                updates[key] = max(implicit, current + 1)
                if current % every_n_steps == 0:
                    batches.setdefault(current, {})[key] = histogram(*tensors)
            for minimum, histograms in batches.items():
                self.backend.log_distributions(
                    exp_id, histograms, step, minimum_step=minimum
                )
            rerun_steps.update(updates)
            return

        # Count skipped calls too, without touching the model or the database.
        current = next_step if step is None else step
        if current % every_n_steps == 0:
            histograms = model_histograms(model, layers, gradients)
            if histograms:
                self.backend.log_distributions(
                    exp_id, histograms, step, minimum_step=current
                )
        self._next_model_steps[exp_id] = max(next_step, current + 1)

    def get_distribution_panels(self, experiment_id: str) -> list[DistributionPanel]:
        return self.backend.get_distribution_panels(experiment_id)

    def get_distribution_points(
        self, experiment_id: str, key: str
    ) -> list[DistributionPoint]:
        return self.backend.get_distribution_points(experiment_id, key)

    def log_attachment(
        self,
        name: str,
        data: Any,  # noqa: ANN401
        binary: bool = False,
        experiment_id: str | None = None,
    ) -> None:
        """
        Log files or artifacts to the experiment.

        Args:
            name: Attachment name/filename.
            data: Data to attach (string, bytes, or file path).
            binary: Whether data is binary. Default is False.
            experiment_id: Experiment ID. Uses current experiment if not specified.

        Example:
        ```python
        tracker = ExperimentTracker()
        exp_id = tracker.start_experiment()
        tracker.log_attachment("model_config.json", config_json)
        tracker.log_attachment("plot.png", image_bytes, binary=True)
        ```
        """
        exp_id = experiment_id or self.current_experiment_id
        if exp_id is None:
            raise ValueError("No active experiment. Call start_experiment() first.")
        self.backend.log_attachment(exp_id, name, data, binary)

    def get_experiment(self, experiment_id: str) -> ExperimentData | None:
        """
        Retrieve full experiment data by ID.

        Returns the complete experiment record including metadata, static parameters,
        dynamic metrics, and attachment information.

        Args:
            experiment_id (str): Unique identifier of the experiment to retrieve.

        Returns:
            ExperimentData | None: Complete experiment data containing ``experiment_id``,
                ``metadata``, ``static_params``, ``dynamic_metrics``, and
                ``attachments``, or ``None`` if not found.

        Example:
        ```python
        tracker = ExperimentTracker()
        data = tracker.get_experiment("my-experiment-id")
        print(data.metadata.name)
        print(data.static_params)
        print(data.dynamic_metrics)
        ```
        """
        try:
            return self.backend.get_experiment_data(experiment_id)
        except ValueError:
            return None

    def get_attachment(self, name: str, experiment_id: str | None = None) -> bytes:
        """
        Retrieve a previously logged attachment by name.

        Args:
            name (str): Name of the attachment as specified during
                :meth:`log_attachment`.
            experiment_id (str | None): Experiment ID. Uses current experiment if
                not specified.

        Returns:
            Any: The attachment data as bytes.

        Raises:
            ValueError: If no experiment is active and ``experiment_id`` is not provided.

        Example:
        ```python
        tracker = ExperimentTracker()
        exp_id = tracker.start_experiment()
        tracker.log_attachment("config.json", '{"lr": 0.001}')
        config = tracker.get_attachment("config.json")
        ```
        """
        exp_id = experiment_id or self.current_experiment_id
        if exp_id is None:
            raise ValueError("No active experiment. Call start_experiment() first.")
        return self.backend.get_attachment(exp_id, name)

    def list_attachments(
        self, experiment_id: str | None = None
    ) -> list[AttachmentRecord]:
        """
        List all attachments logged for an experiment.

        Args:
            experiment_id (str | None): Experiment ID. Uses current experiment if not specified.

        Returns:
            list[AttachmentRecord]: List of attachment records with ``name``, ``file_path``,
                and ``created_at`` fields.

        Raises:
            ValueError: If no experiment is active and ``experiment_id`` is not provided.
        """
        exp_id = experiment_id or self.current_experiment_id
        if exp_id is None:
            raise ValueError("No active experiment. Call start_experiment() first.")
        return self.backend.list_attachments(exp_id)

    def list_attachments_tree(
        self, experiment_id: str | None = None, parent_path: str | None = None
    ) -> list[FileNode]:
        exp_id = experiment_id or self.current_experiment_id
        if exp_id is None:
            raise ValueError("No active experiment. Call start_experiment() first.")
        return self.backend.list_attachments_tree(exp_id, parent_path=parent_path)

    def list_experiments(self) -> list[Experiment]:
        """
        List all experiments in the backend.

        Returns:
            List of Experiment objects with metadata.

        Example:
        ```python
        tracker = ExperimentTracker()
        experiments = tracker.list_experiments()
        for exp in experiments:
            print(f"{exp.id}: {exp.name}")
        ```
        """
        return self.backend.list_experiments()

    def delete_experiment(self, experiment_id: str) -> None:
        """
        Delete an experiment and all its associated data.

        Permanently removes the experiment record along with its static parameters,
        dynamic metrics, spans, evaluation samples, attachments, and models from
        the backend.

        Args:
            experiment_id (str): Unique identifier of the experiment to delete.

        Example:
        ```python
        tracker = ExperimentTracker()
        tracker.delete_experiment("old-experiment-id")
        ```
        """
        self._active_experiment.stop_sampling(experiment_id)
        self.backend.delete_experiment(experiment_id)
        self._next_model_steps.pop(experiment_id, None)
        self._rerun_model_steps.pop(experiment_id, None)

    def create_group(
        self,
        name: str,
        description: str | None = None,
        tags: list[str] | None = None,
    ) -> Group:
        """
        Create a new experiment group.

        Groups organize related experiments (e.g. by project, task, or hypothesis).
        Experiments are assigned to a group via the ``group`` parameter of
        :meth:`start_experiment`.

        Args:
            name (str): Unique name for the group.
            description (str | None): Optional human-readable description of the group's
                purpose.
            tags (list[str] | None): Optional tags to associate with the group.

        Returns:
            Group: The created group with ``id``, ``name``, ``description``,
                ``created_at``, and ``tags`` fields.

        Example:
        ```python
        tracker = ExperimentTracker()
        group = tracker.create_group(
            "hyperparameter_search",
            description="LR sweep experiments",
            tags=["production", "v2"],
        )
        exp_id = tracker.start_experiment(group=group.name)
        ```
        """
        return self.backend.create_group(name, description, tags)

    def list_groups(self) -> list[Group]:
        """
        List all experiment groups in the backend.

        Returns:
            list[Group]: List of Group objects, each containing ``id``, ``name``,
                ``description``, and ``created_at`` fields.

        Example:
        ```python
        tracker = ExperimentTracker()
        groups = tracker.list_groups()
        for group in groups:
            print(f"{group.name}: {group.description}")
        ```
        """
        return self.backend.list_groups()

    @staticmethod
    def _detect_flavor(model: Any) -> str:  # noqa: ANN401
        module = type(model).__module__ or ""
        for prefix, flavor in _MODULE_PREFIX_TO_FLAVOR.items():
            if module == prefix or module.startswith(prefix + "."):
                return flavor
        supported = ", ".join(sorted(_FLAVOR_REGISTRY.keys()))
        raise ValueError(
            f"Cannot auto-detect flavor for {type(model).__qualname__} "
            f"(module: {module}). Supported flavors: {supported}. "
            f"Pass flavor= explicitly or save the model first "
            f"and pass a ModelReference."
        )

    @staticmethod
    def _save_model_with_flavor(
        model: Any,  # noqa: ANN401
        inputs: Any,  # noqa: ANN401
        flavor: str,
        **kwargs: Any,  # noqa: ANN401
    ) -> ModelReference:
        if flavor not in _FLAVOR_REGISTRY:
            supported = ", ".join(sorted(_FLAVOR_REGISTRY.keys()))
            raise ValueError(f"Unknown flavor '{flavor}'. Supported: {supported}")
        module_path, func_name = _FLAVOR_REGISTRY[flavor]
        module = importlib.import_module(module_path)
        save_fn = getattr(module, func_name)
        # by keyword, and only to savers that take a sample: positionally it
        # would land in another saver's `path`
        parameters = inspect.signature(save_fn).parameters.values()
        if inputs is not None and any(
            p.name == "inputs" or p.kind is p.VAR_KEYWORD for p in parameters
        ):
            return save_fn(model, inputs=inputs, **kwargs)
        return save_fn(model, **kwargs)

    def log_model(
        self,
        model: ModelReference | Any,  # noqa: ANN401
        *,
        name: str | None = None,
        tags: list[str] | None = None,
        description: str | None = None,
        flavor: str | None = None,
        inputs: Any = None,  # noqa: ANN401
        experiment_id: str | None = None,
        dependencies: Literal["default", "all"] | list[str] = "default",
        extra_dependencies: list[str] | None = None,
        extra_code_modules: list[str] | Literal["auto"] | None = None,
        manifest_model_name: str | None = None,
        manifest_model_version: str | None = None,
        manifest_model_description: str | None = None,
        manifest_extra_producer_tags: list[str] | None = None,
        **save_kwargs: Any,  # noqa: ANN401
    ) -> ModelReference:
        """
        Log a model to the experiment.

        Accepts either a pre-saved ``ModelReference`` or a raw model object. When a
        raw model is provided, it is serialized automatically using the detected or
        explicitly specified flavor. The serialized artifact is stored in the backend
        and the temporary file is cleaned up.

        Args:
            model (ModelReference | Any): A ``ModelReference`` pointing to an
                already-saved model, or a raw model object to be serialized.
            name (str | None): Optional display name for the model.
            tags (list[str] | None): Optional tags to associate with the model.
            flavor (str | None): Serialization flavor (e.g. ``"sklearn"``,
                ``"xgboost"``). Auto-detected from the model's module if not
                provided. Supported flavors: sklearn, xgboost, lightgbm, catboost,
                torch, keras, onnx, langgraph, pydantic_ai, dspy, function. A Python
                function is never auto-detected: pass ``flavor="function"``.
            inputs (Any): Sample input data used for model signature inference.
                Required by ``sklearn``, ``keras`` and ``torch``, optional for
                ``xgboost`` and ``lightgbm``,
                and not used by ``catboost``, ``langgraph``, ``pydantic_ai``,
                ``dspy`` or ``onnx``.
            experiment_id (str | None): Experiment ID. Uses current experiment if
                not specified.
            dependencies (Literal["default", "all"] | list[str]): Dependency capture
                strategy. ``"default"`` captures direct dependencies, ``"all"``
                captures the full environment, or pass an explicit list of package
                names.
            extra_dependencies (list[str] | None): Additional package dependencies
                to include beyond those captured by ``dependencies``.
            extra_code_modules (list[str] | Literal["auto"] | None): Extra Python
                modules to bundle with the model. ``"auto"`` attempts automatic
                detection, ``None`` keeps the flavor's default and ``[]`` bundles
                nothing.
            manifest_model_name (str | None): Model name for the artifact manifest.
            manifest_model_version (str | None): Model version for the artifact
                manifest.
            manifest_model_description (str | None): Model description for the
                artifact manifest.
            manifest_extra_producer_tags (list[str] | None): Additional producer
                tags for the artifact manifest.
            **save_kwargs (Any): Additional keyword arguments forwarded to the
                flavor-specific save function.

        Returns:
            ModelReference: Reference to the stored model in the backend.

        Raises:
            ValueError: If no experiment is active and ``experiment_id`` is not
                provided, or if the flavor cannot be auto-detected.

        Example:
        ```python
        from sklearn.ensemble import RandomForestClassifier

        tracker = ExperimentTracker()
        exp_id = tracker.start_experiment()
        model = RandomForestClassifier().fit(X_train, y_train)
        model_ref = tracker.log_model(model, name="rf_v1", inputs=X_train)
        ```
        """
        exp_id = experiment_id or self.current_experiment_id
        if exp_id is None:
            raise ValueError("No active experiment. Call start_experiment() first.")

        temp_ref: ModelReference | None = None

        if isinstance(model, ModelReference):
            model_ref = model
        else:
            if flavor is None:
                flavor = self._detect_flavor(model)
            save_kwargs.update(
                {
                    k: v
                    for k, v in {
                        "dependencies": dependencies,
                        "extra_dependencies": extra_dependencies,
                        "extra_code_modules": extra_code_modules,
                        "manifest_model_name": manifest_model_name,
                        "manifest_model_version": manifest_model_version,
                        "manifest_model_description": manifest_model_description,
                        "manifest_extra_producer_tags": manifest_extra_producer_tags,
                    }.items()
                    if v is not None and v != "default"
                }
            )
            model_ref = self._save_model_with_flavor(
                model, inputs, flavor, **save_kwargs
            )
            temp_ref = model_ref

        _, stored_path = self.backend.log_model(
            exp_id,
            str(model_ref.path),
            name,
            tags,
            source=self._detect_source(),
            description=description,
        )

        if temp_ref is not None:
            Path(temp_ref.path).unlink(missing_ok=True)

        return ModelReference(stored_path)

    def get_models(self, experiment_id: str | None = None) -> list[Model]:
        """
        List all models logged to an experiment.

        Args:
            experiment_id (str | None): Experiment ID. Uses current experiment if
                not specified.

        Returns:
            list[Model]: List of Model objects, each containing ``id``, ``name``,
                ``created_at``, ``tags``, ``path``, and ``experiment_id`` fields.

        Raises:
            ValueError: If no experiment is active and ``experiment_id`` is not provided.

        Example:
        ```python
        tracker = ExperimentTracker()
        exp_id = tracker.start_experiment()
        tracker.log_model(model, name="rf_v1", inputs=X_train)
        models = tracker.get_models()
        for m in models:
            print(f"{m.name} logged at {m.created_at}")
        ```
        """
        exp_id = experiment_id or self.current_experiment_id
        if exp_id is None:
            raise ValueError("No active experiment. Call start_experiment() first.")
        return self.backend.get_models(exp_id)

    def get_model(self, model_id: str) -> Model:
        """
        Retrieve a single model by its ID.

        Args:
            model_id (str): Unique identifier of the model to retrieve.

        Returns:
            Model: The model record containing ``id``, ``name``, ``created_at``,
                ``tags``, ``path``, and ``experiment_id`` fields.

        Example:
        ```python
        tracker = ExperimentTracker()
        model = tracker.get_model("model-uuid-123")
        print(f"{model.name}: {model.path}")
        ```
        """
        return self.backend.get_model(model_id)

    def get_model_card(self, model_id: str) -> bytes:
        """
        Retrieve the model card zip archive for a model.

        Args:
            model_id (str): Unique identifier of the model.

        Returns:
            bytes: Raw bytes of ``model_card.zip``, which contains an
                ``index.html`` with the rendered model card.

        Raises:
            ValueError: If the model is not found or has no model card.

        Example:
        ```python
        tracker = ExperimentTracker()
        zip_bytes = tracker.get_model_card("model-uuid-123")
        ```
        """
        return self.backend.get_model_card(model_id)

    def link_to_model(
        self, model_reference: ModelReference, experiment_id: str | None = None
    ) -> None:
        """
        Link experiment data to a saved model.

        Attaches experiment tracking data (metrics, parameters, artifacts) to a model
        for reproducibility and model versioning.

        Args:
            model_reference: ModelReference object to link to.
            experiment_id: Experiment ID. Uses current experiment if not specified.

        Example:
        ```python
        from luml.integrations.sklearn import save_sklearn

        tracker = ExperimentTracker()
        exp_id = tracker.start_experiment(name="sklearn_model")
        tracker.log_static("model_type", "RandomForest")

        model_ref = save_sklearn(model, X_train)
        tracker.link_to_model(model_ref)
        ```
        """
        from luml.artifacts.experiment import snapshot_database_file, snapshot_tag

        exp_id = experiment_id or self.current_experiment_id
        if exp_id is None:
            raise ValueError("No active experiment. Call start_experiment() first.")
        with self.backend.snapshot_experiment(exp_id) as snapshot:
            attachments_result = self.backend.export_attachments(exp_id)
            if attachments_result is None:
                raise ValueError(f"No attachments found for experiment {exp_id}")
            attachments, index = attachments_result
            # The platform finds embedded snapshots by this prefix, not by PRODUCER_NAME.
            tag = snapshot_tag("dataforce.studio", snapshot)
            member, database = snapshot_database_file(snapshot)
            model_reference._append_metadata(
                idx=None,
                tags=[tag],
                payload={},
                data=[
                    FileMap(file=database, remote_path=member),
                    FileMap(file=attachments, remote_path="attachments.tar"),
                    FileMap(file=index, remote_path="attachments.index.json"),
                ],
                prefix=tag,
            )

    def log_eval_annotation(
        self,
        dataset_id: str,
        eval_id: str,
        name: str,
        annotation_kind: str,
        value_type: str,
        value: int | bool | str,
        user: str,
        rationale: str | None = None,
        experiment_id: str | None = None,
    ) -> AnnotationRecord:
        """
        Create an annotation on an eval sample.

        Annotations categorize eval results with human feedback or expectations.
        Feedback annotations must use ``value_type='bool'``.

        Args:
            dataset_id (str): The dataset the eval belongs to.
            eval_id (str): The eval sample to annotate.
            name (str): Annotation name used for grouping (e.g. "accuracy", "relevance").
            annotation_kind (str): Either ``'feedback'`` or ``'expectation'``.
            value_type (str): Type of the value: ``'bool'``, ``'int'``, or ``'string'``.
            value (int | bool | str): The annotation value.
            user (str): The user who created the annotation.
            rationale (str | None): Optional free-text explanation for the annotation.
            experiment_id (str | None): Experiment ID. Uses current experiment if not
                specified.

        Returns:
            AnnotationRecord: The created annotation record.

        Raises:
            ValueError: If no experiment is active, the experiment uses an older
                schema without annotation support, or a feedback annotation uses
                a non-bool ``value_type``.

        Example:
        ```python
        tracker = ExperimentTracker()
        exp_id = tracker.start_experiment()
        tracker.log_eval_sample(
            eval_id="eval-1", dataset_id="ds-1",
            inputs={"prompt": "What is 2+2?"},
            outputs={"response": "4"},
        )
        annotation = tracker.log_eval_annotation(
            dataset_id="ds-1",
            eval_id="eval-1",
            name="accuracy",
            annotation_kind="feedback",
            value_type="bool",
            value=True,
            user="alice",
            rationale="The answer is correct",
        )
        ```
        """
        exp_id = experiment_id or self.current_experiment_id
        if exp_id is None:
            raise ValueError("No active experiment. Call start_experiment() first.")
        return self.backend.log_eval_annotation(
            exp_id,
            dataset_id,
            eval_id,
            name,
            AnnotationKind(annotation_kind),
            AnnotationValueType(value_type),
            value,
            user,
            rationale,
        )

    def log_span_annotation(
        self,
        trace_id: str,
        span_id: str,
        name: str,
        annotation_kind: str,
        value_type: str,
        value: int | bool | str,
        user: str,
        rationale: str | None = None,
        experiment_id: str | None = None,
    ) -> AnnotationRecord:
        """
        Create an annotation on a span within a trace.

        Annotations attach human feedback or expectations to individual spans.
        Feedback annotations must use ``value_type='bool'``.

        Args:
            trace_id (str): The trace containing the span.
            span_id (str): The span to annotate.
            name (str): Annotation name used for grouping (e.g. "quality", "latency").
            annotation_kind (str): Either ``'feedback'`` or ``'expectation'``.
            value_type (str): Type of the value: ``'bool'``, ``'int'``, or ``'string'``.
            value (int | bool | str): The annotation value.
            user (str): The user who created the annotation.
            rationale (str | None): Optional free-text explanation for the annotation.
            experiment_id (str | None): Experiment ID. Uses current experiment if not
                specified.

        Returns:
            AnnotationRecord: The created annotation record.

        Raises:
            ValueError: If no experiment is active, the experiment uses an older
                schema without annotation support, or a feedback annotation uses
                a non-bool ``value_type``.

        Example:
        ```python
        tracker = ExperimentTracker()
        exp_id = tracker.start_experiment()
        annotation = tracker.log_span_annotation(
            trace_id="trace-abc",
            span_id="span-1",
            name="quality",
            annotation_kind="feedback",
            value_type="bool",
            value=True,
            user="alice",
            rationale="Output was relevant and well-structured",
        )
        ```
        """
        exp_id = experiment_id or self.current_experiment_id
        if exp_id is None:
            raise ValueError("No active experiment. Call start_experiment() first.")
        return self.backend.log_span_annotation(
            exp_id,
            trace_id,
            span_id,
            name,
            AnnotationKind(annotation_kind),
            AnnotationValueType(value_type),
            value,
            user,
            rationale,
        )

    def get_run_status(self, experiment_id: str) -> RunStatus | None:
        """Return liveness, the latest training step and any logging warning."""
        return self.backend.get_run_status(experiment_id)

    def get_experiment_record(self, experiment_id: str) -> Experiment | None:
        """
        Retrieve experiment metadata by ID.

        Args:
            experiment_id (str): The experiment to look up.

        Returns:
            Experiment | None: The experiment metadata, or ``None`` if not found.

        Example:
        ```python
        tracker = ExperimentTracker()
        exp = tracker.get_experiment_record("my-experiment-id")
        if exp:
            print(exp.name, exp.tags)
        ```
        """
        return self.backend.get_experiment(experiment_id)

    def get_trace(self, experiment_id: str, trace_id: str) -> TraceDetails | None:
        """
        Retrieve full trace details including all spans.

        Args:
            experiment_id (str): The experiment containing the trace.
            trace_id (str): The trace to retrieve.

        Returns:
            TraceDetails | None: Trace with its spans, or ``None`` if not found.

        Example:
        ```python
        tracker = ExperimentTracker()
        trace = tracker.get_trace("exp-1", "trace-abc")
        if trace:
            for span in trace.spans:
                print(span.name, span.annotation_count)
        ```
        """
        return self.backend.get_trace(experiment_id, trace_id)

    def get_trace_structure(
        self, experiment_id: str, trace_id: str
    ) -> TraceDetails | None:
        """
        Retrieve a trace's span tree without span payloads, for large traces.

        Spans have ``attributes``, ``events``, ``links`` and ``status_message`` set
        to ``None``. Here ``None`` means "not loaded", not "empty"; load one span in
        full with ``get_span``.

        Returns:
            TraceDetails | None: Trace with its spans, or ``None`` if not found.

        Example:
        ```python
        tracker = ExperimentTracker()
        trace = tracker.get_trace_structure("exp-1", "trace-abc")
        if trace:
            root = trace.spans[0]
            span = tracker.get_span("exp-1", "trace-abc", root.span_id)
        ```
        """
        return self.backend.get_trace_structure(experiment_id, trace_id)

    def get_span(
        self, experiment_id: str, trace_id: str, span_id: str
    ) -> SpanRecord | None:
        """
        Retrieve one span with its payload.

        Returns:
            SpanRecord | None: The span, or ``None`` if the trace has no such span.
        """
        return self.backend.get_span(experiment_id, trace_id, span_id)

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
        """
        Retrieve paginated traces for an experiment.

        Args:
            experiment_id (str): The experiment to query.
            limit (int): Maximum number of traces per page (1–100). Defaults to 20.
            cursor_str (str | None): Pagination cursor from a previous response.
            sort_by (str): Sort field. Defaults to ``'execution_time'``.
            order (str): Sort order, ``'asc'`` or ``'desc'``. Defaults to ``'desc'``.
            search (str | None): Optional substring filter on trace ID.
            states (list[TraceState] | None): Optional filter by trace state.

        Returns:
            PaginatedResponse[TraceRecord]: Page of traces with pagination cursor.

        Example:
        ```python
        tracker = ExperimentTracker()
        page = tracker.get_experiment_traces("exp-1", limit=10)
        for trace in page.items:
            print(trace.trace_id, trace.execution_time)
        ```
        """
        return self.backend.get_experiment_traces(
            experiment_id,
            limit=limit,
            cursor_str=cursor_str,
            sort_by=sort_by,
            order=order,
            search=search,
            filters=filters,
            states=states,
        )

    def get_experiment_traces_all(
        self,
        experiment_id: str,
        sort_by: str = "execution_time",
        order: Literal["asc", "desc"] = "desc",
        search: str | None = None,
        filters: list[str] | None = None,
        states: list[TraceState] | None = None,
    ) -> list[TraceRecord]:
        return self.backend.get_experiment_traces_all(
            experiment_id,
            sort_by=sort_by,
            order=order,
            search=search,
            filters=filters,
            states=states,
        )

    def get_experiment_metric_history(
        self, experiment_id: str, key: str
    ) -> list[dict[str, Any]]:
        """
        Retrieve the full history of a dynamic metric.

        Args:
            experiment_id (str): The experiment to query.
            key (str): The metric key (e.g. ``'train_loss'``).

        Returns:
            list[dict[str, Any]]: List of ``{value, step, logged_at}`` entries
                ordered by step.

        Example:
        ```python
        tracker = ExperimentTracker()
        history = tracker.get_experiment_metric_history("exp-1", "train_loss")
        for point in history:
            print(f"step={point['step']} loss={point['value']}")
        ```
        """
        return self.backend.get_experiment_metric_history(experiment_id, key)

    def get_metric_catalog(self, experiment_id: str) -> MetricCatalog:
        """
        Summarise every metric of an experiment without reading its points.

        Args:
            experiment_id (str): The experiment to query.

        Returns:
            MetricCatalog: The schema revision, the stored bucket levels (None below
                revision 3) and per metric its first and last step, point count and
                smallest and largest numeric value, ordered by key. The point count
                and the values are None below revision 3, unless the file has no
                (key, step) index. `writes` changes with every committed write to
                the metric, overwrites included; it is None below revision 4.

        Example:
        ```python
        tracker = ExperimentTracker()
        catalog = tracker.get_metric_catalog("exp-1")
        for metric in catalog.metrics:
            print(metric.key, metric.first_step, metric.last_step, metric.count)
        ```
        """
        return self.backend.get_metric_catalog(experiment_id)

    def get_first_metric_time_ms(self, experiment_id: str) -> int | None:
        """Return the earliest known metric timestamp across all steps and keys."""
        return self.backend.get_first_metric_time_ms(experiment_id)

    def get_timed_metric_buckets(
        self,
        experiment_id: str,
        key: str,
        level: int,
        start_step: int | None = None,
        end_step: int | None = None,
    ) -> tuple[MetricBuckets, MetricTimes]:
        """Return the usual buckets and their earliest and latest logged times.

        Times are epoch milliseconds in bucket order, or (None, None) for
        a bucket with no timestamps. The step range is inclusive.
        """
        return self.backend.get_timed_metric_buckets(
            experiment_id, key, level, start_step, end_step
        )

    def get_metric_buckets(
        self,
        experiment_id: str,
        key: str,
        level: int,
        start_step: int | None = None,
        end_step: int | None = None,
    ) -> MetricBuckets:
        """
        Aggregate a metric into buckets of ``4 ** level`` steps.

        Every bucket that has points and intersects the inclusive step range is
        returned whole, ordered by bucket index, with count, finite count, min, max
        and the sum of finite values. Use ``choose_bucket_level`` from
        ``luml.experiments.backends.metric_store`` to pick a level for a bucket budget.

        Args:
            experiment_id (str): The experiment to query.
            key (str): The metric key.
            level (int): The bucket level, 0 for one bucket per point.
            start_step (int | None): First step of the range; the metric's first
                step when None.
            end_step (int | None): Last step of the range; the metric's last step
                when None.

        Returns:
            MetricBuckets: The buckets and the metric's overall step range, which is
                None for an unknown key.

        Raises:
            TooManyBucketsError: If more than 20,000 buckets would be returned.

        Example:
        ```python
        tracker = ExperimentTracker()
        result = tracker.get_metric_buckets("exp-1", "train_loss", level=3)
        for bucket in result.buckets:
            print(bucket.first_step, bucket.last_step, bucket.min, bucket.max)
        ```
        """
        return self.backend.get_metric_buckets(
            experiment_id, key, level, start_step=start_step, end_step=end_step
        )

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
        """
        Retrieve paginated eval samples for an experiment.

        Args:
            experiment_id (str): The experiment to query.
            limit (int): Maximum number of evals per page (1–100). Defaults to 20.
            cursor_str (str | None): Pagination cursor from a previous response.
            sort_by (str): Sort field. Defaults to ``'created_at'``.
            order (str): Sort order, ``'asc'`` or ``'desc'``. Defaults to ``'desc'``.
            dataset_id (str | None): Optional filter by dataset.
            json_sort_column (str | None): Resolved JSON column for sorting by
                score/input/output keys.
            search (str | None): Optional substring filter on eval ID.

        Returns:
            PaginatedResponse[EvalRecord]: Page of eval records with pagination cursor.

        Example:
        ```python
        tracker = ExperimentTracker()
        page = tracker.get_experiment_evals("exp-1", dataset_id="ds-1")
        for eval_rec in page.items:
            print(eval_rec.eval_id, eval_rec.scores)
        ```
        """
        return self.backend.get_experiment_evals(
            experiment_id,
            limit=limit,
            cursor_str=cursor_str,
            sort_by=sort_by,
            order=order,
            dataset_id=dataset_id,
            json_sort_column=json_sort_column,
            search=search,
            filters=filters,
        )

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
        return self.backend.get_batch_experiment_evals(
            experiment_ids,
            limit=limit,
            cursor_str=cursor_str,
            dataset_id=dataset_id,
            search=search,
            filters=filters,
            score=score,
            order=order,
        )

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
        return self.backend.get_experiment_evals_all(
            experiment_id,
            sort_by=sort_by,
            order=order,
            dataset_id=dataset_id,
            json_sort_column=json_sort_column,
            search=search,
            filters=filters,
        )

    def get_experiment_eval_columns(
        self, experiment_id: str, dataset_id: str | None = None
    ) -> EvalColumns:
        """
        Retrieve the set of available column keys across all evals in an experiment.

        Returns the distinct keys found in scores, inputs, outputs, and refs
        fields, useful for building dynamic table headers.

        Args:
            experiment_id (str): The experiment to query.
            dataset_id (str | None, optional): Dataset ID for filtering. If not provided,
                all datasets within the experiment are considered.

        Returns:
            EvalColumns: Object containing lists of available column keys.

        Example:
        ```python
        tracker = ExperimentTracker()
        columns = tracker.get_experiment_eval_columns("exp-1")
        print("Score columns:", columns.scores)
        print("Input columns:", columns.inputs)
        ```
        """
        return self.backend.get_experiment_eval_columns(experiment_id, dataset_id)

    def get_experiment_eval_typed_columns(
        self, experiment_id: str, dataset_id: str | None = None
    ) -> EvalTypedColumns:
        """Like get_experiment_eval_columns but also returns the type for each key."""
        return self.backend.get_experiment_eval_typed_columns(experiment_id, dataset_id)

    def get_experiment_trace_columns(self, experiment_id: str) -> TraceColumns:
        """Return distinct attribute keys from all spans in an experiment."""
        return self.backend.get_experiment_trace_columns(experiment_id)

    def get_experiment_trace_typed_columns(
        self, experiment_id: str
    ) -> TraceTypedColumns:
        """Like get_experiment_trace_columns but also returns the type for each key."""
        return self.backend.get_experiment_trace_typed_columns(experiment_id)

    def get_experiment_evals_average_scores(
        self,
        experiment_id: str,
        dataset_id: str | None = None,
        search: str | None = None,
        filters: list[str] | None = None,
    ) -> dict[str, float]:
        """
        Calculates the average scores for evaluations from a specified experiment and optionally
        filters them by a specific dataset.

        Args:
            experiment_id (str): The unique identifier of the experiment from which to fetch
                evaluation data.
            dataset_id (str | None, optional): The unique identifier of the dataset to filter
                evaluations. If not provided, all datasets within the experiment will be considered.
            search (str | None, optional): Free-text search applied across eval fields.
            filters (list[str] | None, optional): SQL-like filter expressions.

        Returns:
            dict[str, float]: A dictionary where the keys are evaluation metric names and the values
                are their corresponding average scores.
        """
        kwargs: dict = {}
        if search:
            kwargs["search"] = search
        if filters:
            kwargs["filters"] = filters
        return self.backend.get_evals_average_scores(
            experiment_id, dataset_id, **kwargs
        )

    def get_experiment_eval_dataset_ids(self, experiment_id: str) -> list[str]:
        """
            Retrieve all unique dataset IDs from evals of an experiment.

        def resolve_evals_sort_column(self, experiment_id: str, sort_by: str) -> str | None:
            Args:
                experiment_id (str): The experiment to query.

            Returns:
                list[str]: Sorted list of distinct dataset IDs.
        """
        return self.backend.get_experiment_eval_dataset_ids(experiment_id)

    def get_eval(self, experiment_id: str, eval_id: str) -> EvalRecord | None:
        return self.backend.get_eval(experiment_id, eval_id)

    def resolve_evals_sort_column(self, experiment_id: str, sort_by: str) -> str | None:
        """
        Resolve a sort key to the underlying JSON column expression for eval queries.

        Used to translate user-facing sort keys (e.g. ``'scores.accuracy'``) into
        the SQL expression needed for sorting.

        Args:
            experiment_id (str): The experiment to query.
            sort_by (str): The sort key to resolve.

        Returns:
            str | None: The resolved SQL column expression, or ``None`` if invalid.

        Example:
        ```python
        tracker = ExperimentTracker()
        col = tracker.resolve_evals_sort_column("exp-1", "scores.accuracy")
        ```
        """
        return self.backend.resolve_evals_sort_column(experiment_id, sort_by)

    def update_experiment(
        self,
        experiment_id: str,
        name: str | None = None,
        description: str | None = None,
        tags: list[str] | None = None,
    ) -> Experiment | None:
        """
        Update experiment metadata.

        Only the provided fields are updated; ``None`` values are ignored.

        Args:
            experiment_id (str): The experiment to update.
            name (str | None): New experiment name.
            description (str | None): New experiment description.
            tags (list[str] | None): New list of tags.

        Returns:
            Experiment | None: The updated experiment, or ``None`` if not found.

        Example:
        ```python
        tracker = ExperimentTracker()
        tracker.update_experiment(
            "exp-1",
            name="renamed_experiment",
            tags=["production", "v2"],
        )
        ```
        """
        return self.backend.update_experiment(
            experiment_id,
            name=name,
            description=description,
            tags=tags,
        )

    def get_metric_panel_keys(self, experiment_id: str) -> list[str]:
        """Return metric names in first-logged order for the panel view."""
        return self.backend.get_metric_panel_keys(experiment_id)

    def get_group_layout(self, group_id: str) -> dict[str, Any] | None:
        """Return the group's layout, or None for automatic order."""
        return self.backend.get_layout("group", group_id)

    def set_group_layout(self, group_id: str, layout: dict[str, Any] | None) -> None:
        """Replace the group's layout, or restore automatic order with None."""
        self.backend.set_layout("group", group_id, layout)

    def get_experiment_layout(self, experiment_id: str) -> dict[str, Any] | None:
        """Return the experiment's own layout, or None when following its group."""
        return self.backend.get_layout("experiment", experiment_id)

    def set_experiment_layout(
        self, experiment_id: str, layout: dict[str, Any] | None
    ) -> None:
        """Set an independent layout ({} for automatic), or follow the group with None."""
        self.backend.set_layout("experiment", experiment_id, layout)

    def get_experiment_metadata(self, experiment_id: str) -> dict[str, Any]:
        """Return the free-form ``metadata`` JSON map for an experiment.

        Returns an empty dict if no metadata has been set.
        """
        return self.backend.get_experiment_metadata(experiment_id)

    def set_experiment_metadata(
        self, experiment_id: str, metadata: dict[str, Any]
    ) -> None:
        """Replace the experiment's ``metadata`` map wholesale."""
        self.backend.set_experiment_metadata(experiment_id, metadata)

    def update_experiment_metadata(
        self, experiment_id: str, updates: dict[str, Any]
    ) -> dict[str, Any]:
        """Merge ``updates`` into the experiment's ``metadata`` map.

        Keys mapped to ``None`` are removed. Returns the updated metadata dict.
        """
        return self.backend.update_experiment_metadata(experiment_id, updates)

    def get_experiment_upload_status(self, experiment_id: str) -> str:
        """Return the experiment's ``upload_status`` column.

        Values: ``unknown`` / ``not_uploaded`` / ``uploading`` / ``uploaded`` /
        ``failed``. ``unknown`` is the backfilled legacy value.
        """
        return self.backend.get_experiment_upload_status(experiment_id)

    def set_experiment_upload_status(self, experiment_id: str, status: str) -> None:
        """Set the experiment's ``upload_status`` column."""
        self.backend.set_experiment_upload_status(experiment_id, status)

    def set_remote_artifact(
        self, local_type: str, local_id: str, orbit_id: str, artifact_id: str
    ) -> None:
        """Remember the platform artifact for a local object in an orbit."""
        self.backend.set_remote_artifact(local_type, local_id, orbit_id, artifact_id)

    def get_remote_artifact(
        self, local_type: str, local_id: str, orbit_id: str
    ) -> str | None:
        """Return the remembered platform artifact for a local object and orbit."""
        return self.backend.get_remote_artifact(local_type, local_id, orbit_id)

    def delete_remote_artifact(
        self,
        local_type: str,
        local_id: str,
        orbit_id: str,
        *,
        expected_artifact_id: str | None = None,
    ) -> None:
        """Forget the mapping, optionally only if it still matches the expected ID."""
        if expected_artifact_id is None:
            self.backend.delete_remote_artifact(local_type, local_id, orbit_id)
            return
        self.backend.delete_remote_artifact(
            local_type, local_id, orbit_id, expected_artifact_id=expected_artifact_id
        )

    def get_eval_annotations(
        self, experiment_id: str, dataset_id: str, eval_id: str
    ) -> list[AnnotationRecord]:
        """
        Retrieve all annotations for a specific eval sample.

        Returns an empty list if the experiment DB uses an older schema
        without annotation support.

        Args:
            experiment_id (str): The experiment containing the eval.
            dataset_id (str): The dataset the eval belongs to.
            eval_id (str): The eval sample to query.

        Returns:
            list[AnnotationRecord]: Annotations ordered by creation time.

        Example:
        ```python
        tracker = ExperimentTracker()
        annotations = tracker.get_eval_annotations("exp-1", "ds-1", "eval-1")
        for ann in annotations:
            print(f"{ann.name}: {ann.value} by {ann.user}")
        ```
        """
        return self.backend.get_eval_annotations(experiment_id, dataset_id, eval_id)

    def get_span_annotations(
        self, experiment_id: str, trace_id: str, span_id: str
    ) -> list[AnnotationRecord]:
        """
        Retrieve all annotations for a specific span.

        Returns an empty list if the experiment DB uses an older schema
        without annotation support.

        Args:
            experiment_id (str): The experiment containing the trace.
            trace_id (str): The trace containing the span.
            span_id (str): The span to query.

        Returns:
            list[AnnotationRecord]: Annotations ordered by creation time.

        Example:
        ```python
        tracker = ExperimentTracker()
        annotations = tracker.get_span_annotations("exp-1", "trace-abc", "span-1")
        for ann in annotations:
            print(f"{ann.name}: {ann.value} by {ann.user}")
        ```
        """
        return self.backend.get_span_annotations(experiment_id, trace_id, span_id)

    def update_annotation(
        self,
        experiment_id: str,
        annotation_id: str,
        target: Literal["eval", "span"],
        value: int | bool | str | None = None,
        rationale: str | None = None,
    ) -> AnnotationRecord:
        """
        Update an existing annotation's value and/or rationale.

        At least one of ``value`` or ``rationale`` must be provided.

        Args:
            experiment_id (str): The experiment containing the annotation.
            annotation_id (str): The annotation to update.
            target (Literal["eval", "span"]): Whether this is an eval or span
                annotation.
            value (int | bool | str | None): New annotation value. ``None`` to
                leave unchanged.
            rationale (str | None): New rationale text. ``None`` to leave unchanged.

        Returns:
            AnnotationRecord: The updated annotation record.

        Raises:
            ValueError: If no fields are provided to update, the annotation is
                not found, or the experiment uses an older schema.

        Example:
        ```python
        tracker = ExperimentTracker()
        updated = tracker.update_annotation(
            "exp-1", "ann-uuid", "eval",
            value=False,
            rationale="Revised: answer was actually wrong",
        )
        ```
        """
        return self.backend.update_annotation(
            experiment_id,
            annotation_id,
            target,
            value=value,
            rationale=rationale,
        )

    def delete_annotation(
        self, experiment_id: str, annotation_id: str, target: Literal["eval", "span"]
    ) -> None:
        """
        Delete an annotation by ID.

        No-op if the experiment DB uses an older schema without annotation support.

        Args:
            experiment_id (str): The experiment containing the annotation.
            annotation_id (str): The annotation to delete.
            target (Literal["eval", "span"]): Whether this is an eval or span
                annotation.

        Example:
        ```python
        tracker = ExperimentTracker()
        tracker.delete_annotation("exp-1", "ann-uuid", "eval")
        ```
        """
        self.backend.delete_annotation(experiment_id, annotation_id, target)

    def get_eval_annotation_summary(
        self, experiment_id: str, dataset_id: str
    ) -> AnnotationSummary:
        """
        Get an aggregated summary of annotations across all evals in a dataset.

        Returns feedback and expectation annotations grouped by annotation name.
        Feedback items include a ``counts`` dict keyed by value (e.g.
        ``{"true": 3, "false": 1}``). Returns empty lists if the experiment DB
        uses an older schema.

        Args:
            experiment_id (str): The experiment to query.
            dataset_id (str): The dataset to summarize.

        Returns:
            AnnotationSummary: Summary with ``feedback`` and ``expectations`` lists.

        Example:
        ```python
        tracker = ExperimentTracker()
        summary = tracker.get_eval_annotation_summary("exp-1", "ds-1")
        for fb in summary.feedback:
            print(f"{fb.name}: {fb.total} total, counts={fb.counts}")
        for exp in summary.expectations:
            print(f"{exp.name}: {exp.total} total")
        ```
        """
        return self.backend.get_eval_annotation_summary(experiment_id, dataset_id)

    def get_trace_annotation_summary(
        self, experiment_id: str, trace_id: str
    ) -> AnnotationSummary:
        """
        Get an aggregated summary of annotations across all spans in a trace.

        Returns feedback and expectation annotations grouped by annotation name.
        Feedback items include a ``counts`` dict keyed by value. Returns empty
        lists if the experiment DB uses an older schema.

        Args:
            experiment_id (str): The experiment containing the trace.
            trace_id (str): The trace to summarize.

        Returns:
            AnnotationSummary: Summary with ``feedback`` and ``expectations`` lists.

        Example:
        ```python
        tracker = ExperimentTracker()
        summary = tracker.get_trace_annotation_summary("exp-1", "trace-abc")
        for fb in summary.feedback:
            print(f"{fb.name}: {fb.total} total, counts={fb.counts}")
        ```
        """
        return self.backend.get_trace_annotation_summary(experiment_id, trace_id)

    def get_traces_annotation_summaries(
        self, experiment_id: str, trace_ids: list[str]
    ) -> dict[str, AnnotationSummary]:
        return self.backend.get_traces_annotation_summaries(experiment_id, trace_ids)

    def get_all_traces_annotation_summary(
        self, experiment_id: str
    ) -> AnnotationSummary:
        """
        Get an aggregated summary of span annotations across all traces.

        Unlike ``get_trace_annotation_summary`` which scopes to a single trace,
        this method aggregates annotations from every span in the experiment.

        Args:
            experiment_id (str): The experiment to query.

        Returns:
            AnnotationSummary: Summary with ``feedback`` and ``expectations`` lists.

        Example:
        ```python
        tracker = ExperimentTracker()
        summary = tracker.get_all_traces_annotation_summary("exp-1")
        for fb in summary.feedback:
            print(f"{fb.name}: {fb.total} total, counts={fb.counts}")
        ```
        """
        return self.backend.get_all_traces_annotation_summary(experiment_id)

    def get_experiment_ddl_version(self, experiment_id: str) -> int:
        """
        Retrieve the schema version of the experiment database.

        The version corresponds to ``PRAGMA user_version`` in the SQLite DB.
        Version 0 indicates a legacy DB without annotation table support.

        Args:
            experiment_id (str): The experiment to check.

        Returns:
            int: The schema version number.

        Example:
        ```python
        tracker = ExperimentTracker()
        version = tracker.get_experiment_ddl_version("exp-1")
        if version < 1:
            print("This experiment does not support annotations")
        ```
        """
        return self.backend.get_experiment_ddl_version(experiment_id)

    def get_group(self, group_id: str) -> Group | None:
        """
        Retrieve a group by ID.

        Args:
            group_id (str): The group to look up.

        Returns:
            Group | None: The group metadata, or ``None`` if not found.

        Example:
        ```python
        tracker = ExperimentTracker()
        group = tracker.get_group("group-uuid")
        if group:
            print(group.name)
        ```
        """
        return self.backend.get_group(group_id)

    def update_group(
        self,
        group_id: str,
        name: str | None = None,
        description: str | None = None,
        tags: list[str] | None = None,
    ) -> Group | None:
        """
        Update group metadata.

        Only the provided fields are updated; ``None`` values are ignored.

        Args:
            group_id (str): The group to update.
            name (str | None): New group name.
            description (str | None): New group description.
            tags (list[str] | None): New list of tags.

        Returns:
            Group | None: The updated group, or ``None`` if not found.

        Example:
        ```python
        tracker = ExperimentTracker()
        tracker.update_group("group-uuid", name="Production Models")
        ```
        """
        return self.backend.update_group(
            group_id, name=name, description=description, tags=tags
        )

    def delete_group(self, group_id: str) -> None:
        """
        Delete a group by ID.

        Args:
            group_id (str): The group to delete.

        Example:
        ```python
        tracker = ExperimentTracker()
        tracker.delete_group("group-uuid")
        ```
        """
        self.backend.delete_group(group_id)

    def list_groups_pagination(
        self,
        limit: int = 20,
        cursor_str: str | None = None,
        sort_by: str = "created_at",
        order: Literal["asc", "desc"] = "desc",
        search: str | None = None,
    ) -> PaginatedResponse[Group]:
        """
        Retrieve a paginated list of groups.

        Args:
            limit (int): Maximum number of groups per page. Defaults to 20.
            cursor_str (str | None): Pagination cursor from a previous response.
            sort_by (str): Sort field. Defaults to ``'created_at'``.
            order (str): Sort order, ``'asc'`` or ``'desc'``. Defaults to ``'desc'``.
            search (str | None): Optional substring filter on group name.

        Returns:
            PaginatedResponse[Group]: Page of groups with pagination cursor.

        Example:
        ```python
        tracker = ExperimentTracker()
        page = tracker.list_groups_pagination(limit=10, search="prod")
        for group in page.items:
            print(group.name)
        ```
        """
        return self.backend.list_groups_pagination(
            limit=limit,
            cursor_str=cursor_str,
            sort_by=sort_by,
            order=order,
            search=search,
        )

    def validate_experiments_search(self, search: str | None = None) -> None:
        return self.backend.validate_experiments_search(search)

    def validate_evals_filter(self, search: str | None = None) -> None:
        return self.backend.validate_evals_filter(search)

    def validate_traces_filter(self, search: str | None = None) -> None:
        return self.backend.validate_traces_filter(search)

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
        """
        Retrieve a paginated list of experiments within a group.

        Args:
            group_id (str): The group to query.
            limit (int): Maximum number of experiments per page. Defaults to 20.
            cursor_str (str | None): Pagination cursor from a previous response.
            sort_by (str): Sort field. Defaults to ``'created_at'``.
            order (str): Sort order, ``'asc'`` or ``'desc'``. Defaults to ``'desc'``.
            search (str | None): Optional string for filtering experiments by sql-like query.
            json_sort_column (str | None): Resolved JSON column for sorting by
                static param or dynamic metric keys.

        Returns:
            PaginatedResponse[Experiment]: Page of experiments with pagination cursor.

        Example:
        ```python
        tracker = ExperimentTracker()
        page = tracker.list_group_experiments_pagination("group-uuid", limit=5)
        for exp in page.items:
            print(exp.name, exp.tags)
        ```
        """
        return self.backend.list_group_experiments_pagination(
            group_id,
            limit=limit,
            cursor_str=cursor_str,
            sort_by=sort_by,
            order=order,
            search=search,
            json_sort_column=json_sort_column,
        )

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
        return self.backend.list_groups_experiments_pagination(
            group_ids,
            limit=limit,
            cursor_str=cursor_str,
            sort_by=sort_by,
            order=order,
            search=search,
            json_sort_column=json_sort_column,
        )

    def get_group_experiments_static_params_keys(self, group_id: str) -> list[str]:
        """
        Retrieve all distinct static parameter keys across experiments in a group.

        Useful for building comparison tables where each column is a parameter.

        Args:
            group_id (str): The group to query.

        Returns:
            list[str]: Sorted list of distinct parameter key names.

        Example:
        ```python
        tracker = ExperimentTracker()
        keys = tracker.get_group_experiments_static_params_keys("group-uuid")
        # e.g. ["batch_size", "learning_rate", "model_architecture"]
        ```
        """
        return self.backend.get_group_experiments_static_params_keys(group_id)

    def get_group_experiments_dynamic_metrics_keys(self, group_id: str) -> list[str]:
        """
        Retrieve all distinct dynamic metric keys across experiments in a group.

        Useful for building comparison charts where each series is a metric.

        Args:
            group_id (str): The group to query.

        Returns:
            list[str]: Sorted list of distinct metric key names.

        Example:
        ```python
        tracker = ExperimentTracker()
        keys = tracker.get_group_experiments_dynamic_metrics_keys("group-uuid")
        # e.g. ["eval_accuracy", "train_loss", "val_loss"]
        ```
        """
        return self.backend.get_group_experiments_dynamic_metrics_keys(group_id)

    def resolve_experiment_sort_column(self, group_id: str, sort_by: str) -> str | None:
        """
        Resolve a sort key to the underlying column expression for experiment queries.

        Used to translate user-facing sort keys (e.g. ``'static.learning_rate'``)
        into the SQL expression needed for sorting.

        Args:
            group_id (str): The group context for resolution.
            sort_by (str): The sort key to resolve.

        Returns:
            str | None: The resolved SQL column expression, or ``None`` if invalid.

        Example:
        ```python
        tracker = ExperimentTracker()
        col = tracker.resolve_experiment_sort_column("group-uuid", "static.lr")
        ```
        """
        return self.backend.resolve_experiment_sort_column(group_id, sort_by)

    def resolve_groups_experiment_sort_column(
        self, group_ids: list[str], sort_by: str
    ) -> str | None:
        return self.backend.resolve_groups_experiment_sort_column(group_ids, sort_by)

    def update_model(
        self,
        model_id: str,
        name: str | None = None,
        tags: list[str] | None = None,
        description: str | None = None,
    ) -> Model | None:
        """
        Update model metadata.

        Only the provided fields are updated; ``None`` values are ignored.

        Args:
            model_id (str): The model to update.
            name (str | None): New model name.
            tags (list[str] | None): New list of tags.

        Returns:
            Model | None: The updated model, or ``None`` if not found.

        Example:
        ```python
        tracker = ExperimentTracker()
        tracker.update_model("model-uuid", name="v2-finetuned", tags=["prod"])
        ```
        """
        return self.backend.update_model(
            model_id, name=name, tags=tags, description=description
        )

    def delete_model(self, model_id: str) -> None:
        """
        Delete a model by ID.

        Args:
            model_id (str): The model to delete.

        Example:
        ```python
        tracker = ExperimentTracker()
        tracker.delete_model("model-uuid")
        ```
        """
        self.backend.delete_model(model_id)

    def list_experiment_models(self, experiment_id: str) -> list[Model]:
        """
        Retrieve all models associated with an experiment.

        Args:
            experiment_id (str): The experiment to query.

        Returns:
            list[Model]: List of models linked to the experiment.

        Example:
        ```python
        tracker = ExperimentTracker()
        models = tracker.list_experiment_models("exp-1")
        for model in models:
            print(f"{model.name} ({model.size} bytes)")
        ```
        """
        return self.backend.list_experiment_models(experiment_id)

    def enable_tracing(self) -> None:
        """
        Enable OpenTelemetry tracing for the experiment.

        Sets up automatic tracing of function calls and links traces to the experiment.
        Useful for tracking execution flow in ML pipelines.

        Example:
        ```python
        tracker = ExperimentTracker()
        tracker.enable_tracing()
        exp_id = tracker.start_experiment()
        # All traced functions will be logged to this experiment
        ```
        """
        from luml.experiments.tracing import setup_tracing, set_experiment_tracker  # noqa: I001

        setup_tracing()
        set_experiment_tracker(self)

    def export(
        self, output_path: str, experiment_id: str | None = None
    ) -> "ExperimentReference":
        """
        Export the entire experiment tracking data and save as an artifact.

        Args:
            experiment_id:
            output_path: Path to save the exported artifact.

        Example:
        ```python
        tracker = ExperimentTracker()
        exp_id = tracker.start_experiment()
        # Log data...
        tracker.end_experiment()
        tracker.export("experiment_data.tar", experiment_id=exp_id)
        ```
        """
        from luml.artifacts.experiment import save_experiment

        experiment_id = experiment_id or self.current_experiment_id
        if experiment_id is None:
            raise ValueError("No active experiment. Call start_experiment() first.")
        return save_experiment(self, experiment_id, output_path=output_path)
