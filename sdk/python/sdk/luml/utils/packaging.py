import io
import json
import os
import re
import stat
import tarfile
import tempfile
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
REFERENCE_PROFILE_FILENAME = "reference_profile.json"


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
    (the training features) and writes the plain-JSON result into the artifact as
    ``reference_profile.json``. Call it *after* ``builder.save(path)``: the profile has
    to sit at the root of the archive, next to ``manifest.json``, because that is where
    the model server reads it from — the builder's file API would nest it under
    ``variant_artifacts/extra_files/``, where the profile is never found. Producer tags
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
    """Write ``reference_profile.json`` into the root of an fnnx tar artifact.

    Every existing member (manifest, estimator, variant artifacts, …) is copied through
    unchanged and any previous profile member is replaced, so the call is idempotent.
    Requested producer tags are added to the bundled manifest in the same atomic
    rewrite.
    """
    payload = json.dumps(profile).encode("utf-8")

    with open(artifact_path, "rb") as handle:
        source = io.BytesIO(handle.read())

    output = io.BytesIO()
    with (
        tarfile.open(fileobj=source, mode="r:*") as src,
        tarfile.open(fileobj=output, mode="w") as dst,
    ):
        manifest_found = False
        for member in src.getmembers():
            if member.name == REFERENCE_PROFILE_FILENAME:
                continue
            content = src.extractfile(member) if member.isreg() else None
            if member.name == "manifest.json":
                manifest_found = True
                if additional_producer_tags:
                    if content is None:
                        raise ValueError("Artifact manifest cannot be read")
                    manifest = json.loads(content.read())
                    producer_tags = manifest.get("producer_tags")
                    if not isinstance(producer_tags, list) or not all(
                        isinstance(tag, str) for tag in producer_tags
                    ):
                        raise ValueError("Artifact manifest has invalid producer_tags")
                    manifest["producer_tags"] = list(
                        dict.fromkeys(producer_tags + additional_producer_tags)
                    )
                    manifest_payload = json.dumps(manifest).encode("utf-8")
                    member.size = len(manifest_payload)
                    content = io.BytesIO(manifest_payload)
            dst.addfile(member, content)

        if additional_producer_tags and not manifest_found:
            raise ValueError("Artifact manifest is missing")

        info = tarfile.TarInfo(name=REFERENCE_PROFILE_FILENAME)
        info.size = len(payload)
        info.mode = 0o644
        dst.addfile(info, io.BytesIO(payload))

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
            handle.write(output.getvalue())
        os.chmod(temporary_path, artifact_mode)
        os.replace(temporary_path, artifact_path)
        temporary_path = None
    finally:
        if temporary_path is not None:
            with suppress(FileNotFoundError):
                os.unlink(temporary_path)
