import json
import re
import tarfile
import uuid
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

import numpy as np
from fnnx.extras.builder import (
    PYTHON_VERSION,
    PyfuncBuilder as FnnxPyfuncBuilder,
)
from fnnx.extras.pydantic_models.envs import (
    PipCondition,
    PipDependency,
    Python3_CondaPip,
)
from fnnx.extras.pydantic_models.manifest import (
    JSON,
    NDJSON,
)

from luml._constants import FNNX_PRODUCER_NAME

try:
    import scipy.sparse as sp
except ImportError:  # pragma: no cover - optional dependency
    sp = None

try:
    import pandas as pd
except ImportError:  # pragma: no cover - optional dependency
    pd = None


from luml.utils.deps import add_local_modules, find_dependencies
from luml.utils.imports import get_version

if TYPE_CHECKING:
    from luml.utils.reference_profile import TaskType

TABULAR_MONITORING_TAG = FNNX_PRODUCER_NAME + "::tabular_monitoring:v1"
REFERENCE_PROFILE_TAG = FNNX_PRODUCER_NAME + "::reference_profile:v1"
REFERENCE_PROFILE_FILENAME = "reference_profile.json"
META_FILE_PATTERN = re.compile(r"^meta(-[^/]+)?\.json$")


@dataclass(frozen=True)
class Dependency:
    """A pip requirement optionally limited to CPU or CUDA environments."""

    package: str
    accelerators: list[str] | None = None
    extra_pip_args: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.package, str) or not self.package.strip():
            raise ValueError("package must be a nonempty requirement string")
        if self.accelerators is not None and (
            not isinstance(self.accelerators, list)
            or any(value not in ("cpu", "cuda") for value in self.accelerators)
        ):
            raise ValueError("accelerators must be a list containing only cpu or cuda")
        if self.extra_pip_args is not None and not isinstance(self.extra_pip_args, str):
            raise TypeError("extra_pip_args must be a string")


class PyfuncBuilder(FnnxPyfuncBuilder):
    def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401
        super().__init__(*args, **kwargs)
        self._meta_entries: list[dict[str, Any]] = []
        self._meta_files: dict[str, str] = {}

    def add_metadata(
        self,
        tag: str,
        payload: dict[str, Any],
        files: dict[str, str] | None = None,
    ) -> str:
        """Add an fnnx metadata entry tagged ``tag``, written to ``meta.json`` on save.

        ``files`` maps names to text contents stored under
        ``meta_artifacts/<entry-id>/``. Returns the entry id.
        """
        if self.create_meta_callback not in (None, self._write_metadata):
            raise ValueError("builder already has a custom metadata callback")
        entry_id = _meta_entry_id(tag)
        self._meta_entries.append(
            {"id": entry_id, "producer_tags": [tag], "payload": payload}
        )
        for name, content in (files or {}).items():
            self._meta_files[f"meta_artifacts/{entry_id}/{name}"] = content
        self.create_meta_callback = self._write_metadata
        return entry_id

    def _write_metadata(self, file: Any) -> None:  # noqa: ANN401
        entries = [
            {
                **entry,
                "producer": self._producer_name,
                "producer_version": self._producer_version,
            }
            for entry in self._meta_entries
        ]
        file.create_file("meta.json", json.dumps(entries))
        for path, content in self._meta_files.items():
            file.create_file(path, content)

    # remove when fnnx's builder supports dependency conditions and pip arguments
    def add_runtime_dependency(self, dep: str | Dependency) -> None:
        if not isinstance(dep, str | Dependency):
            raise TypeError("dependency must be a string or Dependency")
        self._rt_dependencies.append(dep)

    def _make_env(self) -> dict[str, Any]:
        dependencies = []
        for dep in self._rt_dependencies:
            if isinstance(dep, Dependency):
                dependencies.append(
                    PipDependency(
                        package=dep.package,
                        condition=PipCondition(accelerator=dep.accelerators)
                        if dep.accelerators is not None
                        else None,
                        extra_pip_args=dep.extra_pip_args,
                    )
                )
            else:
                dependencies.append(PipDependency(package=dep))
        return {
            "python3::conda_pip": Python3_CondaPip(
                python_version=getattr(self, "_python_version", None) or PYTHON_VERSION,
                build_dependencies=self._build_dependencies,
                dependencies=dependencies,
            ).model_dump()
        }


