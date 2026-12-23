"""Keep the luml-sdk skill true to the installed SDK.

Every name the skill's code blocks import or call on a tracker, model, dataset or
builder must exist, keyword arguments must be accepted, and the main examples
must run on small data.
"""

import ast
import importlib
import importlib.util
import inspect
import json
import os
import re
import shutil
import sys
import tarfile
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pytest
from fnnx.extras.builder import PyfuncBuilder

from luml.artifacts.dataset import DatasetReference, MaterializedDataset
from luml.artifacts.model import ModelReference
from luml.experiments.tracker import ExperimentTracker
from luml.flow import RelayedFlow

SKILL_DIR = Path(__file__).resolve().parents[1] / "luml/skills/luml-sdk"
PYTHON_BLOCK = re.compile(r"```python\n(.*?)```", re.DOTALL)
# The Express suite runs its examples with the separate training extras.
SDK_PACKAGES = {"luml", "luml_api"}
OBJECT_TYPES: dict[str, type] = {
    "tracker": ExperimentTracker,
    "model_ref": ModelReference,
    "dataset_ref": DatasetReference,
    "dataset": MaterializedDataset,
    "builder": PyfuncBuilder,
    "flow": RelayedFlow,
}


def _markdown_files() -> list[Path]:
    return sorted(SKILL_DIR.rglob("*.md"))


def _blocks(path: Path) -> list[str]:
    return PYTHON_BLOCK.findall(path.read_text())


def _all_blocks() -> Iterator[tuple[str, str]]:
    for path in _markdown_files():
        for index, block in enumerate(_blocks(path)):
            yield f"{path.relative_to(SKILL_DIR)}#{index}", block


def _block(path: str, marker: str) -> str:
    (block,) = [b for b in _blocks(SKILL_DIR / path) if marker in b]
    return block


BLOCKS = list(_all_blocks())


@pytest.mark.parametrize(("where", "block"), BLOCKS, ids=[b[0] for b in BLOCKS])
def test_block_parses(where: str, block: str) -> None:
    ast.parse(block)


@pytest.mark.parametrize(("where", "block"), BLOCKS, ids=[b[0] for b in BLOCKS])
def test_luml_imports_exist(where: str, block: str) -> None:
    for node in ast.walk(ast.parse(block)):
        if (
            isinstance(node, ast.ImportFrom)
            and node.module
            and node.module.partition(".")[0] in SDK_PACKAGES | {"fnnx"}
        ):
            module = importlib.import_module(node.module)
            for alias in node.names:
                assert hasattr(module, alias.name), f"{node.module}.{alias.name}"


def _calls_on_known_objects(block: str) -> Iterator[tuple[type, str, ast.Call]]:
    for node in ast.walk(ast.parse(block)):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id in OBJECT_TYPES
        ):
            continue
        yield OBJECT_TYPES[node.func.value.id], node.func.attr, node


@pytest.mark.parametrize(("where", "block"), BLOCKS, ids=[b[0] for b in BLOCKS])
def test_methods_and_keywords_exist(where: str, block: str) -> None:
    for owner, method_name, call in _calls_on_known_objects(block):
        method = getattr(owner, method_name, None)
        assert method is not None, f"{owner.__name__}.{method_name}"
        _assert_keywords_accepted(method, call, f"{owner.__name__}.{method_name}")


def _assert_keywords_accepted(method: Callable, call: ast.Call, name: str) -> None:
    parameters = inspect.signature(method).parameters
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters.values()):
        return
    for keyword in call.keywords:
        if keyword.arg is not None:
            assert keyword.arg in parameters, f"{name}(... {keyword.arg}=)"


def test_imported_functions_accept_keywords() -> None:
    for where, block in BLOCKS:
        tree = ast.parse(block)
        imported: dict[str, Any] = {}
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module
                and node.module.partition(".")[0] in SDK_PACKAGES
            ):
                module = importlib.import_module(node.module)
                for alias in node.names:
                    imported[alias.asname or alias.name] = getattr(module, alias.name)
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and callable(imported.get(node.func.id))
            ):
                _assert_keywords_accepted(
                    imported[node.func.id], node, f"{where}: {node.func.id}"
                )


