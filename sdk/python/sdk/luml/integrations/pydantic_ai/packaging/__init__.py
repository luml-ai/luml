import ast
import inspect
import marshal
import os
import re
import tempfile
import typing
from collections.abc import Callable
from functools import _lru_cache_wrapper, partial
from importlib.metadata import requires, version
from pathlib import Path
from types import CodeType, FunctionType, ModuleType
from typing import Any, BinaryIO, Literal

import cloudpickle
from fnnx.extras.builder import PyfuncBuilder
from fnnx.extras.pydantic_models.manifest import JSON, Var
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessagesTypeAdapter
from pydantic_ai.models import infer_model_profile

from luml._constants import FNNX_PRODUCER_NAME
from luml.artifacts.model import ModelReference
from luml.integrations.function.packaging import _FunctionPickler
from luml.integrations.pydantic_ai.packaging._templates.pyfunc import (
    AgentInput,
    PydanticAIFunc,
    unpack_agent,
)
from luml.utils.deps import add_local_modules, find_dependencies
from luml.utils.imports import dyn_import, get_object_path, get_version
from luml.utils.packaging import add_dependencies
from luml.utils.time import get_epoch


def _annotation_globals(function: FunctionType) -> dict[str, Any]:
    # postponed annotations are strings, which cloudpickle does not follow:
    # keep the types they name so the restored tools can resolve them
    texts = [
        value for value in function.__annotations__.values() if isinstance(value, str)
    ]
    codes = [function.__code__]
    while codes:
        for constant in codes.pop().co_consts:
            if isinstance(constant, CodeType):
                codes.append(constant)
            elif isinstance(constant, str | tuple):
                texts.extend(
                    item
                    for item in (
                        constant if isinstance(constant, tuple) else (constant,)
                    )
                    if isinstance(item, str)
                )
    names = set()
    for text in texts:
        try:
            tree = ast.parse(text, mode="eval")
        except (SyntaxError, ValueError):
            continue
        names.update(node.id for node in ast.walk(tree) if isinstance(node, ast.Name))
    found = {}
    for name in names:
        value = function.__globals__.get(name)
        # types and annotation helpers such as `Field`, never data values:
        # no closures and no methods bound to an object
        if (
            isinstance(value, type | ModuleType)
            or (inspect.isfunction(value) and value.__closure__ is None)
            or (
                inspect.isbuiltin(value)
                and isinstance(getattr(value, "__self__", None), ModuleType | None)
            )
            or typing.get_origin(value) is not None
            or type(value).__module__ in ("typing", "typing_extensions")
        ):
            found[name] = value
    return found


class _FactoryPickler(_FunctionPickler):
    def __init__(self, file: BinaryIO, dependencies: object) -> None:
        super().__init__(file)
        self._dependencies = dependencies
        # strings the factory captured as data; code literals travel marshalled
        self.captured: set[str] = set()

    def persistent_id(self, obj: object) -> None:
        if isinstance(obj, str):
            self.captured.add(obj)
        if self._dependencies is not None and obj is self._dependencies:
            raise ValueError(
                "The factory must construct injected dependencies inside the artifact, "
                "not capture an existing instance"
            )

    def reducer_override(self, obj: object) -> Any:  # noqa: ANN401
        if isinstance(obj, Agent):
            raise TypeError(
                "The factory must construct the Agent, not capture an instance"
            )
        if isinstance(obj, CodeType):
            # code metadata can share interned values with constructed dependencies
            return marshal.loads, (marshal.dumps(obj),)
        reduced: Any = super().reducer_override(obj)
        if isinstance(obj, FunctionType) and isinstance(reduced, tuple):
            reduced[2][1]["__globals__"].update(_annotation_globals(obj))
        return reduced


