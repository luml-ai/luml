import asyncio
import json
import sys
import tarfile
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import Any

import cloudpickle
import pytest
from fnnx.variants.pyfunc import Context

pytest.importorskip("pydantic_ai")

from pydantic_ai import Agent  # noqa: E402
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
