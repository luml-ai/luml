from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Self

from .dataclasses import Example, Field
from .graph import Graph
from .llm import DEFAULT_CALL_BUDGET, AnthropicProvider, OpenAIProvider, training_budget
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
        call_budget: int = DEFAULT_CALL_BUDGET,
    ) -> Self:
        """Optimize a graph copy using columns named by its input and output fields.

        Pass None for data or use evaluation_mode="None" for zero-shot training.
        A single labeled row is used for teacher demonstrations. Search needs
        at least two rows to keep training and validation separate.
        The call budget covers both models, including proposals, judging and retries.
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

        if examples and evaluation_mode == "LLM-as-a-judge":
            if (
                not isinstance(criteria_list, list)
                or not criteria_list
                or any(not isinstance(c, str) or not c.strip() for c in criteria_list)
            ):
                raise ValueError("LLM-as-a-judge requires evaluation criteria")
            metrics = [LLMJudge(c) for c in criteria_list]
        else:
            metrics = [ExactMatch()]
        graph = deepcopy(graph)
        if len(examples) < 2:
            with training_budget(student, teacher, call_budget):
                await ZeroShotOptimizer(graph, teacher, task_description).optimize(
                    examples
                )
                if examples:
                    await RandomFewShotOptimizer(
                        graph,
                        max_training_examples=1,
                        max_examples_per_node=8,
                        llm=teacher,
                        metrics=metrics,
                    ).optimize(examples)
        else:
            await JEDIOptimizer(
                graph,
                student,
                teacher,
                metrics,
                task_description=task_description,
                call_budget=call_budget,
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
