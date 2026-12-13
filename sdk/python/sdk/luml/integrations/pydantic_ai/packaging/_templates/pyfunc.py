import importlib
import json
from typing import Any

from fnnx.variants.pyfunc import PyFunc
from pydantic import BaseModel
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessage
from pydantic_core import to_jsonable_python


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


class PydanticAIFunc(PyFunc):
    def warmup(self) -> None:
        agent_path = self.fnnx_context.get_value("agent_path")
        if agent_path:
            module_name, object_name = agent_path.split("::", 1)
            value = getattr(importlib.import_module(module_name), object_name)
            factory = False
        else:
            import cloudpickle

            with open(
                self.fnnx_context.get_filepath("agent_factory.pkl"), "rb"
            ) as file:
                value = cloudpickle.load(file)()
            factory = True
        self.agent, self.deps = unpack_agent(value, factory=factory)

    def _response(self, result: Any) -> dict:  # noqa: ANN401
        return {
            "result": to_jsonable_python(result.output),
            "message_history": json.loads(result.all_messages_json()),
        }

    def compute(self, inputs: dict, dynamic_attributes: dict) -> dict:
        payload = AgentInput.model_validate(inputs["payload"])
        result = self.agent.run_sync(
            payload.user_prompt,
            message_history=payload.message_history,
            deps=self.deps,
        )
        return self._response(result)

    async def compute_async(self, inputs: dict, dynamic_attributes: dict) -> dict:
        payload = AgentInput.model_validate(inputs["payload"])
        result = await self.agent.run(
            payload.user_prompt,
            message_history=payload.message_history,
            deps=self.deps,
        )
        return self._response(result)
