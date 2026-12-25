import os
import sys
import tempfile
from collections.abc import Callable, Sequence
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast
from warnings import warn

from fnnx.extras.pydantic_models.manifest import (
    JSON,
    Var,
)
from langgraph.channels import BinaryOperatorAggregate
from langgraph.graph import add_messages
from langgraph.graph.state import CompiledStateGraph
from langgraph.pregel import Pregel
from pydantic import BaseModel, create_model
from typing_extensions import is_typeddict

from luml._constants import FNNX_PRODUCER_NAME
from luml.artifacts.model import ModelReference
from luml.integrations.langgraph.packaging._templates.mermaid import (
    create_mermaid_html,
)
from luml.utils.deps import add_local_modules, find_dependencies, has_dependency
from luml.utils.imports import (
    dyn_import,
    get_object_path,
    get_version,
)
from luml.utils.time import get_epoch

if TYPE_CHECKING:
    from fnnx.extras.builder import PyfuncBuilder


class _CommandSchema(BaseModel):
    resume: Any | None = None
    update: Any | None = None


class _InterruptSchema(BaseModel):
    id: str | None = None
    value: Any | None = None


def _build_schemas(graph: Pregel) -> tuple[dict, type[BaseModel]]:
    input_fields = {
        "graph_input": (graph.get_input_schema() | None, None),
        "command": (_CommandSchema | None, None),
        "config": (dict | None, None),
    }

    context_schema = graph.get_context_jsonschema()
    if context_schema is not None:
        input_fields["context"] = (context_schema, ...)

    input_schema = create_model(
        "InputModel", __base__=BaseModel, **input_fields
    )  # ty: ignore[no-matching-overload]

    output_schema = create_model(
        "OutputModel",
        __base__=BaseModel,
        result=(graph.get_output_schema(), ...),
        interrupts=(Sequence[_InterruptSchema] | None, None),
    )

    input_jsonschema = input_schema.model_json_schema()
    if isinstance(graph, CompiledStateGraph):
        graph_schema = input_jsonschema["properties"]["graph_input"]["anyOf"][0]
        while "$ref" in graph_schema:
            graph_schema = input_jsonschema["$defs"][
                graph_schema["$ref"].removeprefix("#/$defs/")
            ]
        if graph.builder.input_schema is graph.builder.state_schema and is_typeddict(
            graph.builder.state_schema
        ):
            # state updates may omit keys populated by the graph
            graph_schema.pop("required", None)
        configured_reducer = add_messages()  # ty: ignore[missing-argument]
        for name, channel in graph.channels.items():
            if not isinstance(channel, BinaryOperatorAggregate):
                continue
            reducer = (
                channel.operator.func
                if isinstance(channel.operator, partial)
                else channel.operator
            )
            if reducer is not add_messages and reducer is not getattr(
                configured_reducer, "func", None
            ):
                continue
            # the message reducer validates and converts all native message forms
            if name == "__root__" and "properties" not in graph_schema:
                graph_schema.clear()
            elif name in graph_schema.get("properties", {}):
                graph_schema["properties"][name] = {}

    return input_jsonschema, output_schema


def _schema_model(schema: dict) -> type[BaseModel]:
    # fnnx builders before 0.0.12 accept only a model class, not a schema dict
    class InputModel(BaseModel):
        @classmethod
        def model_json_schema(cls, *args: Any, **kwargs: Any) -> dict:  # noqa: ANN401
            return schema

    return InputModel


def _secret(name: str) -> Var:
    return Var(name=name, description="", tags=["dataforce.studio::runtime_secret:v1"])


def _add_dependencies(
    builder: "PyfuncBuilder",
    dependencies: list[str],
    extra_dependencies: list[str] | None,
    extra_code_modules: list[str] | Literal["auto"] | None,
    *,
    include_main: bool = False,
) -> None:
    pip_dependencies = dependencies + (extra_dependencies or [])
    if not has_dependency(pip_dependencies, "langgraph"):
        warn(
            "The runtime dependency list does not contain `langgraph`; the saved "
            "graph may fail to load. Add it with `extra_dependencies`.",
            stacklevel=2,
        )

    for dep in pip_dependencies:
        builder.add_runtime_dependency(dep)
    add_local_modules(builder, extra_code_modules, include_main=include_main)


def _add_io(builder: "PyfuncBuilder", graph: Pregel) -> None:
    input_schema, output_schema = _build_schemas(graph)
    builder.define_dtype("ext::input", _schema_model(input_schema))
    builder.define_dtype("ext::output", output_schema)
    builder.add_input(JSON(name="payload", content_type="JSON", dtype="ext::input"))
    builder.add_output(
        JSON(name="graph_output", content_type="JSON", dtype="ext::output")
    )


def _get_default_tags() -> list[str]:
    return [
        FNNX_PRODUCER_NAME + "::langgraph:v1",
        FNNX_PRODUCER_NAME + "::kind_llm:v1",
    ]


