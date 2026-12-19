import json
from importlib.metadata import version
from typing import Any

from fnnx.extras.builder import PyfuncBuilder
from fnnx.extras.pydantic_models.manifest import JSON, Var
from fnnx.extras.pydantic_models.meta import MetaEntry

from luml_express._artifacts import build_artifact

from ._card import graph_card
from ._pyfunc import GraphPyFunc
from .dataclasses import Field
from .graph import Graph
from .llm import AnthropicProvider, OpenAIProvider
from .nodes.gate import Gate
from .nodes.io import InputNode, OutputNode
from .nodes.processor import Processor

_PRODUCER = "dataforce.studio/prompt-fusion"
_VERSION = version("luml-express")
_CARD_FIELD_TYPES = {"str": "string", "int": "integer"}


def _graph_layout(graph: Graph) -> dict[str, Any]:
    nodes = []
    handles = {}
    for index, (name, node) in enumerate(graph.nodes.items()):
        if isinstance(node, InputNode):
            kind, groups = "input", {"input": node._fields}
        elif isinstance(node, OutputNode):
            kind, groups = "output", {"output": node._fields}
        elif isinstance(node, Processor):
            kind, groups = "processor", {"input": node._inputs, "output": node._outputs}
        elif isinstance(node, Gate):
            kind, groups = (
                "gate",
                {
                    "output": [node.classification_field],
                    "condition": [
                        Field(label, "string") for label in node.output_classes
                    ],
                },
            )
        else:
            raise ValueError(f"Unsupported node: {type(node).__name__}")

        fields = []
        for variant, group in groups.items():
            source = (
                kind == "input"
                or (kind == "processor" and variant == "output")
                or variant == "condition"
            )
            for field in group:
                handle = f"{index}-{len(fields)}"
                handles[name, field.name, source] = handle
                fields.append(
                    {
                        "id": handle,
                        "value": field.name,
                        "variant": variant,
                        "type": _CARD_FIELD_TYPES.get(field.type, field.type),
                        "variadic": field.is_variadic,
                    }
                )
        nodes.append(
            {
                "id": name,
                "position": {"x": 50 + 280 * index, "y": 100},
                "data": {
                    "type": kind,
                    "label": kind.title(),
                    "hint": node.hint,
                    "fields": fields,
                },
            }
        )
    edges = []
    for index, edge in enumerate(graph._edges):
        source_node = edge.lhs_node._injected_node_name
        target_node = edge.rhs_node._injected_node_name
        edges.append(
            {
                "id": str(index),
                "sourceNode": source_node,
                "sourceField": handles[source_node, edge.lhs_field_name, True],
                "targetNode": target_node,
                "targetField": handles[target_node, edge.rhs_field_name, False],
            }
        )
    return {"nodes": nodes, "edges": edges}


def serialize(
    graph: Graph,
    student: OpenAIProvider | AnthropicProvider,
    graph_layout: dict[str, Any] | None,
) -> bytes:
    if graph.input_node is None or graph.output_node is None:
        raise ValueError("Graph requires an input node and an output node")
    layout = graph_layout if graph_layout is not None else _graph_layout(graph)
    entry = MetaEntry(
        id="prompt_optimization_fe_graph_def",
        producer=_PRODUCER,
        producer_version=_VERSION,
        producer_tags=[f"{_PRODUCER}::graph_fe_def:v1"],
        provider=student.provider_name,
        model=student.model,
        payload=layout,
    )
    builder = PyfuncBuilder(
        pyfunc=GraphPyFunc,
        create_meta_callback=lambda f: f.create_file(
            "meta.json", json.dumps([entry.model_dump(exclude_none=True)])
        ),
    )
    builder.define_dtype("ext::in", graph.input_node._schema.model_json_schema())
    builder.define_dtype("ext::out", graph.output_node._schema.model_json_schema())
    builder.add_input(JSON(name="in", content_type="JSON", dtype="ext::in"))
    builder.add_output(JSON(name="out", content_type="JSON", dtype="ext::out"))
    builder.set_extra_values(
        {
            "graph": graph.to_dict(),
            "provider": student.provider_name,
            "api_format": student.api_format,
            "model": student.model,
            "base_url": student.base_url,
        }
    )

    builder.add_dynamic_attribute(
        Var(
            name="api_key",
            description="API key for the provider",
            default_value="" if student.provider_name == "custom" else None,
            tags=[
                f"{_PRODUCER}::provider_api_key:v1",
                "dataforce.studio::runtime_secret:v1",
            ],
        )
    )
    if student.provider_name == "custom":
        builder.add_env_var(
            Var(
                name="LUML_LLM_BASE_URL",
                description="Base URL for the Custom provider",
                default_value=student.base_url,
            )
        )
    builder.set_producer_info(
        name="app.dataforce.studio/prompt-fusion",
        version=_VERSION,
        tags=["dataforce.studio::prompt_optimization:v1"],
    )
    builder.add_fnnx_runtime_dependency()
    builder.add_runtime_dependency(f"luml-express[prompt-opt]=={_VERSION}")
    return build_artifact(builder, graph_card(layout))
