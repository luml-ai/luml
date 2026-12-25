from abc import ABC, abstractmethod

from luml_express.prompt_optimization.dataclasses import Example
from luml_express.prompt_optimization.graph import Graph


class BaseOptimizer(ABC):
    def __init__(self, graph: Graph) -> None:
        self.graph = graph

    @abstractmethod
    async def optimize(self, examples: list[Example]) -> None:
        pass
