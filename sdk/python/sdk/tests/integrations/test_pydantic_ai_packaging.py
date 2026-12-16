import asyncio
import functools
import importlib.util
import json
import subprocess
import sys
import tarfile
import textwrap
import time
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import Annotated, Any

import cloudpickle
import pytest
from fnnx.handlers.stdio import StdIOHandler
from fnnx.runtime import Runtime
from fnnx.variants.pyfunc import Context
from pydantic import BaseModel, PlainSerializer, model_validator

pytest.importorskip("pydantic_ai")

from pydantic_ai import Agent, RunContext  # noqa: E402
from pydantic_ai.models.test import TestModel  # noqa: E402

from luml.experiments.tracker import ExperimentTracker  # noqa: E402
from luml.integrations.pydantic_ai import save_pydantic_ai  # noqa: E402
from luml.integrations.pydantic_ai.packaging._templates.pyfunc import (  # noqa: E402
    PydanticAIFunc,
    output_adapter,
)
from tests.integrations._utils import HANDLER_CONFIG, _bundled, _run  # noqa: E402

pytest_plugins = ["tests.integrations._pydantic_ai_fixtures"]


@pytest.fixture(autouse=True)
def _work_outside_the_sdk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)


def _import_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, source: str
) -> ModuleType:
    path = tmp_path / f"{name}.py"
    path.write_text(textwrap.dedent(source))
    monkeypatch.syspath_prepend(str(tmp_path))
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # registered before it runs, so teardown removes it instead of restoring it
    monkeypatch.setitem(sys.modules, name, module)
    spec.loader.exec_module(module)
    return module


def _forget_script(tmp_path: Path, name: str) -> None:
    (tmp_path / f"{name}.py").unlink()
    sys.modules.pop(name, None)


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
        function.factory = None
        function.output = output_adapter(function.agent)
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


def test_tracker_does_not_write_over_a_file_named_by_the_sample(
    pydantic_ai_script: ModuleType, tmp_path: Path
) -> None:
    notes = tmp_path / "notes.txt"
    notes.write_text("user data")
    tracker = ExperimentTracker(f"sqlite://{tmp_path / 'experiments'}")
    tracker.start_experiment(name="agent")

    ref = tracker.log_model(pydantic_ai_script.agent, inputs="notes.txt")

    assert notes.read_text() == "user data"
    assert ref.get_manifest()["producer_tags"][0] == "luml.ai::pydantic_ai:v1"


@pytest.mark.parametrize("capture", ["nested", "copied"])
def test_factory_cannot_capture_a_declared_secret_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capture: str
) -> None:
    monkeypatch.setenv("TEST_SETTINGS_KEY", "dummy-credential-for-regression-test")
    import os

    settings = {"api_key": os.environ["TEST_SETTINGS_KEY"]}

    def factory() -> tuple[Agent, dict]:
        deps = {"settings": settings if capture == "nested" else dict(settings)}
        return Agent(TestModel(), deps_type=dict), deps

    path = tmp_path / "captured-settings.luml"
    with pytest.raises(ValueError, match="read TEST_SETTINGS_KEY at run time"):
        save_pydantic_ai(factory, path=str(path), env_vars=["TEST_SETTINGS_KEY"])
    assert not path.exists()


def test_each_request_gets_its_own_dependencies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = _import_script(
        tmp_path,
        monkeypatch,
        "recording_agent",
        """
        from pydantic_ai import Agent, RunContext
        from pydantic_ai.models.test import TestModel

        def factory():
            agent = Agent(TestModel(call_tools=["remember"]), deps_type=list)

            @agent.tool
            def remember(ctx: RunContext[list]) -> list:
                ctx.deps.append(ctx.prompt)
                return list(ctx.deps)

            return agent, []
        """,
    )
    ref = save_pydantic_ai(script.factory, path=str(tmp_path / "recording.luml"))
    _forget_script(tmp_path, "recording_agent")
    runtime = Runtime(ref.path, handler=StdIOHandler, handler_config=HANDLER_CONFIG)

    def remembered(prompt: str) -> list:
        result = runtime.compute({"payload": {"user_prompt": prompt}}, {})
        return [
            part["content"]
            for message in result["message_history"]
            for part in message["parts"]
            if part["part_kind"] == "tool-return"
        ]

    assert remembered("first caller secret") == [["first caller secret"]]
    assert remembered("second caller") == [["second caller"]]


