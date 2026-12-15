import importlib
import json
import operator
from collections.abc import Callable
from functools import reduce
from typing import Any

from fnnx.variants.pyfunc import PyFunc
from pydantic import BaseModel, TypeAdapter
from pydantic_ai import Agent
from pydantic_ai._output import types_from_output_spec
from pydantic_ai.messages import ModelMessage


class AgentInput(BaseModel):
    user_prompt: str
    message_history: list[ModelMessage] | None = None


def unpack_agent(value: Any, *, factory: bool) -> tuple[Agent, Any]:  # noqa: ANN401
    deps = None
    if factory and isinstance(value, tuple) and len(value) == 2:
        value, deps = value
    if not isinstance(value, Agent):
        raise TypeError("Expected an Agent or a factory returning an Agent")
    if value.deps_type is not type(None) and (not factory or deps is None):
        raise ValueError(
            "Use a factory returning (agent, dependencies) for an Agent "
            "that requires injected dependencies"
        )
    return value, deps


def output_adapter(agent: Agent[Any, Any]) -> TypeAdapter:
    # the types output_json_schema() publishes, so results follow that schema
    types = types_from_output_spec(agent.output_type)
    return TypeAdapter(reduce(operator.or_, types))


class PydanticAIFunc(PyFunc):
    def warmup(self) -> None:
        agent_path = self.fnnx_context.get_value("agent_path")
        factory: Callable[[], Any] | None = None
        if agent_path:
            module_name, object_name = agent_path.split("::", 1)
            value = getattr(importlib.import_module(module_name), object_name)
        else:
            import cloudpickle

            with open(
                self.fnnx_context.get_filepath("agent_factory.pkl"), "rb"
            ) as file:
                factory = cloudpickle.load(file)
            value = factory()
        self.agent, deps = unpack_agent(value, factory=factory is not None)
        # dependencies are rebuilt for every request, so state a tool keeps in
        # them never reaches another caller
        self.factory = factory if deps is not None else None
        self.output = output_adapter(self.agent)

    def _deps(self) -> Any:  # noqa: ANN401
        if self.factory is None:
            return None
        return unpack_agent(self.factory(), factory=True)[1]

    def _response(self, result: Any) -> dict:  # noqa: ANN401
        return {
            "result": self.output.dump_python(
                result.output, mode="json", by_alias=True
            ),
            "message_history": json.loads(result.all_messages_json()),
        }

    def compute(self, inputs: dict, dynamic_attributes: dict) -> dict:
        payload = AgentInput.model_validate(inputs["payload"])
        result = self.agent.run_sync(
            payload.user_prompt,
            message_history=payload.message_history,
            deps=self._deps(),
        )
        return self._response(result)

    async def compute_async(self, inputs: dict, dynamic_attributes: dict) -> dict:
        payload = AgentInput.model_validate(inputs["payload"])
        result = await self.agent.run(
            payload.user_prompt,
            message_history=payload.message_history,
            deps=self._deps(),
        )
        return self._response(result)
