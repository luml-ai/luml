import importlib
import json
import sys
import tarfile
from contextlib import nullcontext
from pathlib import Path
from types import ModuleType
from typing import Literal

import pytest

# the framework is optional outside its dedicated CI job
pytest.importorskip("dspy")
import dspy  # noqa: E402
from fnnx.runtime import Runtime  # noqa: E402

from luml.experiments.tracker import ExperimentTracker  # noqa: E402
from luml.integrations.dspy import save_dspy  # noqa: E402
from tests.integrations._utils import _run  # noqa: E402

pytest_plugins = ["tests.integrations._dspy_fixtures"]


def _json(path: str, member: str) -> dict:
    with tarfile.open(path) as archive:
        file = archive.extractfile(member)
        assert file is not None
        return json.load(file)


@pytest.mark.parametrize("mode", ["import", "factory", "closure"])
def test_typed_program_runs_in_fresh_environment(
    dspy_program: ModuleType, tmp_path: Path, mode: str
) -> None:
    lm = importlib.import_module("dummy_model").SavedDummyLM()
    with dspy.context(lm=lm):
        expected = dspy_program.program(question="question").toDict()
        program = {
            "import": "dspy_program::program",
            "factory": dspy_program.factory,
            "closure": lambda: dspy.Predict(dspy_program.Answer),
        }[mode]
        ref = save_dspy(
            program,
            path=str(tmp_path / "fresh.luml"),
            extra_code_modules=["dspy_program.py", "dummy_model.py"],
        )
    (tmp_path / "dspy_program.py").unlink()
    (tmp_path / "dummy_model.py").unlink()
    sys.modules.pop("dspy_program", None)
    sys.modules.pop("dummy_model", None)
    assert _run(ref.path, {"payload": {"question": "question"}}) == {
        "prediction": expected
    }
    manifest = ref.get_manifest()
    assert len(manifest["inputs"]) == len(manifest["outputs"]) == 1
    assert manifest["inputs"][0]["content_type"] == "JSON"
    assert manifest["outputs"][0]["content_type"] == "JSON"
    assert (
        _json(ref.path, "dtypes.json")["ext::output"]["properties"]["answer"]["type"]
        == "integer"
    )


def test_optimized_state_is_preserved(dspy_program: ModuleType, tmp_path: Path) -> None:
    lm = importlib.import_module("dummy_model").SavedDummyLM()
    dspy_program.program.demos = [dspy.Example(question="question", answer=17)]
    dspy_program.program.signature = dspy_program.program.signature.with_instructions(
        "Use the demonstration."
    )
    with dspy.context(lm=lm):
        expected = dspy_program.program(question="question").toDict()
        ref = save_dspy("dspy_program::program", path=str(tmp_path / "demo.luml"))
    assert expected == {"answer": 17}
    assert _run(ref.path, {"payload": {"question": "question"}}) == {
        "prediction": expected
    }
    assert dspy_program.program.demos[0].answer == 17