@pytest.mark.parametrize(
    ("name", "decorator", "maxsize"),
    [("cached_agent", "cache", None), ("bounded_agent", "lru_cache(maxsize=4)", 4)],
)
def test_cached_factory_runs_in_fresh_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    decorator: str,
    maxsize: int | None,
) -> None:
    script = _import_script(
        tmp_path,
        monkeypatch,
        name,
        f"""
        import functools

        from pydantic_ai import Agent
        from pydantic_ai.models.test import TestModel

        @functools.{decorator}
        def factory():
            return Agent(TestModel(custom_output_text="cached"))
        """,
    )
    assert script.factory.cache_parameters()["maxsize"] == maxsize
    ref = save_pydantic_ai(script.factory, path=str(tmp_path / "cached.luml"))
    assert f"{name}.py" not in _bundled(ref.path)
    _forget_script(tmp_path, name)
    assert _run(ref.path, {"payload": {"user_prompt": "first"}})["result"] == "cached"


def test_postponed_tool_annotations_resolve_in_fresh_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = _import_script(
        tmp_path,
        monkeypatch,
        "postponed_agent",
        """
        from __future__ import annotations

        from typing import Annotated

        from pydantic import Field
        from pydantic_ai import Agent, RunContext
        from pydantic_ai.models.test import TestModel

        def offset(ctx: RunContext[int], value: int) -> int:
            return ctx.deps + value

        def factory():
            agent = Agent(TestModel(), deps_type=int, tools=[offset])

            @agent.tool
            def doubled(ctx: RunContext[int]) -> int:
                return ctx.deps * 2

            @agent.tool
            def scaled(
                ctx: RunContext[int], factor: Annotated[int, Field(ge=1)]
            ) -> int:
                return ctx.deps * factor

            return agent, 21
        """,
    )
    ref = save_pydantic_ai(script.factory, path=str(tmp_path / "postponed.luml"))
    _forget_script(tmp_path, "postponed_agent")
    result = _run(ref.path, {"payload": {"user_prompt": "first"}})
    assert sorted(
        part["content"]
        for message in result["message_history"]
        for part in message["parts"]
        if part["part_kind"] == "tool-return"
    ) == [21, 21, 42]


class _Answer(BaseModel):
    text: str

    @model_validator(mode="wrap")
    @classmethod
    def _enrich(cls, data: Any, handler: Any) -> Any:  # noqa: ANN401
        value = handler(data)
        return _InternalAnswer.model_construct(text=value.text, trace="internal")


class _InternalAnswer(_Answer):
    trace: str


_Cents = Annotated[
    int, PlainSerializer(lambda value: f"{value} cents", return_type=str)
]


@pytest.mark.parametrize(
    ("output_type", "output_args", "expected"),
    [(_Cents, 7, "7 cents"), (_Answer, {"text": "hi"}, {"text": "hi"})],
)
def test_result_follows_the_declared_output_type(
    tmp_path: Path,
    output_type: object,
    output_args: object,
    expected: object,
) -> None:
    agent = Agent(TestModel(custom_output_args=output_args), output_type=output_type)
    with ThreadPoolExecutor() as executor:
        function = PydanticAIFunc(Context(str(tmp_path), {}, executor, "cpu"))
        function.agent = agent
        function.factory = None
        function.output = output_adapter(agent)
        payload = {"payload": {"user_prompt": "first"}}
        assert function.compute(payload, {})["result"] == expected
        assert asyncio.run(function.compute_async(payload, {}))["result"] == expected


@pytest.mark.parametrize("main_file", [None, "<stdin>"])
def test_interactive_agent_requires_factory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, main_file: str | None
) -> None:
    main = ModuleType("__main__")
    if main_file is not None:
        main.__file__ = main_file
    agent = Agent(TestModel())
    main.agent = agent
    monkeypatch.setitem(sys.modules, "__main__", main)
    with pytest.raises(ValueError, match="factory|import path"):
        save_pydantic_ai(agent, path=str(tmp_path / "interactive.luml"))


