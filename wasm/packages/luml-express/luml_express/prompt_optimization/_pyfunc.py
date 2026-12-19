from typing import Any

from fnnx.variants.pyfunc import AsyncPyFunc

from luml_express.prompt_optimization.graph import Graph
from luml_express.prompt_optimization.llm import init_llm


class GraphPyFunc(AsyncPyFunc):
    graph: Graph

    def warmup(self) -> None:
        graph = self.fnnx_context.get_value("graph")
        if not isinstance(graph, dict):
            raise ValueError("Graph spec must be a dictionary")
        self.graph = Graph.from_dict(graph)

    async def compute_async(
        self, inputs: dict[str, Any], dynamic_attributes: dict[str, str]
    ) -> dict[str, Any]:
        config = self.fnnx_context
        student = init_llm(
            config.get_value("api_format"),
            config.get_value("model"),
            api_key=dynamic_attributes.get("api_key", ""),
            base_url=dynamic_attributes.get("base_url") or config.get_value("base_url"),
        )
        return {"out": await self.graph.run(inputs["in"], student)}
