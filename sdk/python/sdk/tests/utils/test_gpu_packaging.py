import json
import tarfile
from pathlib import Path

import numpy as np
import pytest
from fnnx.envs._common import select_pip_deps
from fnnx.extras.builder import (
    PYTHON_VERSION,
    PyfuncBuilder as FnnxPyfuncBuilder,
)

from luml.integrations.function import save_function
from luml.integrations.function.packaging._templates.pyfunc import FunctionFunc
from luml.utils.packaging import (
    Dependency,
    PyfuncBuilder,
    accelerator_tags,
    add_dependencies,
    cuda_build_name,
    strip_local_version,
)


@pytest.mark.parametrize("argument", ["dependencies", "extra_dependencies"])
def test_save_function_records_dependencies_per_accelerator(
    tmp_path: Path, argument: str
) -> None:
    dependencies = [
        Dependency("torch==2.15.0", ["cpu"], "--index-url https://example.org/cpu"),
        Dependency("torch==2.15.0", ["cuda"], "--index-url https://example.org/cu132"),
    ]
    ref = save_function(
        lambda inputs, state: {"y": inputs["x"]},
        inputs={"x": np.array([1])},
        extra_code_modules=[],
        path=str(tmp_path / "model.luml"),
        **{argument: dependencies},
    )
    with tarfile.open(ref.path) as archive:
        member = archive.extractfile("env.json")
        assert member is not None
        entries = json.load(member)["python3::conda_pip"]["dependencies"]
    torch = [entry for entry in entries if entry["package"].startswith("torch==")]
    assert torch == [
        {
            "package": "torch==2.15.0",
            "condition": {"accelerator": ["cpu"], "os": None, "platform": None},
            "extra_pip_args": "--index-url https://example.org/cpu",
        },
        {
            "package": "torch==2.15.0",
            "condition": {"accelerator": ["cuda"], "os": None, "platform": None},
            "extra_pip_args": "--index-url https://example.org/cu132",
        },
    ]
    for accelerator, index in [("cpu", 0), ("cuda", 1), ("CUDA", 1)]:
        assert select_pip_deps(torch, accelerator) == [
            {
                "package": "torch==2.15.0",
                "extra_pip_args": dependencies[index].extra_pip_args,
            }
        ]
    assert select_pip_deps(torch, "cuda:0") == []
    assert select_pip_deps(torch, "gpu") == []


def test_plain_dependencies_keep_the_existing_environment() -> None:
    old = FnnxPyfuncBuilder(FunctionFunc)
    new = PyfuncBuilder(FunctionFunc)
    for builder in (old, new):
        add_dependencies(builder, ["numpy==2.0.0"], ["cloudpickle==3.1.2"], [], [])
        builder.add_build_dependency("pip")
        builder.add_fnnx_runtime_dependency()
    assert old._make_env() == new._make_env()


def test_builder_without_python_version_uses_the_interpreter_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    builder = PyfuncBuilder(FunctionFunc)
    # fnnx 0.0.8 does not set this attribute
    monkeypatch.delattr(builder, "_python_version", raising=False)
    builder.add_runtime_dependency("numpy==2.0.0")
    environment = builder._make_env()["python3::conda_pip"]
    assert environment["python_version"] == PYTHON_VERSION
    assert environment["dependencies"] == [
        {"package": "numpy==2.0.0", "condition": None, "extra_pip_args": None}
    ]


def test_builder_preserves_an_explicit_python_version() -> None:
    builder = PyfuncBuilder(FunctionFunc, python_version="3.11.9")
    assert builder._make_env()["python3::conda_pip"]["python_version"] == "3.11.9"


@pytest.mark.parametrize(
    "accelerators", [["gpu"], ["cuda:0"], ["CPU"], ["cpu", "mps"], "cpu"]
)
def test_invalid_accelerators_are_refused(accelerators: list[str] | str) -> None:
    with pytest.raises(ValueError, match="cpu.*cuda"):
        Dependency("torch==2.15.0", accelerators)  # ty: ignore[invalid-argument-type]


@pytest.mark.parametrize("accelerators", [None, [], ["cpu", "cuda"]])
def test_unconditional_and_shared_dependencies(accelerators: list[str] | None) -> None:
    builder = PyfuncBuilder(FunctionFunc)
    builder.add_runtime_dependency(Dependency("numpy", accelerators))
    entries = builder._make_env()["python3::conda_pip"]["dependencies"]
    assert select_pip_deps(entries, "cpu") == [
        {"package": "numpy", "extra_pip_args": None}
    ]
    assert select_pip_deps(entries, "cuda") == [
        {"package": "numpy", "extra_pip_args": None}
    ]


@pytest.mark.parametrize(
    ("runtime", "expected"),
    [
        (None, ["luml.ai::accelerator_cpu:v1"]),
        (
            "12.2",
            [
                "luml.ai::accelerator_cpu:v1",
                "luml.ai::accelerator_cuda12:v1",
                "luml.ai::cuda_runtime_12_2:v1",
            ],
        ),
        (
            "13.2",
            [
                "luml.ai::accelerator_cpu:v1",
                "luml.ai::accelerator_cuda13:v1",
                "luml.ai::cuda_runtime_13_2:v1",
            ],
        ),
    ],
)
def test_accelerator_tags(runtime: str | None, expected: list[str]) -> None:
    assert accelerator_tags(runtime) == expected


@pytest.mark.parametrize(
    ("runtime", "expected"), [("12.2", "cu122"), ("13.2", "cu132")]
)
def test_cuda_build_name(runtime: str, expected: str) -> None:
    assert cuda_build_name(runtime) == expected


@pytest.mark.parametrize("runtime", ["", "13", "13.2.1", "cu132", "13.x", "0.2"])
def test_invalid_cuda_runtime(runtime: str) -> None:
    with pytest.raises(ValueError, match="major.minor"):
        cuda_build_name(runtime)
    with pytest.raises(ValueError, match="major.minor"):
        accelerator_tags(runtime)


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        ("2.15.0+cu132", "2.15.0"),
        ("2.6.0+cu124", "2.6.0"),
        ("2.15.0+cpu", "2.15.0"),
        ("1.0rc1", "1.0rc1"),
    ],
)
def test_strip_local_version(version: str, expected: str) -> None:
    assert strip_local_version(version) == expected


@pytest.mark.parametrize("package", ["", " ", None])
def test_invalid_package(package: str | None) -> None:
    with pytest.raises(ValueError, match="nonempty"):
        Dependency(package)  # ty: ignore[invalid-argument-type]


def test_invalid_pip_arguments() -> None:
    with pytest.raises(TypeError, match="string"):
        Dependency(
            "torch", extra_pip_args=["--no-deps"]
        )  # ty: ignore[invalid-argument-type]


def test_structured_dependency_requires_the_shared_builder() -> None:
    with pytest.raises(TypeError, match="luml.utils.packaging.PyfuncBuilder"):
        add_dependencies(
            FnnxPyfuncBuilder(FunctionFunc), [Dependency("numpy")], None, [], []
        )


def test_builder_rejects_an_invalid_dependency_type() -> None:
    with pytest.raises(TypeError, match="string or Dependency"):
        PyfuncBuilder(FunctionFunc).add_runtime_dependency(
            42
        )  # ty: ignore[invalid-argument-type]
