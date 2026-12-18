import json
import os
import uuid
from importlib import metadata as importlib_metadata
from typing import Any

from fnnx.extras.builder import File, PyfuncBuilder, PyFuncSpec
from fnnx.extras.pydantic_models.manifest import JSON, Var
from fnnx.extras.pydantic_models.meta import MetaEntry
from promptopt import __version__ as promptopt_version
from promptopt.graph import Graph

from dfs_webworker.prompt_optimization.jsdata import EvaluationModes

cdir = os.path.dirname(__file__)

spec = PyFuncSpec(
    filepath=os.path.join(cdir, "__fnnx_autogen_content.py"), class_name="GraphPyFunc"
)

PRODUCER = "dataforce.studio/prompt-fusion"


class PromptOptMetaEntry(MetaEntry):
    provider: str
    model: str


def _add_openai_dynattrs(builder: PyfuncBuilder) -> None:
    builder.add_dynamic_attribute(
        Var(
            name="api_key",
            description="API key for the provider",
            tags=[
                f"{PRODUCER}::provider_api_key:v1",
                "dataforce.studio::runtime_secret:v1",
            ],
        )
    )


def _add_ollama_dynattrs(builder: PyfuncBuilder) -> None:
    builder.add_dynamic_attribute(
        Var(
            name="base_url",
            description="Base url for the provider",
            tags=[
                f"{PRODUCER}::provider_base_url:v1",
                "dataforce.studio::runtime_secret:v1",
            ],
        )
    )


def _create_meta_callback(
    f: File, fe_graph_def: dict[str, Any], provider: str, model: str
) -> None:
    entry = PromptOptMetaEntry(
        id="prompt_optimization_fe_graph_def",
        producer=PRODUCER,
        producer_version=promptopt_version,
        producer_tags=[f"{PRODUCER}::graph_fe_def:v1"],
        provider=provider,
        model=model,
        payload=fe_graph_def,
    )

    f.create_file("meta.json", json.dumps([entry.model_dump(exclude_none=True)]))


def serialize(
    graph: Graph,
    provider: str,
    model: str,
    fe_graph_def: dict[str, Any],
    dataset_size: int = 0,
    evaluation_mode: EvaluationModes = EvaluationModes.none_,
) -> bytes:
    builder = PyfuncBuilder(
        pyfunc=spec,
        create_meta_callback=lambda f: _create_meta_callback(
            f, fe_graph_def, provider, model
        ),
    )

    if graph.input_node is None:
        raise ValueError("Graph has no input node")
    if graph.output_node is None:
        raise ValueError("Graph has no output node")

    builder.define_dtype("ext::in", graph.input_node._schema.model_json_schema())
    builder.define_dtype("ext::out", graph.output_node._schema.model_json_schema())
    builder.add_input(JSON(name="in", content_type="JSON", dtype="ext::in"))
    builder.add_output(JSON(name="out", content_type="JSON", dtype="ext::out"))

    builder.set_extra_values(
        {"graph": graph.to_dict(), "model_id": model, "provider": provider}
    )

    if provider == "openai":
        _add_openai_dynattrs(builder)
    elif provider == "ollama":
        _add_ollama_dynattrs(builder)

    builder.set_producer_info(
        name="app.dataforce.studio/prompt-fusion",
        version=promptopt_version,
        tags=["dataforce.studio::prompt_optimization:v1"],
    )

    builder.add_fnnx_runtime_dependency(core=True)
    builder.add_runtime_dependency(f"httpx2=={importlib_metadata.version('httpx2')}")

    tmpname = f"dfs-tmp-{uuid.uuid4()}.pyfnx"
    builder.save(tmpname)
    with open(tmpname, "rb") as f:
        content = f.read()
    os.remove(tmpname)
    return content
