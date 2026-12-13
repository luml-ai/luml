import asyncio
import json
import subprocess
import sys
import tarfile
import textwrap
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import Any

import cloudpickle
import pytest
from fnnx.variants.pyfunc import Context

pytest.importorskip("pydantic_ai")

from pydantic_ai import Agent, RunContext  # noqa: E402
from pydantic_ai.models.test import TestModel  # noqa: E402

from luml.experiments.tracker import ExperimentTracker  # noqa: E402
from luml.integrations.pydantic_ai import save_pydantic_ai  # noqa: E402
from luml.integrations.pydantic_ai.packaging._templates.pyfunc import (  # noqa: E402
    PydanticAIFunc,
)
from tests.integrations._utils import _bundled, _run  # noqa: E402

pytest_plugins = ["tests.integrations._pydantic_ai_fixtures"]


@pytest.fixture(autouse=True)
def _work_outside_the_sdk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)


def _archive_json(path: str, member: str) -> dict:
    with tarfile.open(path) as archive:
        file = archive.extractfile(member)
        assert file is not None
        return json.load(file)


@pytest.mark.parametrize(
    "mode", ["path", "instance", "factory", "factory_path", "partial_factory"]
)
def test_agent_with_tool_and_local_output_runs_in_fresh_environment(
    pydantic_ai_script: ModuleType, tmp_path: Path, mode: str
) -> None:
    source = {
        "path": "agent_script::agent",
        "instance": pydantic_ai_script.agent,
        "factory": pydantic_ai_script.make_agent,
        "factory_path": "agent_script::make_agent",
        "partial_factory": partial(pydantic_ai_script.make_agent),
    }[mode]
    expected = pydantic_ai_script.agent.run_sync("first")
    assert any(
        part.part_kind == "tool-return" and part.tool_name == "double"
        for message in expected.all_messages()
        for part in message.parts
    )
    ref = save_pydantic_ai(source, path=str(tmp_path / "agent.luml"))
    with tarfile.open(ref.path) as archive:
        if "factory" in mode:
            assert "agent_script.py" not in _bundled(ref.path)
        else:
            assert "agent_script.py" in _bundled(ref.path)
        assert "agent_types.py" in _bundled(ref.path)
        assert not any(name.endswith("agent.pkl") for name in archive.getnames())
    Path("agent_script.py").unlink()
    Path("agent_types.py").unlink()
    sys.modules.pop("agent_script", None)
    sys.modules.pop("agent_types", None)
    actual = _run(ref.path, {"payload": {"user_prompt": "first"}})
    assert actual["result"] == expected.output.model_dump(mode="json")
    assert any(
        part["part_kind"] == "tool-return" and part["tool_name"] == "double"
        for message in actual["message_history"]
        for part in message["parts"]
    )
    continued = _run(
        ref.path,
        {
            "payload": {
                "user_prompt": "second",
                "message_history": actual["message_history"],
            }
        },
    )
    assert continued["result"] == actual["result"]
    assert (
        continued["message_history"][: len(actual["message_history"])]
        == actual["message_history"]
    )
    assert len(continued["message_history"]) > len(actual["message_history"])
    assert "agent_script" not in cloudpickle.list_registry_pickle_by_value()


def test_schema_metadata_secrets_and_dependencies(
    pydantic_ai_script: ModuleType, tmp_path: Path
) -> None:
    ref = save_pydantic_ai(
        "agent_script::agent",
        path=str(tmp_path / "metadata.luml"),
        env_vars=["TEST_API_KEY"],
        manifest_model_name="example",
        manifest_model_version="2",
        manifest_model_description="description",
        manifest_extra_producer_tags=["extra"],
    )
    manifest = ref.get_manifest()
    assert manifest["name"] == "example"
    assert manifest["version"] == "2"
    assert manifest["description"] == "description"
    assert manifest["producer_tags"] == [
        "luml.ai::pydantic_ai:v1",
        "luml.ai::kind_llm:v1",
        "extra",
    ]
    assert manifest["env_vars"] == [
        {
            "name": "TEST_API_KEY",
            "description": "",
            "tags": ["dataforce.studio::runtime_secret:v1"],
        }
    ]
    schema = _archive_json(ref.path, "dtypes.json")
    assert schema["ext::output"] == pydantic_ai_script.agent.output_json_schema()
    assert schema["ext::input"]["required"] == ["user_prompt"]
    dependencies = _archive_json(ref.path, "env.json")["python3::conda_pip"][
        "dependencies"
    ]
    packages = [item["package"] for item in dependencies]
    assert any(package.startswith("pydantic-ai-slim==") for package in packages)
    assert any(package.startswith("cloudpickle==") for package in packages)
    assert any(package.startswith("fnnx==") for package in packages)
    assert not any(package.startswith("luml") for package in packages)


