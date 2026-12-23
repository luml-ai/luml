import random
from collections.abc import Sequence

from luml_express.prompt_optimization.dataclasses import Example
from luml_express.prompt_optimization.graph import Graph
from luml_express.prompt_optimization.llm import LLM, InvalidLLMResponseError
from luml_express.prompt_optimization.optimizers._base import BaseOptimizer
from luml_express.prompt_optimization.optimizers._eval import BaseMetric, ExactMatch
from luml_express.prompt_optimization.optimizers._utils import run_examples
from luml_express.prompt_optimization.trace import Trace


class RandomFewShotOptimizer(BaseOptimizer):
    def __init__(
        self,
        graph: Graph,
        max_training_examples: int,
        max_examples_per_node: int,
        llm: LLM,
        metrics: Sequence[BaseMetric] = (ExactMatch(),),
    ) -> None:
        self.graph = graph
        self.llm = llm
        self.metrics = metrics

        self.max_training_examples = max_training_examples
        self.max_examples_per_node = max_examples_per_node

    async def optimize(self, examples: list[Example]) -> None:
        rng = random.Random(42)
        training_examples = rng.sample(
            examples, min(len(examples), self.max_training_examples)
        )

        trace = Trace()
        completed = await run_examples(
            self.graph, training_examples, self.llm, trace, self.metrics
        )
        if training_examples and not completed:
            raise InvalidLLMResponseError(
                "Optimization failed: the LLM returned no valid structured response "
                "for any training example."
            )

        for node in self.graph.nodes.values():
            if id(node) in trace._examples:
                node_examples = trace._examples[id(node)][:]
                rng.shuffle(node_examples)
                node.set_examples(node_examples[: self.max_examples_per_node])
