import io
import json
import os
import re
import stat
import tarfile
import tempfile
import uuid
from collections.abc import Callable, Iterable, Sequence
from contextlib import suppress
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
    """Compute the monitoring reference profile and embed it in a saved artifact.

    Runs the canonical, dependency-light profile computation over ``reference_data``
    (the training features) and stores the plain-JSON result as a metadata entry (see
    ``embed_reference_profile``). Call it *after* ``builder.save(path)``. Producer tags
    supplied through ``additional_producer_tags`` are stamped in the same rewrite.

    The pandas-dependent canonical module is imported lazily so importing this module
    (and packaging without ``reference_data``) stays pandas-optional.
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
    embed_reference_profile(
        artifact_path,
        profile,
        additional_producer_tags=additional_producer_tags,
    )
    return profile


def embed_reference_profile(
    artifact_path: str,
    profile: dict[str, Any],
    *,
    additional_producer_tags: list[str] | None = None,
) -> None:
    """Store the profile in an fnnx tar artifact as a metadata entry.

    The entry is tagged ``REFERENCE_PROFILE_TAG`` and written to its own
    ``meta-<hex>.json`` sidecar; the profile is its auxiliary file
    ``meta_artifacts/<entry-id>/reference_profile.json``. Earlier profile entries and
    their files are dropped, so the call is idempotent. Requested producer tags are
    added to the bundled manifest in the same atomic rewrite.
    """
    from luml import __version__ as luml_sdk_version

    with open(artifact_path, "rb") as handle:
        source = io.BytesIO(handle.read())

    output = io.BytesIO()
    with (
        tarfile.open(fileobj=source, mode="r:*") as src,
        tarfile.open(fileobj=output, mode="w") as dst,
    ):
        members = src.getmembers()
        stale_ids = _stale_profile_entry_ids(src, members)
        manifest_found = False
        for member in members:
            if _is_entry_file(member.name, stale_ids):
                continue
            content = src.extractfile(member) if member.isreg() else None
            if member.name == "manifest.json":
                manifest_found = True
                if additional_producer_tags:
                    if content is None:
                        raise ValueError("Artifact manifest cannot be read")
                    stamped = _stamp_producer_tags(
                        content.read(), additional_producer_tags
                    )
                    member.size = len(stamped)
                    content = io.BytesIO(stamped)
            elif content is not None and META_FILE_PATTERN.match(member.name):
                raw = content.read()
                entries = _parse_meta_entries(raw) or []
                kept = [entry for entry in entries if not _is_profile_entry(entry)]
                if len(kept) == len(entries):
                    content = io.BytesIO(raw)
                elif not kept and member.name != "meta.json":
                    continue
                else:
                    rewritten = json.dumps(kept).encode("utf-8")
                    member.size = len(rewritten)
                    content = io.BytesIO(rewritten)
            dst.addfile(member, content)

        if additional_producer_tags and not manifest_found:
            raise ValueError("Artifact manifest is missing")

        entry_id = (
            REFERENCE_PROFILE_TAG.replace(":", "~c~").replace("/", "~s~")
            + "~~et~~"
            + uuid.uuid4().hex
        )
        entry = {
            "id": entry_id,
            "producer": FNNX_PRODUCER_NAME,
            "producer_version": luml_sdk_version,
            "producer_tags": [REFERENCE_PROFILE_TAG],
            "payload": {},
        }
        _add_tar_file(
            dst, f"meta-{uuid.uuid4().hex}.json", json.dumps([entry]).encode("utf-8")
        )
        _add_tar_file(
            dst,
            reference_profile_member(entry_id),
            json.dumps(profile).encode("utf-8"),
        )

    _replace_atomically(artifact_path, output.getvalue())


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


def _stale_profile_entry_ids(
    tar: tarfile.TarFile, members: list[tarfile.TarInfo]
) -> set[str]:
    stale: set[str] = set()
    for member in members:
        if not (member.isreg() and META_FILE_PATTERN.match(member.name)):
            continue
        handle = tar.extractfile(member)
        for entry in (_parse_meta_entries(handle.read()) if handle else None) or []:
            if _is_profile_entry(entry) and _is_path_safe_id(entry.get("id")):
                stale.add(entry["id"])
    return stale


def _is_entry_file(name: str, entry_ids: set[str]) -> bool:
    parts = name.split("/")
    return len(parts) > 2 and parts[0] == "meta_artifacts" and parts[1] in entry_ids


def _stamp_producer_tags(raw_manifest: bytes, tags: list[str]) -> bytes:
    manifest = json.loads(raw_manifest)
    producer_tags = manifest.get("producer_tags")
    if not isinstance(producer_tags, list) or not all(
        isinstance(tag, str) for tag in producer_tags
    ):
        raise ValueError("Artifact manifest has invalid producer_tags")
    manifest["producer_tags"] = list(dict.fromkeys(producer_tags + tags))
    return json.dumps(manifest).encode("utf-8")


def _add_tar_file(tar: tarfile.TarFile, name: str, payload: bytes) -> None:
    info = tarfile.TarInfo(name=name)
    info.size = len(payload)
    info.mode = 0o644
    tar.addfile(info, io.BytesIO(payload))


def _replace_atomically(artifact_path: str, data: bytes) -> None:
    artifact_mode = stat.S_IMODE(os.stat(artifact_path).st_mode)
    artifact_dir = os.path.dirname(os.path.abspath(artifact_path))
    temporary_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=artifact_dir,
            prefix=".luml-profile-",
            delete=False,
        ) as handle:
            temporary_path = handle.name
            handle.write(data)
        os.chmod(temporary_path, artifact_mode)
        os.replace(temporary_path, artifact_path)
        temporary_path = None
    finally:
        if temporary_path is not None:
            with suppress(FileNotFoundError):
                os.unlink(temporary_path)