@pytest.fixture
def iris_frame() -> tuple[pd.DataFrame, pd.Series]:
    from sklearn.datasets import load_iris

    features, target = load_iris(return_X_y=True, as_frame=True)
    return features, target


def _manifest(path: str) -> dict[str, Any]:
    with tarfile.open(path) as archive:
        member = archive.extractfile("manifest.json")
        assert member is not None
        return json.load(member)


def test_minimal_example_logs_a_monitored_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    block = _block("SKILL.md", "ExperimentTracker(")

    exec(compile(block, "SKILL.md", "exec"), {})  # noqa: S102

    tracker = ExperimentTracker("sqlite://./experiments")
    (experiment,) = tracker.list_experiments()
    (model,) = tracker.get_models(experiment.id)
    assert model.path is not None
    tags = _manifest(str(Path("experiments") / model.path))["producer_tags"]
    assert "luml.ai::tabular_monitoring:v1" in tags


def _load_module(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_custom_tabular_pyfunc_runs_and_takes_a_profile(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    iris_frame: tuple[pd.DataFrame, pd.Series],
) -> None:
    from fnnx.runtime import Runtime
    from sklearn.linear_model import LogisticRegression

    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    features, target = iris_frame
    training_features = features.rename(
        columns=lambda c: c.replace(" (cm)", "").replace(" ", "_")
    )
    model = LogisticRegression(max_iter=500).fit(
        training_features.to_numpy(), target == 0
    )
    pyfunc_file = tmp_path / "tabular_pyfunc.py"
    pyfunc_file.write_text(_block("references/packaging.md", "TabularModel(PyFunc)"))
    _load_module("tabular_pyfunc", pyfunc_file)
    namespace: dict[str, Any] = {"X_train": training_features, "model": model}

    build = _block("references/packaging.md", 'builder.save("churn-ranker.luml")')
    exec(compile(build, "packaging.md", "exec"), namespace)  # noqa: S102
    model_ref: ModelReference = namespace["model_ref"]

    rows = training_features.head(3)
    outputs = Runtime(model_ref.path).compute(
        {name: rows[name].to_numpy() for name in rows.columns}, dynamic_attributes={}
    )
    np.testing.assert_allclose(outputs["y"], model.predict(rows.to_numpy()), rtol=1e-5)

    profile_call = _block("references/monitoring.md", "add_reference_profile(\n")
    exec(  # noqa: S102
        compile(profile_call, "monitoring.md", "exec"),
        {
            "model_ref": model_ref,
            "X_train": training_features,
            "predict": lambda frame: model.predict(np.asarray(frame)).astype(float),
            "predict_proba": lambda frame: model.predict_proba(np.asarray(frame)),
        },
    )
    check = _block("references/monitoring.md", "profile_status")
    exec(compile(check, "monitoring.md", "exec"), {"model_ref": model_ref})  # noqa: S102


def _snapshot_members(path: str | Path) -> list[str]:
    with tarfile.open(path) as archive:
        return [name for name in archive.getnames() if "experiment_snapshot" in name]


def test_upload_example_embeds_the_experiment_into_a_copy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    iris_frame: tuple[pd.DataFrame, pd.Series],
) -> None:
    from sklearn.linear_model import LogisticRegression

    monkeypatch.chdir(tmp_path)
    features, target = iris_frame
    tracker = ExperimentTracker("sqlite://./experiments")
    experiment_id = tracker.start_experiment(name="upload")
    tracker.log_model(
        LogisticRegression(max_iter=500).fit(features, target),
        name="iris",
        inputs=features,
    )
    tracker.end_experiment()
    (model,) = tracker.get_models(experiment_id)
    assert model.path is not None
    uploads: list[dict[str, Any]] = []

    def upload(file_path: str, name: str, lineage_inputs: list[str] | None) -> None:
        uploads.append({"name": name, "snapshot": _snapshot_members(file_path)})

    client = SimpleNamespace(artifacts=SimpleNamespace(upload=upload))
    namespace: dict[str, Any] = {}
    example = _block("references/upload.md", "def upload_logged_model")
    exec(compile(example, "upload.md", "exec"), namespace)  # noqa: S102

    namespace["upload_logged_model"](tracker, client, model.id, experiment_id)

    (uploaded,) = uploads
    assert uploaded["name"] == "iris"
    assert uploaded["snapshot"]
    assert not _snapshot_members(Path("experiments") / model.path)