def save_pydantic_ai(  # noqa: C901
    agent: Agent | Callable[[], Agent | tuple[Agent, Any]] | str,
    path: str | None = None,
    dependencies: Literal["default", "all"] | list[str] = "default",
    extra_dependencies: list[str] | None = None,
    extra_code_modules: list[str] | Literal["auto"] | None = "auto",
    env_vars: list[str] | None = None,
    manifest_model_name: str | None = None,
    manifest_model_version: str | None = None,
    manifest_model_description: str | None = None,
    manifest_extra_producer_tags: list[str] | None = None,
) -> ModelReference:
    """Package an agent's code without serializing the agent instance.

    Pass an import path (``module::agent``), an importable Agent instance, or
    a zero-argument factory. Factories are pickled by value. For injected
    dependencies, the factory must build and return ``(agent, dependencies)``.
    A factory runs again for every request (off the event loop for async
    calls), so each request gets its own agent and dependencies; keep it
    cheap and cache a helper with ``functools.cache`` for expensive resources
    requests should share. A cached factory may return only an agent.
    Local tool and output classes travel through ``extra_code_modules``.

    Input ``payload`` is ``{"user_prompt": str, "message_history": [...]}``;
    history is optional. Outputs are ``result`` and JSON ``message_history``,
    which can be passed to the next call. The result schema comes from the
    agent's output type; saving makes no model calls. Declare API key names
    with ``env_vars``; a factory that captured one of their values is
    rejected. Defaults pin the framework and its imported provider packages;
    add other tool dependencies with ``extra_dependencies``.
    """
    agent_path = agent if isinstance(agent, str) else None
    source = dyn_import(agent) if isinstance(agent, str) else agent
    factory = source if callable(source) and not isinstance(source, Agent) else None
    restored, injected_dependencies = unpack_agent(
        factory() if factory else source, factory=factory is not None
    )
    if factory is None and agent_path is None:
        try:
            _, agent_path = get_object_path(restored)
        except ValueError as exc:
            raise ValueError(
                "Pass an import path or a factory that builds the Agent"
            ) from exc

    builder = PyfuncBuilder(
        PydanticAIFunc,
        model_name=manifest_model_name,
        model_description=manifest_model_description,
        model_version=manifest_model_version,
    )
    builder.set_producer_info(
        name=FNNX_PRODUCER_NAME,
        version=get_version("luml"),
        tags=[
            FNNX_PRODUCER_NAME + "::pydantic_ai:v1",
            FNNX_PRODUCER_NAME + "::kind_llm:v1",
            *(manifest_extra_producer_tags or []),
        ],
    )
    builder.define_dtype("ext::input", AgentInput.model_json_schema())
    builder.define_dtype("ext::output", restored.output_json_schema())
    builder.define_dtype("ext::history", ModelMessagesTypeAdapter.json_schema())
    builder.add_input(JSON(name="payload", content_type="JSON", dtype="ext::input"))
    builder.add_output(JSON(name="result", content_type="JSON", dtype="ext::output"))
    builder.add_output(
        JSON(name="message_history", content_type="JSON", dtype="ext::history")
    )
    factory_source = factory
    while isinstance(factory_source, partial | _lru_cache_wrapper):
        if (
            isinstance(factory_source, _lru_cache_wrapper)
            and injected_dependencies is not None
        ):
            raise ValueError(
                "Do not cache a factory that returns (agent, dependencies): every "
                "request needs its own dependencies. Cache a helper that builds "
                "the shared resource instead"
            )
        factory_source = (
            factory_source.func
            if isinstance(factory_source, partial)
            else factory_source.__wrapped__
        )
    module = inspect.getmodule(factory_source) if factory_source is not None else None
    module_file = getattr(module, "__file__", None)
    if isinstance(restored.model, str) and dependencies in ("default", "all"):
        # import deferred provider SDKs without creating clients or requiring secrets
        infer_model_profile(restored.model)
    add_dependencies(
        builder,
        dependencies,
        extra_dependencies,
        extra_code_modules if factory else None,
        default_packages=["pydantic", "cloudpickle"],
        exclude_modules=[module_file] if module_file else [],
    )
    if dependencies == "default":
        builder.add_runtime_dependency(
            f"pydantic-ai-slim=={version('pydantic-ai-slim').split('+')[0]}"
        )
        framework_packages = {
            re.split(r"[\s\[<>=!~;]", requirement, maxsplit=1)[0]
            .replace("_", "-")
            .lower()
            for requirement in requires("pydantic-ai-slim") or []
        }
        framework_packages.discard("pydantic")
        imported_dependencies, _ = find_dependencies()
        for dependency in imported_dependencies:
            package, _, installed_version = dependency.partition("==")
            if package.replace("_", "-").lower() in framework_packages:
                builder.add_runtime_dependency(
                    f"{package}=={installed_version.split('+')[0]}"
                )
    if factory is None:
        add_local_modules(builder, extra_code_modules, include_main=True)
    for name in env_vars or []:
        builder.add_env_var(
            Var(name=name, description="", tags=["dataforce.studio::runtime_secret:v1"])
        )

    path = path or f"pydantic_ai_model_{get_epoch()}.luml"
    with tempfile.TemporaryDirectory() as directory:
        if factory is None:
            builder.set_extra_values({"agent_path": agent_path})
        else:
            registered = cloudpickle.list_registry_pickle_by_value()
            register = module is not None and module.__name__ not in registered
            try:
                if register:
                    cloudpickle.register_pickle_by_value(module)
                factory_path = Path(directory) / "agent_factory.pkl"
                with factory_path.open("wb") as file:
                    pickler = _FactoryPickler(file, injected_dependencies)
                    pickler.dump(factory)
            finally:
                if register:
                    cloudpickle.unregister_pickle_by_value(module)
            pickled = factory_path.read_bytes()
            for name in env_vars or []:
                value = os.environ.get(name, "")
                # a captured value of any length, or a long one anywhere (short
                # ones would match code and pickle bytes by chance)
                if (value and value in pickler.captured) or (
                    len(value) >= 8 and value.encode() in pickled
                ):
                    raise ValueError(
                        f"The factory must read {name} at run time, "
                        "not capture its value"
                    )
            builder.add_file(str(factory_path), target_path="agent_factory.pkl")
        builder.save(path)
    return ModelReference(path)