def strip_local_version(version: str) -> str:
    """Return the public version used for portable package pins."""
    return version.split("+", 1)[0]


def cuda_build_name(runtime: str) -> str:
    """Convert a CUDA major.minor runtime version to its wheel build name."""
    if (
        not isinstance(runtime, str)
        or re.fullmatch(r"[1-9][0-9]*\.[0-9]+", runtime) is None
    ):
        raise ValueError("CUDA runtime must be a major.minor version, such as 13.2")
    return "cu" + runtime.replace(".", "")


def accelerator_tags(cuda_runtime: str | None) -> list[str]:
    """Declare CPU support and, when present, one CUDA runtime build."""
    tags = [FNNX_PRODUCER_NAME + "::accelerator_cpu:v1"]
    if cuda_runtime is not None:
        cuda_build_name(cuda_runtime)
        major, minor = cuda_runtime.split(".")
        tags += [
            f"{FNNX_PRODUCER_NAME}::accelerator_cuda{major}:v1",
            f"{FNNX_PRODUCER_NAME}::cuda_runtime_{major}_{minor}:v1",
        ]
    return tags


def resolve_dtype(dtype: Any) -> str:  # noqa: ANN401
    if pd is not None:
        if isinstance(dtype, pd.CategoricalDtype):
            return "str"
        if isinstance(dtype, pd.api.extensions.ExtensionDtype):
            if pd.api.types.is_float_dtype(dtype):
                return "float"
            if pd.api.types.is_integer_dtype(dtype):
                return "int"
            return "str"
    if np.issubdtype(dtype, np.floating):
        return "float"
    if np.issubdtype(dtype, np.integer):
        return "int"
    return "str"


def normalize_inputs(  # noqa: C901
    inputs: Any,  # noqa: ANN401
    input_format: str,
    allow_dmatrix: bool = False,
) -> tuple[object, list[str], dict[str, list[str]]]:
    categorical_features: dict[str, list[str]] = {}

    if pd is not None and isinstance(inputs, pd.DataFrame):
        input_order = list(inputs.columns)
        for col in input_order:
            if isinstance(inputs[col].dtype, pd.CategoricalDtype):
                categorical_features[col] = list(inputs[col].dtype.categories)
        return inputs, input_order, categorical_features

    if allow_dmatrix:
        try:
            import xgboost as xgb
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise ImportError(
                "xgboost is required when allow_dmatrix=True to handle DMatrix inputs."
            ) from exc

        if isinstance(inputs, xgb.DMatrix):
            feature_names = inputs.feature_names
            if feature_names is None:
                feature_names = [f"x{i}" for i in range(inputs.num_col())]
            return inputs, list(feature_names), categorical_features

    if sp is not None and sp.issparse(inputs):
        if input_format != "native":
            raise ValueError("Sparse requires input_format='native'")
        if inputs.ndim < 2:
            raise ValueError("Input must be at least 2D")
        input_order = [f"x{i}" for i in range(inputs.shape[1])]
        return inputs, input_order, categorical_features

    # numpy fallback
    arr = np.asarray(inputs)
    if arr.ndim < 2:
        raise ValueError("Input must be at least 2D")
    input_order = [f"x{i}" for i in range(arr.shape[1])]
    return arr, input_order, categorical_features


def add_unified_inputs(
    builder: FnnxPyfuncBuilder,
    inputs: Any,  # noqa: ANN401
    input_order: list[str],
    categorical_features: dict[str, list[str]],
    feature_types: list[str] | None = None,
) -> None:
    for i, name in enumerate(input_order):
        if name in categorical_features:
            dtype = "str"
        elif pd is not None and isinstance(inputs, pd.DataFrame):
            dtype = resolve_dtype(inputs[name].dtype)
        elif feature_types and i < len(feature_types):
            ftype = feature_types[i]
            if ftype in ("float", "f"):
                dtype = "float"
            elif ftype in ("int", "i"):
                dtype = "int"
            else:
                dtype = "str"
        else:
            dtype = "float"

        builder.add_input(
            NDJSON(
                name=name,
                content_type="NDJSON",
                dtype=f"Array[{dtype}]",
                shape=["batch"],
            )
        )