LOCAL_TRANSFORMER = """\
from sklearn.base import BaseEstimator, TransformerMixin


class Doubler(BaseEstimator, TransformerMixin):
    def fit(self, X, y=None):
        return self

    def transform(self, X):
        return X * 2
"""


def test_local_module_example_bundles_a_module_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    iris_frame: tuple[pd.DataFrame, pd.Series],
) -> None:
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline

    from luml.integrations.sklearn import save_sklearn

    packaging = (SKILL_DIR / "references/packaging.md").read_text()
    (example,) = re.findall(r"`extra_code_modules=(\[[^\]]+\])`", packaging)
    (module_file,) = ast.literal_eval(example)
    monkeypatch.chdir(tmp_path)
    Path(module_file).write_text(LOCAL_TRANSFORMER)
    module_name = Path(module_file).stem
    features, target = iris_frame
    try:
        module = _load_module(module_name, tmp_path / module_file)
        model = make_pipeline(module.Doubler(), LogisticRegression(max_iter=500))
        ref = save_sklearn(
            model.fit(features, target),
            inputs=features,
            path="pipeline.luml",
            extra_code_modules=[module_file],
        )
    finally:
        sys.modules.pop(module_name, None)

    with tarfile.open(ref.path) as archive:
        assert any(name.endswith(f"/{module_file}") for name in archive.getnames())


def _verify_script() -> ModuleType:
    return _load_module("verify_artifact", SKILL_DIR / "scripts/verify_artifact.py")


def test_verify_script_builds_an_isolated_environment() -> None:
    script = _verify_script()
    spec = {"python_version": "3.12.4"}
    venv = Path("fresh-env")
    assert script.venv_command(spec, venv) == [
        "uv",
        "venv",
        "--python",
        "3.12",
        str(venv),
    ]


def test_verify_script_keeps_hashes_on_their_requirement() -> None:
    script = _verify_script()
    assert script.split_pip_arguments(
        "--extra-index-url https://a.example --hash=sha256:aa --hash sha256:bb"
        " --extra-index-url 'https://b.example'"
    ) == (
        [
            "--extra-index-url",
            "https://a.example",
            "--extra-index-url",
            "https://b.example",
        ],
        ["--hash=sha256:aa", "--hash=sha256:bb"],
    )


def test_verify_script_reads_the_artifact_environment(
    tmp_path: Path, iris_frame: tuple[pd.DataFrame, pd.Series]
) -> None:
    from sklearn.linear_model import LogisticRegression

    from luml.integrations.sklearn import save_sklearn

    features, target = iris_frame
    model = LogisticRegression(max_iter=500).fit(features, target)
    ref = save_sklearn(model, inputs=features, path=str(tmp_path / "m.luml"))

    spec = _verify_script().environment_spec(Path(ref.path))

    packages = [dependency["package"] for dependency in spec["dependencies"]]
    assert any(package.startswith("scikit-learn==") for package in packages)