def test_lm_settings_secrets_and_metadata(
    dspy_program: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = "test-credential-that-must-not-be-packaged"
    monkeypatch.setenv("PROVIDER_API_KEY", key)
    lm = dspy.LM(
        "openai/example",
        api_key=key,
        temperature=0.25,
        max_tokens=123,
        extra_headers={"Authorization": key},
    )
    dspy_program.program.lm = lm
    with dspy.context(lm=lm):
        ref = save_dspy(
            "dspy_program::program",
            path=str(tmp_path / "settings.luml"),
            env_vars=["PROVIDER_API_KEY"],
            manifest_model_name="example",
            manifest_model_version="2",
            manifest_model_description="description",
            manifest_extra_producer_tags=["extra"],
        )
    with tarfile.open(ref.path) as archive:
        for member in archive.getmembers():
            if member.isfile():
                file = archive.extractfile(member)
                assert file is not None
                assert key.encode() not in file.read()
    manifest = ref.get_manifest()
    assert manifest["producer_tags"] == [
        "luml.ai::dspy:v1",
        "luml.ai::kind_llm:v1",
        "extra",
    ]
    assert manifest["name"] == "example"
    assert manifest["version"] == "2"
    assert manifest["description"] == "description"
    assert manifest["env_vars"] == [
        {
            "name": "PROVIDER_API_KEY",
            "description": "",
            "tags": ["dataforce.studio::runtime_secret:v1"],
        }
    ]
    settings = _json(ref.path, "variant_config.json")["extra_values"]["lm_state"]
    assert settings["model"] == "openai/example"
    assert settings["temperature"] == 0.25
    assert settings["max_tokens"] == 123
    assert lm.kwargs["api_key"] == key
    runtime = Runtime(ref.path)
    assert runtime.handler.vrt.pyfunc.lm.model == "openai/example"
    assert runtime.handler.vrt.pyfunc.lm.kwargs["temperature"] == 0.25
    assert "api_key" not in runtime.handler.vrt.pyfunc.program.lm.kwargs


def test_factory_cannot_capture_lm(dspy_program: ModuleType, tmp_path: Path) -> None:
    lm = dspy.LM("openai/example", api_key="test-key")

    def factory() -> dspy.Module:
        program = dspy_program.factory()
        program.lm = lm
        return program

    with (
        dspy.context(lm=lm),
        pytest.raises(ValueError, match="capture language models"),
    ):
        save_dspy(factory, path=str(tmp_path / "unsafe.luml"))
    assert not (tmp_path / "unsafe.luml").exists()


def test_invalid_input_is_rejected(dspy_program: ModuleType, tmp_path: Path) -> None:
    lm = importlib.import_module("dummy_model").SavedDummyLM()
    with dspy.context(lm=lm):
        ref = save_dspy("dspy_program::program", path=str(tmp_path / "typed.luml"))
    with pytest.raises(ValueError, match="string"):
        Runtime(ref.path).compute({"payload": {"question": 2}}, dynamic_attributes={})


def test_tracker_flavor(dspy_program: ModuleType, tmp_path: Path) -> None:
    tracker = ExperimentTracker(f"sqlite://{tmp_path / 'store'}")
    lm = importlib.import_module("dummy_model").SavedDummyLM()
    with dspy.context(lm=lm), tracker:
        tracker.start_experiment()
        ref = tracker.log_model("dspy_program::program", flavor="dspy")
    assert "luml.ai::dspy:v1" in ref.get_manifest()["producer_tags"]


@pytest.mark.parametrize("program", [1, lambda: 1])
def test_invalid_program(program: object, tmp_path: Path) -> None:
    with pytest.raises(TypeError, match="DSPy Module"):
        save_dspy(program, path=str(tmp_path / "bad.luml"))
    assert not (tmp_path / "bad.luml").exists()


def test_factory_secret_capture_preserves_existing_output(
    dspy_program: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = "test-secret-captured-in-factory"
    monkeypatch.setenv("PROVIDER_API_KEY", key)

    def factory() -> dspy.Module:
        program = dspy_program.factory()
        program.private_value = key
        return program

    output = tmp_path / "existing.luml"
    output.write_bytes(b"existing artifact")
    with pytest.raises(ValueError, match="contains a configured secret"):
        save_dspy(factory, path=str(output), env_vars=["PROVIDER_API_KEY"])
    assert output.read_bytes() == b"existing artifact"


def test_bundled_code_secret_is_rejected(
    dspy_program: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = "test-secret-in-bundled-source"
    monkeypatch.setenv("PROVIDER_API_KEY", key)
    source = tmp_path / "dspy_program.py"
    source.write_text(source.read_text() + f'\ncredential = "{key}"\n')
    with pytest.raises(ValueError, match="contains a configured secret"):
        save_dspy(
            "dspy_program::program",
            path=str(tmp_path / "unsafe.luml"),
            env_vars=["PROVIDER_API_KEY"],
        )
    assert not (tmp_path / "unsafe.luml").exists()


def test_default_dependencies_and_explicit_extras(
    dspy_program: ModuleType, tmp_path: Path
) -> None:
    ref = save_dspy(
        "dspy_program::program",
        path=str(tmp_path / "deps.luml"),
        extra_dependencies=["example-package==1.0"],
    )
    deps = _json(ref.path, "env.json")["python3::conda_pip"]["dependencies"]
    packages = [item["package"] for item in deps]
    for name in ("dspy", "cloudpickle", "pydantic", "fnnx"):
        assert any(package.startswith(name + "==") for package in packages)
    assert "example-package==1.0" in packages
    assert not any(package.startswith("luml") for package in packages)


@pytest.mark.parametrize("dependencies", [["fnnx==0.0.13"], "all"])
def test_dependency_strategies(
    dspy_program: ModuleType, tmp_path: Path, dependencies: list[str] | Literal["all"]
) -> None:
    with pytest.warns(UserWarning) if isinstance(dependencies, list) else nullcontext():
        ref = save_dspy(
            "dspy_program::program",
            path=str(tmp_path / "custom.luml"),
            dependencies=dependencies,
        )
    deps = _json(ref.path, "env.json")["python3::conda_pip"]["dependencies"]
    assert any(item["package"].startswith("fnnx==") for item in deps)


def test_notebook_factory_does_not_need_source_module(tmp_path: Path) -> None:
    def factory() -> dspy.Module:
        class Signature(dspy.Signature):
            question: str = dspy.InputField()
            answer: int = dspy.OutputField()

        return dspy.Predict(Signature)

    ref = save_dspy(
        factory, path=str(tmp_path / "notebook.luml"), extra_code_modules=[]
    )
    assert (
        Runtime(ref.path)
        .handler.vrt.pyfunc.program.signature.input_fields["question"]
        .annotation
        is str
    )


def test_module_without_signature_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(TypeError, match="typed signature"):
        save_dspy(lambda: dspy.Module(), path=str(tmp_path / "bad.luml"))
    assert not (tmp_path / "bad.luml").exists()