def test_factory_builds_injected_dependencies(
    pydantic_ai_script: ModuleType, tmp_path: Path
) -> None:
    agent, deps = pydantic_ai_script.make_with_deps()
    expected = agent.run_sync("first", deps=deps)
    ref = save_pydantic_ai(
        pydantic_ai_script.make_with_deps,
        path=str(tmp_path / "dependencies.luml"),
    )
    result = _run(ref.path, {"payload": {"user_prompt": "first"}})
    assert result["result"] == expected.output.model_dump(mode="json")
    assert any(
        part["part_kind"] == "tool-return" and part["content"] == 9
        for message in result["message_history"]
        for part in message["parts"]
    )
    with pytest.raises(ValueError, match="factory.*dependencies"):
        save_pydantic_ai(agent, path=str(tmp_path / "invalid.luml"))
    with pytest.raises(ValueError, match="factory.*dependencies"):
        save_pydantic_ai(lambda: agent, path=str(tmp_path / "missing.luml"))


def test_factory_builds_integer_dependencies(tmp_path: Path) -> None:
    def factory() -> tuple[Agent, int]:
        agent = Agent(TestModel(), deps_type=int)

        @agent.tool
        def read_value(ctx: RunContext[int]) -> int:
            return ctx.deps

        return agent, int()  # noqa: UP018

    agent, deps = factory()
    expected = agent.run_sync("first", deps=deps)
    ref = save_pydantic_ai(factory, path=str(tmp_path / "integer-dependencies.luml"))
    result = _run(ref.path, {"payload": {"user_prompt": "first"}})
    assert result["result"] == expected.output
    assert any(
        part["part_kind"] == "tool-return" and part["content"] == deps
        for message in result["message_history"]
        for part in message["parts"]
    )


def test_factory_cannot_capture_integer_dependencies(tmp_path: Path) -> None:
    captured_deps = 0

    def factory() -> tuple[Agent, int]:
        return Agent(TestModel(), deps_type=int), captured_deps

    path = tmp_path / "captured-integer-dependencies.luml"
    with pytest.raises(ValueError, match="factory.*construct.*dependencies"):
        save_pydantic_ai(factory, path=str(path))
    assert not path.exists()


@pytest.mark.parametrize("source", [None, 42, lambda: None, lambda: (None, {})])
def test_invalid_agents_fail_clearly(source: Any, tmp_path: Path) -> None:  # noqa: ANN401
    with pytest.raises(TypeError, match="Agent"):
        save_pydantic_ai(source, path=str(tmp_path / "invalid.luml"))


def test_anonymous_agent_requires_factory(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="factory|import path"):
        save_pydantic_ai(Agent(TestModel()), path=str(tmp_path / "anonymous.luml"))


def test_factory_cannot_pickle_an_agent_instance(tmp_path: Path) -> None:
    agent = Agent(TestModel())
    with pytest.raises(TypeError, match="factory.*build|factory.*construct"):
        save_pydantic_ai(lambda: agent, path=str(tmp_path / "captured.luml"))


@pytest.mark.parametrize("capture", ["closure", "default", "partial"])
def test_factory_cannot_capture_injected_dependencies(
    tmp_path: Path, capture: str
) -> None:
    captured_deps = {"api_key": "dummy-credential-for-regression-test"}

    def factory() -> tuple[Agent, dict]:
        return Agent(TestModel(), deps_type=dict), captured_deps

    def default_factory(deps: dict = captured_deps) -> tuple[Agent, dict]:
        return Agent(TestModel(), deps_type=dict), deps

    source = {
        "closure": factory,
        "default": default_factory,
        "partial": partial(default_factory, captured_deps),
    }[capture]
    path = tmp_path / "captured-dependencies.luml"
    with pytest.raises(ValueError, match="factory.*construct.*dependencies"):
        save_pydantic_ai(source, path=str(path), env_vars=["TEST_API_KEY"])
    assert not path.exists()


def test_factory_constructs_dependencies_from_runtime_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TEST_DEPENDENCY_SECRET", "unused-test-value")

    def factory() -> tuple[Agent, dict]:
        import os

        return Agent(TestModel(custom_output_text="ok"), deps_type=dict), {
            "api_key": os.environ["TEST_DEPENDENCY_SECRET"]
        }

    ref = save_pydantic_ai(
        factory,
        path=str(tmp_path / "runtime-dependencies.luml"),
        env_vars=["TEST_DEPENDENCY_SECRET"],
    )
    with tarfile.open(ref.path) as archive:
        file = archive.extractfile("variant_artifacts/extra_files/agent_factory.pkl")
        assert file is not None
        assert b"unused-test-value" not in file.read()
    assert _run(ref.path, {"payload": {"user_prompt": "first"}})["result"] == "ok"


