from collections.abc import Sequence

from luml_express.prompt_optimization.dataclasses import Example
from luml_express.prompt_optimization.graph import Graph
from luml_express.prompt_optimization.llm import LLM, InvalidLLMResponseError, gather
from luml_express.prompt_optimization.optimizers._eval import BaseMetric
from luml_express.prompt_optimization.trace import Trace


async def run_examples(
    graph: Graph,
    examples: list[Example],
    llm: LLM,
    trace: Trace,
    metrics: Sequence[BaseMetric],
) -> int:
    async def run_example(example: Example) -> Trace | None:
        row_trace = Trace()
        try:
            prediction = await graph.run(example.input, llm, row_trace)
            for metric in metrics:
                score = await metric.score([prediction], [example.output], llm=llm)
                if score < metric.passing_score:
                    return Trace()
        except InvalidLLMResponseError:
            return None
        return row_trace

    results = await gather(*(run_example(example) for example in examples))
    for result in results:
        if result is not None:
            for key, rows in result._examples.items():
                trace._examples.setdefault(key, []).extend(rows)
    return sum(result is not None for result in results)
