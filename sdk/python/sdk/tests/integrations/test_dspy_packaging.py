import datetime
import enum
import importlib
import io
import json
import subprocess
import sys
import tarfile
import uuid
from contextlib import nullcontext
from pathlib import Path
from types import ModuleType
from typing import Literal

import pytest

# the framework is an optional dependency of the SDK
pytest.importorskip("dspy")
import dspy  # noqa: E402
from fnnx.runtime import Runtime  # noqa: E402

from luml.experiments.tracker import ExperimentTracker  # noqa: E402
from luml.integrations.dspy import save_dspy  # noqa: E402
from tests.integrations._utils import _bundled, _run  # noqa: E402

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


def _decoded_members(path: str) -> list[str]:
    texts = []
    with tarfile.open(path) as archive:
        for member in archive.getmembers():
            if member.isfile():
                file = archive.extractfile(member)
                assert file is not None
                content = file.read()
                texts.append(content.decode(errors="replace"))
                if member.name.endswith(".json"):
                    texts.append(
                        json.dumps(
                            json.load(io.BytesIO(content)), ensure_ascii=False
                        ).replace('\\"', '"')
                    )
    return texts


def test_provider_auth_fields_and_headers_are_not_packaged(
    dspy_program: ModuleType, tmp_path: Path
) -> None:
    credentials = {
        "azure_ad_token": "azure-ad-token-that-must-not-ship",
        "aws_session_token": "aws-session-token-that-must-not-ship",
    }
    header = "custom-auth-header-that-must-not-ship"
    lm = dspy.LM(
        "openai/example",
        temperature=0.5,
        extra_headers={"X-Auth-Token": header, "X-Trace": "kept"},
        **credentials,
    )
    dspy_program.program.lm = dspy.LM("openai/predictor", **credentials)
    with dspy.context(lm=lm):
        ref = save_dspy("dspy_program::program", path=str(tmp_path / "auth.luml"))
    texts = _decoded_members(ref.path)
    for secret in [*credentials.values(), header]:
        assert not any(secret in text for text in texts)
    settings = _json(ref.path, "variant_config.json")["extra_values"]["lm_state"]
    assert settings["temperature"] == 0.5
    assert settings["extra_headers"] == {"X-Trace": "kept"}


def test_predictor_config_credentials_are_rejected(
    dspy_program: ModuleType, tmp_path: Path
) -> None:
    def factory() -> dspy.Module:
        return dspy.Predict(dspy_program.Answer, api_key="predictor-config-key")

    with pytest.raises(ValueError, match="contains a configured secret"):
        save_dspy(factory, path=str(tmp_path / "unsafe.luml"))
    assert not (tmp_path / "unsafe.luml").exists()