def test_deferred_provider_sdk_runs_in_fresh_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    path = tmp_path / "deferred-provider.luml"
    subprocess.run(
        [
            sys.executable,
            "-c",
            textwrap.dedent(
                """
                import sys
                from pydantic_ai import Agent
                from luml.integrations.pydantic_ai import save_pydantic_ai

                def factory():
                    class OfflineAgent(Agent):
                        def run_sync(self, *args, **kwargs):
                            from pydantic_ai.models import infer_model
                            from pydantic_ai.models.test import TestModel

                            self.model = infer_model(self.model)
                            offline = TestModel(custom_output_text="offline")
                            with self.override(model=offline):
                                return super().run_sync(*args, **kwargs)

                    return OfflineAgent("openai:gpt-4o", defer_model_check=True)

                assert "openai" not in sys.modules
                save_pydantic_ai(factory, path=sys.argv[1], env_vars=["OPENAI_API_KEY"])
                """
            ),
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    dependencies = _archive_json(str(path), "env.json")["python3::conda_pip"][
        "dependencies"
    ]
    assert any(dep["package"].startswith("openai==") for dep in dependencies)
    monkeypatch.setenv("OPENAI_API_KEY", "unused-test-value")
    assert (
        _run(str(path), {"payload": {"user_prompt": "offline"}})["result"] == "offline"
    )


def test_provider_sdk_is_captured_without_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TEST_PROVIDER_KEY", "unused-test-value")

    def factory() -> Agent:
        import os

        from pydantic_ai.models.openai import OpenAIChatModel
        from pydantic_ai.providers.openai import OpenAIProvider

        model = OpenAIChatModel(
            "example", provider=OpenAIProvider(api_key=os.environ["TEST_PROVIDER_KEY"])
        )
        agent = Agent(model)
        agent.model = TestModel(custom_output_text="offline")
        return agent

    ref = save_pydantic_ai(
        factory,
        path=str(tmp_path / "provider.luml"),
        env_vars=["TEST_PROVIDER_KEY"],
    )
    dependencies = _archive_json(ref.path, "env.json")["python3::conda_pip"][
        "dependencies"
    ]
    assert any(dep["package"].startswith("openai==") for dep in dependencies)
    assert (
        _run(ref.path, {"payload": {"user_prompt": "offline"}})["result"] == "offline"
    )


def test_template_uses_separate_sync_and_async_runs(tmp_path: Path) -> None:
    with ThreadPoolExecutor() as executor:
        context = Context(str(tmp_path), {}, executor, "cpu")
        function = PydanticAIFunc(context)
        function.agent = Agent(TestModel(custom_output_text="ok"))
        function.deps = None
        calls = []

        def sync(prompt: str, **kwargs: Any) -> Any:  # noqa: ANN401
            calls.append("sync")
            return Agent(TestModel(custom_output_text="ok")).run_sync(prompt, **kwargs)

        async def run(prompt: str, **kwargs: Any) -> Any:  # noqa: ANN401
            calls.append("async")
            return await Agent(TestModel(custom_output_text="ok")).run(prompt, **kwargs)

        function.agent.run_sync = sync
        function.agent.run = run
        assert (
            function.compute({"payload": {"user_prompt": "first"}}, {})["result"]
            == "ok"
        )
        assert (
            asyncio.run(
                function.compute_async({"payload": {"user_prompt": "second"}}, {})
            )["result"]
            == "ok"
        )
        assert calls == ["sync", "async"]
        with pytest.raises(ValueError, match="message_history"):
            function.compute(
                {"payload": {"user_prompt": "bad", "message_history": [{}]}}, {}
            )


def test_tracker_detects_and_saves_agent(
    pydantic_ai_script: ModuleType, tmp_path: Path
) -> None:
    assert ExperimentTracker._detect_flavor(pydantic_ai_script.agent) == "pydantic_ai"
    ref = ExperimentTracker._save_model_with_flavor(
        pydantic_ai_script.agent,
        None,
        "pydantic_ai",
        path=str(tmp_path / "tracker.luml"),
    )
    assert ref.get_manifest()["producer_tags"][0] == "luml.ai::pydantic_ai:v1"