def test_verify_script_usage_without_arguments(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert _verify_script().main([]) == 2
    assert "verify_artifact.py model.luml inputs.json" in capsys.readouterr().out


@pytest.mark.parametrize("accelerator", ["cpu", "cuda"])
def test_verify_script_selects_conditions_and_groups_pip_arguments(
    accelerator: str,
) -> None:
    import platform

    script = _verify_script()
    spec = {
        "dependencies": [
            {"package": "fnnx"},
            {
                "package": "torch==1",
                "condition": {"accelerator": ["cpu"]},
                "extra_pip_args": "--index-url https://example.org/cpu",
            },
            {
                "package": "torch==2",
                "condition": {"accelerator": ["cuda"]},
                "extra_pip_args": "--index-url https://example.org/cuda",
            },
            {"package": "wrong-os", "condition": {"os": ["other"]}},
            {"package": "wrong-platform", "condition": {"platform": ["other"]}},
            {
                "package": "host",
                "condition": {
                    "os": [platform.system().upper()],
                    "platform": [platform.machine().upper()],
                },
            },
        ]
    }
    version = "1" if accelerator == "cpu" else "2"
    assert script.requirement_groups(spec, accelerator) == [
        ("", ["fnnx", "host"]),
        (f"--index-url https://example.org/{accelerator}", [f"torch=={version}"]),
    ]
    if accelerator == "cpu":
        assert script.requirement_groups(spec) == script.requirement_groups(spec, "cpu")


def test_verify_script_uses_selected_requirements_and_runtime_device(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    script = _verify_script()
    artifact = tmp_path / "model.luml"
    inputs = tmp_path / "inputs.json"
    inputs.write_text('{"x": [1]}')
    spec = {
        "dependencies": [
            {"package": "cpu-only", "condition": {"accelerator": ["cpu"]}},
            {
                "package": "cuda-only",
                "condition": {"accelerator": ["cuda"]},
                "extra_pip_args": "--extra-index-url https://example.org/wheels",
            },
        ]
    }
    monkeypatch.setattr(script, "environment_spec", lambda path: spec)
    monkeypatch.setattr(script.shutil, "which", lambda command: "/bin/uv")

    commands = []

    def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        if command[:3] == ["uv", "pip", "install"]:
            requirements = Path(command[command.index("-r") + 1])
            assert requirements.read_text().splitlines() == ["cuda-only"]
            assert command[-2:] == ["--extra-index-url", "https://example.org/wheels"]
        return subprocess.CompletedProcess(command, 0, stdout="{}", stderr="")

    monkeypatch.setattr(script.subprocess, "run", run)
    assert script.main([str(artifact), str(inputs), "--accelerator", "cuda"]) == 0
    assert [command[:3] for command in commands[:3]] == [
        ["uv", "venv", "--python"],
        ["uv", "pip", "install"],
        ["uv", "pip", "freeze"],
    ]
    assert len(commands) == 4
    assert commands[-1][-3:] == [str(artifact), str(inputs), "cuda"]
    assert "device_map=sys.argv[3]" in script.RUNNER


def _local_wheel(
    index: Path, package: str, version: str, requires: tuple[str, ...] = ()
) -> Path:
    """Write a pure wheel exposing VERSION into a flat local index, return it."""
    import zipfile

    package_index = index / package.replace("_", "-")
    package_index.mkdir(parents=True, exist_ok=True)
    filename = f"{package}-{version}-py3-none-any.whl"
    with zipfile.ZipFile(package_index / filename, "w") as wheel:
        metadata = f"{package}-{version}.dist-info"
        wheel.writestr(f"{package}.py", f"VERSION = '{version}'\n")
        wheel.writestr(
            f"{metadata}/METADATA",
            f"Metadata-Version: 2.1\nName: {package}\nVersion: {version}\n"
            + "".join(f"Requires-Dist: {requirement}\n" for requirement in requires),
        )
        wheel.writestr(
            f"{metadata}/WHEEL",
            "Wheel-Version: 1.0\nGenerator: test\n"
            "Root-Is-Purelib: true\nTag: py3-none-any\n",
        )
        wheel.writestr(f"{metadata}/RECORD", "")
    (package_index / "index.html").write_text(
        "".join(
            f'<a href="{wheel.name}">{wheel.name}</a>\n'
            for wheel in sorted(package_index.glob("*.whl"))
        )
    )
    return package_index / filename


def _fresh_python(script: ModuleType, tmp_path: Path) -> Path:
    import subprocess

    venv = tmp_path / "venv"
    result = subprocess.run(
        script.venv_command({}, venv), capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    return venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _installed(python: Path, *modules: str) -> str:
    import subprocess

    code = "; ".join(f"import {module}" for module in modules)
    versions = ", ".join(f"{module}.VERSION" for module in modules)
    result = subprocess.run(
        [str(python), "-I", "-c", f"{code}; print({versions})"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


needs_uv = pytest.mark.skipif(shutil.which("uv") is None, reason="needs uv on PATH")


@needs_uv
@pytest.mark.parametrize(("accelerator", "version"), [("cpu", "1"), ("cuda", "2")])
def test_verify_script_installs_from_the_selected_local_index(
    accelerator: str, version: str, tmp_path: Path
) -> None:
    script = _verify_script()
    dependencies = []
    for device, wheel_version in [("cpu", "1"), ("cuda", "2")]:
        index = tmp_path / device
        for package in ("accelerator_check", "accelerator_companion"):
            _local_wheel(index, package, wheel_version)
            dependencies.append(
                {
                    "package": f"{package}=={wheel_version}",
                    "condition": {"accelerator": [device]},
                    "extra_pip_args": f"--index-url {index.as_uri()}",
                }
            )
    spec = {"dependencies": dependencies}
    python = _fresh_python(script, tmp_path)
    groups = script.requirement_groups(spec, accelerator)
    result = script.install_requirements(python, groups, tmp_path)
    assert result.returncode == 0, result.stderr
    assert _installed(python, "accelerator_check", "accelerator_companion") == (
        f"{version} {version}"
    )


@needs_uv
def test_verify_script_applies_an_index_only_to_its_dependency(
    tmp_path: Path,
) -> None:
    # The special index lacks the default dependency and the default index lacks
    # the special one, so either index applied to the whole install fails.
    script = _verify_script()
    default_index, special_index = tmp_path / "default", tmp_path / "special"
    _local_wheel(default_index, "plain_dependency", "1")
    _local_wheel(special_index, "indexed_dependency", "1")
    spec = {
        "dependencies": [
            {"package": "plain_dependency==1"},
            {
                "package": "indexed_dependency==1",
                "extra_pip_args": f"--index-url {special_index.as_uri()}",
            },
        ]
    }
    environment = {**os.environ, "UV_INDEX_URL": default_index.as_uri()}
    environment.pop("UV_DEFAULT_INDEX", None)
    python = _fresh_python(script, tmp_path)
    result = script.install_requirements(
        python, script.requirement_groups(spec), tmp_path, environment
    )
    assert result.returncode == 0, result.stderr
    assert _installed(python, "plain_dependency", "indexed_dependency") == "1 1"


@needs_uv
def test_verify_script_never_replaces_a_package_from_its_own_index(
    tmp_path: Path,
) -> None:
    script = _verify_script()
    default_index, special_index = tmp_path / "default", tmp_path / "special"
    _local_wheel(special_index, "shared_build", "1")
    _local_wheel(default_index, "shared_build", "2")
    _local_wheel(default_index, "needs_newer", "1", requires=("shared_build>=2",))
    spec = {
        "dependencies": [
            {"package": "needs_newer==1"},
            {
                "package": "shared_build",
                "extra_pip_args": f"--index-url {special_index.as_uri()}",
            },
        ]
    }
    environment = {**os.environ, "UV_INDEX_URL": default_index.as_uri()}
    environment.pop("UV_DEFAULT_INDEX", None)
    python = _fresh_python(script, tmp_path)
    result = script.install_requirements(
        python, script.requirement_groups(spec), tmp_path, environment
    )
    assert result.returncode != 0
    assert _installed(python, "shared_build") == "1"


@needs_uv
def test_verify_script_accepts_several_index_options_and_hashes(
    tmp_path: Path,
) -> None:
    import hashlib

    script = _verify_script()
    first, second = tmp_path / "first", tmp_path / "second"
    _local_wheel(first, "first_dependency", "1")
    wheel = _local_wheel(second, "second_dependency", "1")
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    indexes = f"--index-url {first.as_uri()} --extra-index-url {second.as_uri()}"
    spec = {
        "dependencies": [
            {"package": "first_dependency==1", "extra_pip_args": indexes},
            {
                "package": "second_dependency==1",
                "extra_pip_args": f"{indexes} --hash=sha256:{digest}",
            },
        ]
    }
    python = _fresh_python(script, tmp_path)
    result = script.install_requirements(
        python, script.requirement_groups(spec), tmp_path
    )
    assert result.returncode == 0, result.stderr
    assert _installed(python, "first_dependency", "second_dependency") == "1 1"

    spec["dependencies"][1]["extra_pip_args"] = f"{indexes} --hash=sha256:{'0' * 64}"
    python = _fresh_python(script, tmp_path / "wrong-hash")
    result = script.install_requirements(
        python, script.requirement_groups(spec), tmp_path
    )
    assert result.returncode != 0


def _load_device(context: Any) -> float:  # noqa: ANN401
    accelerator = context.accelerator
    device = str(getattr(accelerator, "accelerator", accelerator))
    return 100.0 if device == "cuda" else 0.0


def _predict_with_selected_wheel(
    inputs: dict[str, Any], state: float
) -> dict[str, Any]:
    import accelerator_check  # installed only by the verifier

    x = np.asarray(inputs["x"], dtype=float)
    return {"y": x + float(accelerator_check.VERSION) + state}


@needs_uv
@pytest.mark.parametrize(("accelerator", "expected"), [("cpu", 1.0), ("cuda", 102.0)])
def test_verify_script_runs_a_saved_function_with_conditional_dependencies(
    accelerator: str,
    expected: float,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Default dependencies come from the default index; each accelerator's wheel
    # comes from its own index, which lacks them. The prediction depends on both
    # the installed wheel and the device the runtime passes to the function.
    from luml.integrations.function import save_function
    from luml.utils.packaging import Dependency

    for device, version in [("cpu", "1"), ("cuda", "2")]:
        _local_wheel(tmp_path / device, "accelerator_check", version)
    artifact = tmp_path / "model.luml"
    save_function(
        _predict_with_selected_wheel,
        {"x": np.array([0.0, 1.0])},
        str(artifact),
        load=_load_device,
        outputs={"y": np.array([0.0, 1.0])},
        extra_dependencies=[
            Dependency(
                f"accelerator-check=={version}",
                accelerators=[device],
                extra_pip_args=f"--index-url {(tmp_path / device).as_uri()}",
            )
            for device, version in [("cpu", "1"), ("cuda", "2")]
        ],
        extra_code_modules=None,
    )
    inputs = tmp_path / "inputs.json"
    inputs.write_text('{"x": [0.0, 1.0]}')

    code = _verify_script().main(
        [str(artifact), str(inputs), "--accelerator", accelerator]
    )

    output = capsys.readouterr().out
    assert code == 0, output
    assert json.loads(output.splitlines()[0]) == {"y": [expected, expected + 1]}


def test_verify_script_rejects_device_indices(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as error:
        _verify_script().main(["model.luml", "inputs.json", "--accelerator", "cuda:0"])
    assert error.value.code == 2


def test_verify_script_reports_environment_installation_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import subprocess

    script = _verify_script()
    monkeypatch.setattr(script, "environment_spec", lambda path: {"dependencies": []})
    monkeypatch.setattr(script.shutil, "which", lambda command: "/bin/uv")
    commands = []

    def run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        failed = "install" in command
        return subprocess.CompletedProcess(
            command,
            int(failed),
            stdout="",
            stderr="package unavailable" if failed else "",
        )

    monkeypatch.setattr(script.subprocess, "run", run)
    assert script.main(["model.luml", "inputs.json"]) == 1
    assert len(commands) == 2
    assert "package unavailable" in capsys.readouterr().out


@pytest.mark.parametrize("wrapped", [False, True])
@pytest.mark.parametrize("device", ["cpu", "CPU", "cuda", "CUDA"])
def test_documented_device_snippet_accepts_both_context_shapes(
    wrapped: bool, device: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(
        sys.modules,
        "torch",
        SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: True)),
    )
    namespace = {}
    exec(_block("references/packaging.md", "def resolve_device"), namespace)
    context = SimpleNamespace(
        accelerator=SimpleNamespace(accelerator=device) if wrapped else device
    )
    assert namespace["resolve_device"](context) == device.lower()


@pytest.mark.parametrize("device", ["cuda", "gpu", "auto", "mps", "cuda:0", None])
def test_documented_device_snippet_refuses_unavailable_or_invalid_accelerators(
    device: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setitem(
        sys.modules,
        "torch",
        SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: False)),
    )
    namespace = {}
    exec(_block("references/packaging.md", "def resolve_device"), namespace)
    expected = RuntimeError if device == "cuda" else ValueError
    with pytest.raises(
        expected, match="environment" if device == "cuda" else "cpu or cuda"
    ):
        namespace["resolve_device"](SimpleNamespace(accelerator=device))