def test_escaped_secret_in_state_is_rejected(
    dspy_program: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = 'escaped"credential\\value'
    monkeypatch.setenv("PROVIDER_API_KEY", key)
    dspy_program.program.demos = [dspy.Example(question=f"use {key}", answer=1)]
    with pytest.raises(ValueError, match="contains a configured secret"):
        save_dspy(
            "dspy_program::program",
            path=str(tmp_path / "unsafe.luml"),
            env_vars=["PROVIDER_API_KEY"],
        )
    assert not (tmp_path / "unsafe.luml").exists()


def test_short_placeholder_does_not_block_export(
    dspy_program: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PROVIDER_API_KEY", "x")
    ref = save_dspy(
        "dspy_program::program",
        path=str(tmp_path / "placeholder.luml"),
        env_vars=["PROVIDER_API_KEY"],
    )
    assert [var["name"] for var in ref.get_manifest()["env_vars"]] == [
        "PROVIDER_API_KEY"
    ]


def test_env_vars_must_be_a_list(dspy_program: ModuleType, tmp_path: Path) -> None:
    with pytest.raises(TypeError, match="list of names"):
        save_dspy(
            "dspy_program::program",
            path=str(tmp_path / "bad.luml"),
            env_vars="PROVIDER_API_KEY",  # ty: ignore[invalid-argument-type]
        )
    assert not (tmp_path / "bad.luml").exists()


@pytest.mark.parametrize(
    ("script", "bundles_script"),
    [
        (
            "import dspy_program\n"
            "from luml.integrations.dspy import save_dspy\n"
            'save_dspy(dspy_program.program, path="out.luml")\n',
            False,
        ),
        (
            "import dspy\n"
            "from dspy_program import Answer\n"
            "from luml.integrations.dspy import save_dspy\n"
            "program = dspy.Predict(Answer)\n"
            'if __name__ == "__main__":\n'
            '    save_dspy(program, path="out.luml")\n',
            True,
        ),
    ],
    ids=["separate-module", "script-program"],
)
def test_calling_script_is_bundled_only_when_it_defines_the_program(
    dspy_program: ModuleType, tmp_path: Path, script: str, bundles_script: bool
) -> None:
    (tmp_path / "train.py").write_text(script)
    subprocess.run([sys.executable, "train.py"], check=True, cwd=tmp_path)
    bundled = _bundled(str(tmp_path / "out.luml"))
    assert "dspy_program.py" in bundled
    assert ("train.py" in bundled) is bundles_script


def test_prediction_contains_only_declared_fields(
    dspy_program: ModuleType, tmp_path: Path
) -> None:
    (tmp_path / "agent.py").write_text(
        "import dspy\n"
        "from dspy_program import Answer\n"
        "class Agent(dspy.Module):\n"
        "    def __init__(self):\n"
        "        super().__init__()\n"
        "        self.signature = Answer\n"
        "        self.predict = dspy.Predict(Answer)\n"
        "    def forward(self, question):\n"
        "        answer = self.predict(question=question).answer\n"
        "        trajectory = {'tool': 'private'}\n"
        "        return dspy.Prediction(answer=answer, trajectory=trajectory)\n"
        "agent = Agent()\n"
    )
    importlib.import_module("agent")
    lm = importlib.import_module("dummy_model").SavedDummyLM()
    try:
        with dspy.context(lm=lm):
            ref = save_dspy("agent::agent", path=str(tmp_path / "agent.luml"))
        result = Runtime(ref.path).compute(
            {"payload": {"question": "question"}}, dynamic_attributes={}
        )
    finally:
        sys.modules.pop("agent", None)
    assert result == {"prediction": {"answer": 4}}


def test_predictions_follow_the_published_schema(
    dspy_program: ModuleType, tmp_path: Path
) -> None:
    (tmp_path / "typed_program.py").write_text(
        "import dspy\n"
        "from pydantic import BaseModel, Field\n"
        "from dspy_program import Answer\n"
        "class Inner(BaseModel):\n"
        "    value: int = Field(alias='Value')\n"
        "class Nested(dspy.Signature):\n"
        "    question: str = dspy.InputField()\n"
        "    answer: Inner = dspy.OutputField()\n"
        "cot = dspy.ChainOfThought(Answer)\n"
        "nested = dspy.Predict(Nested)\n"
    )
    importlib.import_module("typed_program")
    scripted = importlib.import_module("dummy_model").ScriptedLM
    cases = {
        "cot": (
            [{"plan": "think", "answer": "4"}],
            {"reasoning": {"content": "think"}, "answer": 4},
        ),
        "nested": ([{"answer": '{"Value": 3}'}], {"answer": {"value": 3}}),
    }
    try:
        for name, (answers, expected) in cases.items():
            with dspy.context(lm=scripted(answers)):
                ref = save_dspy(
                    f"typed_program::{name}", path=str(tmp_path / f"{name}.luml")
                )
            result = Runtime(ref.path).compute(
                {"payload": {"question": "question"}}, dynamic_attributes={}
            )
            assert result == {"prediction": expected}
            schema = _json(ref.path, "dtypes.json")["ext::output"]
            assert set(schema["properties"]) == set(expected)
            for definition in schema.get("$defs", {}).values():
                if definition["title"] == "Inner":
                    assert set(definition["properties"]) == {"value"}
                if definition["title"] == "Reasoning":
                    assert set(definition["properties"]) == {"content"}
    finally:
        sys.modules.pop("typed_program", None)


def test_tracker_sample_inputs_do_not_overwrite_files(
    dspy_program: ModuleType, tmp_path: Path
) -> None:
    existing = tmp_path / "notes.txt"
    existing.write_text("keep me")
    tracker = ExperimentTracker(f"sqlite://{tmp_path / 'store'}")
    with tracker:
        tracker.start_experiment()
        reference = tracker.log_model(
            dspy_program.program, inputs=str(existing), flavor="dspy"
        )
    assert existing.read_text() == "keep me"
    assert Path(reference.path).exists()
    assert Path(reference.path) != existing


def test_typed_demos_are_exported(dspy_program: ModuleType, tmp_path: Path) -> None:
    class Color(enum.Enum):
        RED = "red"

    dspy_program.program.demos = [
        dspy.Example(
            question="question",
            answer=1,
            color=Color.RED,
            day=datetime.date(2026, 1, 2),
            id=uuid.UUID(int=1),
        )
    ]
    ref = save_dspy("dspy_program::program", path=str(tmp_path / "typed.luml"))
    demo = _json(ref.path, "variant_artifacts/extra_files/program.json")["demos"][0]
    assert demo["color"] == "red"
    assert demo["day"] == "2026-01-02"
    assert demo["id"] == str(uuid.UUID(int=1))
