from luml_express.prompt_optimization.dataclasses import Example
from luml_express.prompt_optimization.graph import Graph
from luml_express.prompt_optimization.llm import LLM
from luml_express.prompt_optimization.optimizers._base import BaseOptimizer
from luml_express.prompt_optimization.optimizers._instruction_proposal import (
    propose_instructions,
)


class ZeroShotOptimizer(BaseOptimizer):
    def __init__(
        self,
        graph: Graph,
        llm: LLM,
        task_description: str | None = None,
    ) -> None:
        self.graph = graph
        self.llm = llm
        self.task_description = task_description

    async def optimize(self, examples: list[Example]) -> None:
        proposals = await propose_instructions(
            self.graph,
            self.llm,
            n_instructions=1,
            task_description=self.task_description,
            examples=examples,
        )
        for node in self.graph.nodes.values():
            if id(node) in proposals:
                node.set_instruction(proposals[id(node)][0])
