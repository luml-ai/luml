import json
from abc import ABC, abstractmethod
from typing import Any

from luml_express.prompt_optimization.dataclasses import Field, JsonModel
from luml_express.prompt_optimization.llm import LLM, gather, generate_validated

METRIC_MODEL = JsonModel([Field("score", "integer", allowed_values=[1, 2, 3, 4, 5])])

METRIC_PROMPT_TEMPLATE = """
You are evaluating the performance of an AI system based on a given prediction and true value.
You task is to score the prediction on a scale from 1 to 5, where 1 is the worst and 5 is the best.
The quality of the prediction is determined by the following user-defined criterion: ```{criterion}```
The prediction and the true value are represented as JSON objects.
Prediction: {prediction}
True value: {true_value}
Your answer should be a JSON object with a single field "score" containing the score from 1 to 5 (integer).
"""


class BaseMetric(ABC):
    passing_score: float = 1.0

    @abstractmethod
    async def score(
        self,
        predictions: list[dict[str, Any]],
        targets: list[dict[str, Any]],
        *,
        llm: LLM,
    ) -> float:
        pass


class ExactMatch(BaseMetric):
    async def score(
        self,
        predictions: list[dict[str, Any]],
        targets: list[dict[str, Any]],
        **kwargs: Any,
    ) -> float:
        if len(predictions) != len(targets):
            raise ValueError("Prediction and target lists must have the same length.")

        exact_matches = [
            1 if pred == tgt else 0
            for pred, tgt in zip(predictions, targets, strict=True)
        ]
        return sum(exact_matches) / len(exact_matches)


class LLMJudge(BaseMetric):
    passing_score: float = 4.0

    def __init__(self, criterion: str) -> None:
        self.criterion = criterion

    async def score(
        self,
        predictions: list[dict[str, Any]],
        targets: list[dict[str, Any]],
        llm: LLM,
        **kwargs: Any,
    ) -> float:
        if len(predictions) != len(targets):
            raise ValueError("Prediction and target lists must have the same length.")

        async def get_score(pred: dict[str, Any], tgt: dict[str, Any]) -> int:
            template = METRIC_PROMPT_TEMPLATE.format(
                criterion=self.criterion,
                prediction=json.dumps(pred),
                true_value=json.dumps(tgt),
            )
            messages = [{"role": "user", "content": template}]
            _, result = await generate_validated(llm, messages, METRIC_MODEL)
            return result["score"]

        scores = await gather(
            *[
                get_score(pred, tgt)
                for pred, tgt in zip(predictions, targets, strict=True)
            ]
        )

        return sum(scores) / len(scores)
