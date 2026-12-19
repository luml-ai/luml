from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Self

from .dataclasses import Example, Field
from .graph import Graph
from .llm import AnthropicProvider, OpenAIProvider
from .nodes.gate import Gate
from .nodes.io import InputNode, OutputNode
from .nodes.processor import Processor

if TYPE_CHECKING:
    import pandas as pd

__all__ = [
    "AnthropicProvider",
    "Field",
    "Gate",
    "Graph",
    "InputNode",
    "OpenAIProvider",
    "OutputNode",
    "Processor",
    "PromptOptimizationModel",
]

_SMALL_SIZE_THRESHOLD = 64


@dataclass
class PromptOptimizationModel:
    graph: Graph
    student: OpenAIProvider | AnthropicProvider

    @classmethod
    async def fit(
        cls,
        data: pd.DataFrame | None,
        graph: Graph,
        *,
        student: OpenAIProvider | AnthropicProvider,
        teacher: OpenAIProvider | AnthropicProvider,
        task_description: str | None = None,
        evaluation_mode: Literal["None", "Exact match", "LLM-as-a-judge"] = "None",
        criteria_list: list[str] | None = None,
    ) -> Self:
        """Optimize a graph copy using columns named by its input and output fields.

        Pass None for data or use evaluation_mode="None" for zero-shot training.
        """
        from .optimizers._eval import ExactMatch, LLMJudge
        from .optimizers.few_shot import RandomFewShotOptimizer
        from .optimizers.jedi import JEDIOptimizer
        from .optimizers.zero_shot import ZeroShotOptimizer

        if graph.input_node is None or graph.output_node is None:
            raise ValueError("Graph requires an input node and an output node")
        if evaluation_mode not in ("None", "Exact match", "LLM-as-a-judge"):
            raise ValueError(f"Unknown evaluation mode: {evaluation_mode}")
        examples = []
        if data is not None and not data.empty and evaluation_mode != "None":
            inputs = graph.input_node.output_names
            outputs = graph.output_node.input_names
            if not data.columns.is_unique:
                raise ValueError("Training columns must have unique names")
            for name in inputs + outputs:
                if name not in data:
                    raise ValueError(f"Training data is missing column {name!r}")
            examples = [
                Example({k: row[k] for k in inputs}, {k: row[k] for k in outputs})
                for row in data.to_dict(orient="records")
            ]

        graph = deepcopy(graph)
        if len(examples) < _SMALL_SIZE_THRESHOLD:
            await ZeroShotOptimizer(graph, teacher, task_description).optimize(examples)
            if examples:
                await RandomFewShotOptimizer(
                    graph,
                    max_training_examples=_SMALL_SIZE_THRESHOLD,
                    max_examples_per_node=8,
                    llm=student,
                ).optimize(examples)
        else:
            if evaluation_mode == "LLM-as-a-judge" and not criteria_list:
                raise ValueError("LLM-as-a-judge requires evaluation criteria")
            metrics = (
                [ExactMatch()]
                if evaluation_mode == "Exact match"
                else [LLMJudge(c) for c in criteria_list or []]
            )
            await JEDIOptimizer(
                graph, student, teacher, metrics, task_description=task_description
            ).optimize(examples)
        return cls(graph, student)

    async def predict(self, inputs: dict[str, Any]) -> dict[str, Any]:
        return await self.graph.run(inputs, self.student)

    def save(
        self,
        path: str | Path | None = None,
        *,
        graph_layout: dict[str, Any] | None = None,
    ) -> bytes:
        from luml_express._artifacts import save_artifact

        from .serialization import serialize

        return save_artifact(serialize(self.graph, self.student, graph_layout), path)
