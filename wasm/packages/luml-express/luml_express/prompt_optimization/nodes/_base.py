from abc import ABC, abstractmethod
from typing import Any

from luml_express.prompt_optimization.dataclasses import (
    LLMExample,
    NodeOutput,
    Socket,
    StateDescriptor,
)
from luml_express.prompt_optimization.llm import LLM
from luml_express.prompt_optimization.trace import Trace


class BaseNode(ABC):
    _injected_node_name: str = ""
    _instruction: str | None = None
    _examples: list[LLMExample] | None = None
    _frozen_id: int | None = None
    hint: str | None = None

    @property
    @abstractmethod
    def input_names(self) -> list[str]:
        pass

    @property
    @abstractmethod
    def output_names(self) -> list[str]:
        pass

    @property
    @abstractmethod
    def listens_to(self) -> list[Socket]:
        pass

    @property
    @abstractmethod
    def reads(self) -> list[StateDescriptor]:
        pass

    @property
    @abstractmethod
    def is_lazy(self) -> bool:
        pass

    @abstractmethod
    def add_output_connection(
        self,
        output_field_name: str,
        sockets_to_trigger: list[Socket],
        states_to_write: list[StateDescriptor],
    ) -> None:
        pass

    @abstractmethod
    def get_socket_by_field_name(
        self, field_name: str
    ) -> tuple[Socket, StateDescriptor]:
        pass

    @abstractmethod
    async def generate(
        self, inputs: dict[str, Any], llm: LLM, trace: Trace | None
    ) -> NodeOutput:
        pass

    @abstractmethod
    def to_dict(self) -> dict[str, Any]:
        pass

    @classmethod
    @abstractmethod
    def from_dict(cls, data: dict[str, Any]) -> "BaseNode":
        pass

    def __repr__(self) -> str:
        return f"<{self.__class__.__name__} {self._injected_node_name}>"

    def set_examples(self, examples: list[LLMExample]) -> None:
        self._examples = examples

    def set_instruction(self, instruction: str) -> None:
        self._instruction = instruction