def save_langgraph(  # noqa: C901
    graph: Pregel | Callable[[], Pregel] | str,
    path: str | None = None,
    dependencies: Literal["default"] | Literal["all"] | list[str] = "default",
    extra_dependencies: list[str] | None = None,
    extra_code_modules: list[str] | Literal["auto"] | None = "auto",
    env_vars: list[str] | None = None,
    manifest_model_name: str | None = None,
    manifest_model_version: str | None = None,
    manifest_model_description: str | None = None,
    manifest_extra_producer_tags: list[str] | None = None,
) -> ModelReference:
    """
    Save LangGraph application to LUML format for deployment.

    Packages a LangGraph workflow with its dependencies, environment variables,
    and metadata for production deployment or model registry.

    Args:
        graph: LangGraph Pregel instance, callable returning Pregel,
            or import path string.
        path: Output file path. Auto-generated if not provided.
        dependencies: Dependency management strategy:
            - "default" or "all": Include dependencies of loaded packages
            - list: Custom dependency list
        extra_dependencies: Additional pip packages to include.
        extra_code_modules: Local code modules to bundle.
            - "auto": Auto-detect loaded local modules (default). The calling
              script is included only when a graph instance is restored from it.
              In that case, protect packaging code with an
              ``if __name__ == "__main__":`` guard, because the script is imported
              at runtime. Factories defined in the script are serialized by value.
            - list: Specific modules to include
            - None: Don't include local modules
        env_vars: List of environment variable names to mark as runtime secrets.
        manifest_model_name: Model name for metadata.
        manifest_model_version: Model version for metadata.
        manifest_model_description: Model description for metadata.
        manifest_extra_producer_tags: Additional tags for model metadata.

    Returns:
        ModelReference: Reference to the saved model package
        with embedded Mermaid diagram.

    Example:
    ```python
    from langgraph.graph import StateGraph
    from luml.integrations.langgraph.packaging import save_langgraph

    # Define your LangGraph
    def create_graph():
        workflow = StateGraph(...)
        # ... add nodes and edges
        return workflow.compile()

    graph = create_graph()

    # Save graph
    model_ref = save_langgraph(
        graph,
        path="my_agent.luml",
        env_vars=["OPENAI_API_KEY"],
        manifest_model_name="customer_support_agent",
        manifest_model_version="2.0.0"
    )
    ```
    """
    path = path or f"langgraph_model_{get_epoch()}.luml"

    if isinstance(dependencies, list):
        warn(
            "Overwriting the dependencies might lead to unexpected side-effects, "
            "consider providing `extra_dependencies` instead.",
            stacklevel=2,
        )
        if not has_dependency(dependencies, "fnnx"):
            warn(
                "The provided list of dependencies does not contain `fnnx`",
                stacklevel=2,
            )

    graph_creator_callable: Callable[[], Pregel] | None = None
    if isinstance(graph, str):
        graph = cast(Pregel | Callable[[], Pregel], dyn_import(graph))

    if not isinstance(graph, Pregel):
        if not callable(graph):
            raise TypeError(
                "Provided graph is not a Pregel instance or a callable returning one"
            )
        graph_creator_callable = graph
        graph = graph()
        if not isinstance(graph, Pregel):
            raise TypeError("Callable did not return a Pregel instance")

    if graph_creator_callable:
        import cloudpickle

        with tempfile.NamedTemporaryFile(
            "wb",
            delete=False,
        ) as tmp_file:
            cloudpickle.dump(graph_creator_callable, tmp_file)
            callable_path = tmp_file.name
    else:
        _, graph_path = get_object_path(graph)

    # Infer graph dependencies before fnnx's builder imports NumPy.
    if not isinstance(dependencies, list):
        dependencies, _ = find_dependencies()

    from fnnx.extras.builder import PyfuncBuilder

    from luml.integrations.langgraph.packaging._templates.pyfunc import LangGraphFunc

    builder = PyfuncBuilder(
        LangGraphFunc,
        model_name=manifest_model_name,
        model_description=manifest_model_description,
        model_version=manifest_model_version,
    )

    builder.set_producer_info(
        name=FNNX_PRODUCER_NAME,
        version=get_version("luml"),
        tags=_get_default_tags() + (manifest_extra_producer_tags or []),
    )

    if not graph_creator_callable:
        builder.set_extra_values({"graph_path": graph_path})
    else:
        builder.add_file(callable_path, target_path="graph_creator_callable.pkl")

    _add_io(builder, graph)
    graph_module = graph_path.split("::", 1)[0] if not graph_creator_callable else None
    main_file = getattr(sys.modules.get("__main__"), "__file__", None)
    include_main = bool(main_file and graph_module == Path(main_file).stem)
    _add_dependencies(
        builder,
        dependencies,
        extra_dependencies,
        extra_code_modules,
        include_main=include_main,
    )

    if env_vars is not None:
        for var_name in env_vars:
            builder.add_env_var(_secret(var_name))

    builder.save(path)

    if graph_creator_callable:
        os.remove(callable_path)

    modelref = ModelReference(path)

    mermaid_code = graph.get_graph(xray=True).draw_mermaid()

    model_card_html = create_mermaid_html(mermaid_code)
    modelref.add_model_card(model_card_html)

    return modelref