def add_unified_output(
    builder: FnnxPyfuncBuilder,
    estimator: Any,  # noqa: ANN401
    x: Any,  # noqa: ANN401
    output_name: str = "y",
) -> None:
    y_pred = estimator.predict(x)
    y_array = np.asarray(y_pred)

    y_shape = ["batch"] + list(y_array.shape[1:])
    y_dtype = resolve_dtype(y_array.dtype)

    builder.add_output(
        NDJSON(
            name=output_name,
            content_type="NDJSON",
            dtype=f"Array[{y_dtype}]",
            shape=y_shape,
        )
    )


def add_native_io(
    builder: FnnxPyfuncBuilder,
    input_schema: Any,  # noqa: ANN401
    output_schema: Any,  # noqa: ANN401
    output_name: str,
) -> None:
    builder.define_dtype("ext::input", input_schema)
    builder.define_dtype("ext::output", output_schema)

    builder.add_input(JSON(name="payload", content_type="JSON", dtype="ext::input"))
    builder.add_output(JSON(name=output_name, content_type="JSON", dtype="ext::output"))


def add_dependencies(
    builder: FnnxPyfuncBuilder,
    dependencies: Literal["default"] | Literal["all"] | Sequence[str | Dependency],
    extra_dependencies: Sequence[str | Dependency] | None,
    extra_code_modules: list[str] | Literal["auto"] | None,
    default_packages: list[str],
    exclude_modules: Iterable[str] = (),
) -> None:
    if dependencies == "all":
        pip_deps, _ = find_dependencies()

    elif dependencies == "default":
        pip_deps = [
            f"{package}=={get_version(package)}" for package in default_packages
        ]
        builder.add_fnnx_runtime_dependency()

    else:  # explicit list
        pip_deps = dependencies

    for dep in [*pip_deps, *(extra_dependencies or [])]:
        if isinstance(dep, Dependency):
            if not isinstance(builder, PyfuncBuilder):
                raise TypeError(
                    "Dependency requires luml.utils.packaging.PyfuncBuilder"
                )
            builder.add_runtime_dependency(dep)
        else:
            # local wheel tags are unavailable from the default package index
            builder.add_runtime_dependency(
                re.sub(r"(==\s*[^;\s,+]+)\+[^;\s,]+", r"\1", dep)
            )

    add_local_modules(builder, extra_code_modules, exclude=exclude_modules)


def is_sklearn_estimator(obj: object, estimator_cls: type | None) -> bool:
    if estimator_cls is None:
        return False
    return isinstance(obj, estimator_cls)


def add_reference_profile_metadata(
    builder: PyfuncBuilder, profile: dict[str, Any]
) -> str:
    """Add the profile to ``builder`` as the ``REFERENCE_PROFILE_TAG`` metadata entry.

    The profile becomes ``meta_artifacts/<entry-id>/reference_profile.json``.
    """
    return builder.add_metadata(
        REFERENCE_PROFILE_TAG,
        {},
        files={REFERENCE_PROFILE_FILENAME: json.dumps(profile)},
    )


def add_reference_profile(
    artifact_path: str,
    reference_data: Any,  # noqa: ANN401
    task_type: "TaskType",
    predict: Callable[[Any], Any],
    *,
    predict_proba: Callable[[Any], Any] | None = None,
    output_names: list[str] | None = None,
    class_names: list[str] | None = None,
    horizons: list[str] | None = None,
    additional_producer_tags: list[str] | None = None,
) -> dict[str, Any]:
    """Compute the monitoring reference profile and append it to a saved artifact.

    See ``append_reference_profile`` for how it is stored. The pandas-dependent
    canonical module is imported lazily so importing this module (and packaging
    without ``reference_data``) stays pandas-optional.
    """
    from luml.utils.reference_profile import build_reference_profile

    profile = build_reference_profile(
        reference_data,
        task_type,
        predict,
        predict_proba=predict_proba,
        output_names=output_names,
        class_names=class_names,
        horizons=horizons,
    )
    append_reference_profile(
        artifact_path,
        profile,
        additional_producer_tags=additional_producer_tags,
    )
    return profile


