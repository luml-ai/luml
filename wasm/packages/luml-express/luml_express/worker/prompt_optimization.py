import asyncio
from typing import Any

import pandas as pd

from luml_express.prompt_optimization import (
    AnthropicProvider,
    Field,
    Gate,
    Graph,
    InputNode,
    OpenAIProvider,
    OutputNode,
    Processor,
    PromptOptimizationModel,
)
from luml_express.prompt_optimization.llm import InvalidLLMResponseError, init_llm
from luml_express.prompt_optimization.nodes._base import BaseNode
from luml_express.worker.store import Store
from luml_express.worker.utils import success


def _provider(provider: dict[str, Any]) -> OpenAIProvider | AnthropicProvider:
    settings = provider["providerSettings"]
    return init_llm(
        provider["providerId"].lower(),
        provider["modelId"],
        api_key=settings.get("apiKey", ""),
        api_format=settings.get("apiFormat"),
        base_url=settings.get("apiBase"),
    )


def _graph(layout: dict[str, Any]) -> Graph:
    graph = Graph()
    fields: dict[tuple[str, str], str] = {}
    for item in layout["nodes"]:
        name, data = item["id"], item["data"]
        groups: dict[str, list[Field]] = {"input": [], "output": [], "condition": []}
        for field in data["fields"]:
            key = name, field["id"]
            if key in fields:
                raise ValueError(f"Duplicate field ID on node {name}")
            fields[key] = field["value"]
            groups[field["variant"]].append(
                Field(
                    field["value"],
                    field.get("type") or "string",
                    field.get("variadic", False),
                )
            )

        node: BaseNode
        match data["type"].lower():
            case "input":
                node = InputNode(groups["input"])
            case "output":
                node = OutputNode(groups["output"])
            case "processor":
                node = Processor(groups["input"], groups["output"])
            case "gate":
                if len(groups["output"]) != 1:
                    raise ValueError(
                        f"Gate node {name} must have exactly one classification field"
                    )
                node = Gate(groups["output"][0], [f.name for f in groups["condition"]])
            case _:
                raise ValueError(f"Unknown node type: {data['type']}")
        node.hint = data.get("hint")
        graph.add_node(node, name)

    for edge in layout["edges"]:
        source, target = edge["sourceNode"], edge["targetNode"]
        graph.connect(
            graph.nodes[source],
            fields[source, edge["sourceField"]],
            graph.nodes[target],
            fields[target, edge["targetField"]],
        )
    return graph


async def prompt_optimization_train(task_spec: dict[str, Any]) -> dict[str, Any]:
    settings = task_spec["settings"]
    layout = task_spec["data"]
    model = await PromptOptimizationModel.fit(
        pd.DataFrame(task_spec["trainingData"]),
        _graph(layout),
        student=_provider(settings["student"]),
        teacher=_provider(settings["teacher"]),
        task_description=settings["taskDescription"],
        evaluation_mode=settings["evaluationMode"],
        criteria_list=settings["criteriaList"],
    )
    artifact = model.save(graph_layout=layout)
    return success(model_id=Store.save(model), model=artifact)


async def prompt_optimization_predict(
    model_id: str, data: dict[str, list[Any]]
) -> dict[str, Any]:
    model = Store.get(model_id)
    if not isinstance(model, PromptOptimizationModel):
        raise ValueError(f"Model {model_id} is not a prompt optimization model")

    async def predict_row(
        inputs: dict[str, Any],
    ) -> dict[str, Any] | InvalidLLMResponseError:
        try:
            return await model.predict(inputs)
        except InvalidLLMResponseError as error:
            return error

    rows = [
        dict(zip(data, values, strict=True))
        for values in zip(*data.values(), strict=True)
    ]
    tasks = [asyncio.create_task(predict_row(row)) for row in rows]
    try:
        results = await asyncio.gather(*tasks)
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise

    failures = [r for r in results if isinstance(r, InvalidLLMResponseError)]
    if failures and len(failures) == len(results):
        raise failures[0]
    if failures:
        return success(
            predictions=[
                None if isinstance(r, InvalidLLMResponseError) else r for r in results
            ],
            prediction_errors=[
                str(r) if isinstance(r, InvalidLLMResponseError) else None
                for r in results
            ],
        )
    return success(predictions=results)