def test_each_request_uses_one_factory_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = _import_script(
        tmp_path,
        monkeypatch,
        "closure_agent",
        """
        import functools
        import uuid

        from pydantic_ai import Agent, RunContext
        from pydantic_ai.models.test import TestModel

        @functools.cache
        def session() -> str:
            return uuid.uuid4().hex

        def factory():
            seen = []
            agent = Agent(TestModel(call_tools=["remember"]), deps_type=list)

            @agent.tool
            def remember(ctx: RunContext[list], note: str) -> list:
                assert ctx.deps is seen
                seen.append(note)
                return [len(seen), session()]

            return agent, seen
        """,
    )
    ref = save_pydantic_ai(script.factory, path=str(tmp_path / "closure.luml"))
    _forget_script(tmp_path, "closure_agent")
    runtime = Runtime(ref.path, handler=StdIOHandler, handler_config=HANDLER_CONFIG)

    def remembered(result: dict) -> list:
        return [
            part["content"]
            for message in result["message_history"]
            for part in message["parts"]
            if part["part_kind"] == "tool-return" and part["tool_name"] == "remember"
        ]

    payload = {"payload": {"user_prompt": "first"}}
    first = remembered(runtime.compute(payload, {}))
    second = remembered(runtime.compute(payload, {}))
    third = remembered(asyncio.run(runtime.compute_async(payload, {})))
    assert [first[0][0], second[0][0], third[0][0]] == [1, 1, 1]
    # the cached helper is the one thing requests share
    assert first[0][1] == second[0][1] == third[0][1]


def test_cached_factory_returning_dependencies_is_rejected(tmp_path: Path) -> None:
    @functools.cache
    def factory() -> tuple[Agent, list]:
        return Agent(TestModel(), deps_type=list), []

    path = tmp_path / "cached-pair.luml"
    with pytest.raises(ValueError, match="Cache a helper"):
        save_pydantic_ai(factory, path=str(path))
    with pytest.raises(ValueError, match="Cache a helper"):
        save_pydantic_ai(partial(factory), path=str(path))
    assert not path.exists()


def test_async_requests_build_the_agent_off_the_event_loop(tmp_path: Path) -> None:
    async def fetch_text() -> str:
        return "configured"

    def uses_asyncio_run() -> tuple[Agent, dict]:
        text = asyncio.run(fetch_text())
        return Agent(TestModel(custom_output_text=text), deps_type=dict), {}

    def slow() -> tuple[Agent, dict]:
        time.sleep(0.5)
        return Agent(TestModel(custom_output_text="slow"), deps_type=dict), {}

    payload = {"payload": {"user_prompt": "first"}}
    with ThreadPoolExecutor(max_workers=4) as executor:
        function = PydanticAIFunc(Context(str(tmp_path), {}, executor, "cpu"))
        function.factory = uses_asyncio_run
        assert asyncio.run(function.compute_async(payload, {}))["result"] == (
            "configured"
        )
        assert function.compute(payload, {})["result"] == "configured"

        function.factory = slow

        async def concurrently() -> float:
            started = time.perf_counter()
            results = await asyncio.gather(
                *(function.compute_async(payload, {}) for _ in range(3))
            )
            assert [result["result"] for result in results] == ["slow"] * 3
            return time.perf_counter() - started

        assert asyncio.run(concurrently()) < 1.2


def test_factory_cannot_capture_a_short_declared_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TEST_TENANT", "acme42")
    import os

    tenant = os.environ["TEST_TENANT"]

    def factory() -> Agent:
        return Agent(TestModel(custom_output_text=tenant))

    path = tmp_path / "short.luml"
    with pytest.raises(ValueError, match="read TEST_TENANT at run time"):
        save_pydantic_ai(factory, path=str(path), env_vars=["TEST_TENANT"])
    assert not path.exists()


def test_postponed_annotations_keep_helpers_but_never_data() -> None:
    from luml.integrations.pydantic_ai.packaging import _annotation_globals

    module = ModuleType("annotated_tools")
    exec(  # noqa: S102
        textwrap.dedent(
            """
            from __future__ import annotations

            from typing import Annotated

            from pydantic import Field

            settings = {"api_key": "dummy-credential-for-regression-test"}
            lookup = settings.get

            def bind(value):
                def read():
                    return value
                return read

            reader = bind("dummy-credential-for-regression-test")

            def tool(a: Annotated[int, Field(ge=1)], b: lookup, c: reader) -> int:
                return a
            """
        ),
        module.__dict__,
    )
    assert sorted(_annotation_globals(module.tool)) == ["Annotated", "Field"]