def append_reference_profile(
    artifact_path: str,
    profile: dict[str, Any],
    *,
    additional_producer_tags: list[str] | None = None,
) -> None:
    """Append the profile to a saved fnnx artifact without rewriting any member.

    The ``REFERENCE_PROFILE_TAG`` entry goes into a new ``meta-<hex>.json`` sidecar,
    the profile into ``meta_artifacts/<entry-id>/reference_profile.json``, and
    producer tags missing from the effective manifest into a new
    ``manifest-<hex>.patch.json``. An artifact that already carries a profile is
    refused, since an append cannot replace it.
    """
    from luml import __version__ as luml_sdk_version
    from luml.artifacts._base import DiskReference, append_members

    if read_reference_profile(artifact_path) is not None:
        raise ValueError("Artifact already has a reference profile")
    producer_tags = DiskReference(artifact_path).get_manifest().get("producer_tags")
    if not isinstance(producer_tags, list) or not all(
        isinstance(tag, str) for tag in producer_tags
    ):
        raise ValueError("Artifact manifest has invalid producer_tags")

    entry_id = _meta_entry_id(REFERENCE_PROFILE_TAG)
    entry = {
        "id": entry_id,
        "producer": FNNX_PRODUCER_NAME,
        "producer_version": luml_sdk_version,
        "producer_tags": [REFERENCE_PROFILE_TAG],
        "payload": {},
    }
    members = {
        f"meta-{uuid.uuid4().hex}.json": json.dumps([entry]).encode("utf-8"),
        reference_profile_member(entry_id): json.dumps(profile).encode("utf-8"),
    }
    patch = [
        {"op": "add", "path": "/producer_tags/-", "value": tag}
        for tag in dict.fromkeys(additional_producer_tags or [])
        if tag not in producer_tags
    ]
    if patch:
        members[f"manifest-{uuid.uuid4().hex}.patch.json"] = json.dumps(patch).encode()
    append_members(artifact_path, members)


def _meta_entry_id(tag: str) -> str:
    return tag.replace(":", "~c~").replace("/", "~s~") + "~~et~~" + uuid.uuid4().hex


def reference_profile_member(entry_id: str) -> str:
    return f"meta_artifacts/{entry_id}/{REFERENCE_PROFILE_FILENAME}"


def read_reference_profile(artifact_path: str) -> dict[str, Any] | None:
    """Return the profile an fnnx tar artifact carries, or ``None`` without one.

    Metadata files are read in fnnx order (``meta.json``, then sidecars by name) and
    the last entry tagged ``REFERENCE_PROFILE_TAG`` wins.
    """
    with tarfile.open(artifact_path, "r:*") as tar:
        files = {member.name: member for member in tar.getmembers() if member.isreg()}
        entry_id: str | None = None
        for name in ordered_meta_files(files):
            handle = tar.extractfile(files[name])
            entries = _parse_meta_entries(handle.read()) if handle else None
            for entry in entries or []:
                if _is_profile_entry(entry) and _is_path_safe_id(entry.get("id")):
                    entry_id = entry["id"]
        if entry_id is None:
            return None
        member = files.get(reference_profile_member(entry_id))
        handle = tar.extractfile(member) if member is not None else None
        if handle is None:
            return None
        profile = json.loads(handle.read())
        return profile if isinstance(profile, dict) else None


def ordered_meta_files(names: Iterable[str]) -> list[str]:
    sidecars = sorted(
        name for name in names if name != "meta.json" and META_FILE_PATTERN.match(name)
    )
    return (["meta.json"] if "meta.json" in names else []) + sidecars


def _parse_meta_entries(raw: bytes) -> list[Any] | None:
    try:
        entries = json.loads(raw)
    except ValueError:
        return None
    return entries if isinstance(entries, list) else None


def _is_profile_entry(entry: Any) -> bool:  # noqa: ANN401
    if not isinstance(entry, dict):
        return False
    tags = entry.get("producer_tags")
    return isinstance(tags, list) and REFERENCE_PROFILE_TAG in tags


def _is_path_safe_id(entry_id: Any) -> bool:  # noqa: ANN401
    return (
        isinstance(entry_id, str)
        and entry_id not in {"", ".", ".."}
        and "/" not in entry_id
    )
