import io
import json
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path
from textwrap import indent
from typing import TypedDict

import pytest
from fnnx.extras.builder import PyfuncBuilder
from fnnx.runtime import Runtime
from langgraph.graph import StateGraph
from langgraph.pregel import Pregel

from luml.integrations.langgraph import save_langgraph
from tests.conftest import LocalProject
from tests.integrations import _langgraph_fixtures
from tests.integrations._utils import _bundled, _run


class _State(TypedDict):
    value: int


def _increment(state: _State) -> _State:
    return {"value": state["value"] + 1}


def _build_graph() -> Pregel:
    # ty cannot match TypedDict's key metadata to LangGraph's state protocol.
    builder = StateGraph(_State)  # ty: ignore[invalid-argument-type]
    builder.add_node("increment", _increment)
    builder.set_entry_point("increment")
    builder.set_finish_point("increment")
    return builder.compile()


def test_manifest_tags(tmp_path: Path) -> None:
    path = str(tmp_path / "graph.luml")
    reference = save_langgraph(
        _build_graph,
        path=path,
        dependencies=["fnnx>=0.0.11"],
        extra_code_modules=None,
    )

    tags = reference.get_manifest()["producer_tags"]
    assert "luml.ai::kind_llm:v1" in tags
    assert not any(
        tag.startswith(("luml.ai::tabular_monitoring:", "luml.ai::llm_monitoring:"))
        for tag in tags
    )


@pytest.mark.parametrize("requirements", [[], ["fnnx>=0.0.11"]])
def test_save_warns_when_langgraph_is_not_declared(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    requirements: list[str],
) -> None:
    monkeypatch.setattr(
        "luml.integrations.langgraph.packaging.find_dependencies",
        lambda: (requirements, []),
    )

    with pytest.warns(UserWarning, match="does not contain `langgraph`"):
        save_langgraph(
            _build_graph,
            path=str(tmp_path / "graph.luml"),
            extra_code_modules=None,
        )


def test_save_warns_when_dependency_discovery_is_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("luml.utils.deps.distributions", lambda: [])

    with pytest.warns(UserWarning, match="No runtime dependencies"):
        save_langgraph(
            _build_graph,
            path=str(tmp_path / "graph.luml"),
            extra_code_modules=None,
        )


def test_saved_graph_card_supports_app_and_system_themes(tmp_path: Path) -> None:
    reference = save_langgraph(
        _build_graph,
        path=str(tmp_path / "graph.luml"),
        extra_code_modules=None,
    )
    (card,) = (
        name for name in reference.list_files() if name.endswith("model_card.zip")
    )
    with zipfile.ZipFile(io.BytesIO(reference.extract_file(card))) as archive:
        html = archive.read("index.html").decode()

    assert "increment" in html
    assert 'data-luml-theme="auto"' in html
    assert "prefers-color-scheme: dark" in html
    assert "luml:theme" in html
    assert "fill: var(--card-" in html
    assert "stroke: var(--card-" in html


_NODES = "def increment(state):\n    return {'value': state['value'] + 1}\n"
_GRAPH = (
    "from typing import TypedDict\n"
    "from langgraph.graph import StateGraph\n"
    "from {nodes} import increment\n"
    "class State(TypedDict):\n"
    "    value: int\n"
    "builder = StateGraph(State)\n"
    "builder.add_node('increment', increment)\n"
    "builder.set_entry_point('increment')\n"
    "builder.set_finish_point('increment')\n"
    "graph = builder.compile()\n"
)


def _invoke(path: str) -> dict:
    payload = {"graph_input": {"value": 1}}
    return Runtime(path).compute({"payload": payload}, dynamic_attributes={})


def test_graph_object_from_local_package(local_project: LocalProject) -> None:
    local_project.write(
        {
            "graphs/__init__.py": "",
            "graphs/nodes.py": _NODES,
            "graphs/agent.py": _GRAPH.format(nodes="graphs.nodes"),
        }
    )
    agent = local_project.load("graphs.agent")
    path = str(local_project.root.parent / "graph.luml")

    reference = save_langgraph(agent.graph, path=path)
    local_project.remove()

    assert reference.get_manifest()["producer_tags"][0] == "luml.ai::langgraph:v1"
    assert _bundled(path) == {
        "graphs",
        "graphs/__init__.py",
        "graphs/agent.py",
        "graphs/nodes.py",
    }
    assert _invoke(path)["graph_output"]["result"] == {"value": 2}


def test_graph_object_from_script_in_subfolder(local_project: LocalProject) -> None:
    local_project.write(
        {
            "agent_nodes/__init__.py": _NODES,
            "scripts/run_agent.py": _GRAPH.format(nodes="agent_nodes"),
        }
    )
    local_project.monkeypatch.syspath_prepend(str(local_project.root))
    script = local_project.run_as_main("scripts/run_agent.py")
    path = str(local_project.root.parent / "graph.luml")

    save_langgraph(script.graph, path=path)
    local_project.remove()

    assert _bundled(path) == {"agent_nodes", "agent_nodes/__init__.py", "run_agent.py"}
    assert _invoke(path)["graph_output"]["result"] == {"value": 2}


def test_importing_the_integration_loads_no_heavy_packages(tmp_path: Path) -> None:
    # the pip dependencies are read from sys.modules, so imports end up in env.json;
    # numpy is not checked: fnnx imports it with the pyfunc builder
    code = (
        "import sys\n"
        "import luml.integrations.langgraph.packaging\n"
        "heavy = ('pandas', 'scipy', 'pyarrow')\n"
        "print(sorted(name for name in heavy if name in sys.modules))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "[]"


@pytest.mark.parametrize("kind", ["instance", "factory", "import_path"])
def test_partial_state_in_fresh_environment(
    kind: str, local_project: LocalProject, tmp_path: Path
) -> None:
    local_project.write({"agent.py": Path(_langgraph_fixtures.__file__).read_text()})
    agent = local_project.load("agent")
    source = {
        "instance": agent.graph,
        "factory": agent.build_graph,
        "import_path": "agent::graph",
    }[kind]
    path = str(tmp_path / "agent.luml")
    save_langgraph(
        source,
        path=path,
        dependencies=["fnnx>=0.0.11", "langgraph>=1.0.7", "cloudpickle>=3.1.2"],
    )
    expected = agent.graph.invoke({"question": "hello"})
    local_project.remove()

    assert (
        _run(path, {"payload": {"graph_input": {"question": "hello"}}})["graph_output"][
            "result"
        ]
        == expected
    )


@pytest.mark.parametrize(("message_key", "role"), [("role", "user"), ("type", "human")])
@pytest.mark.parametrize(
    "factory",
    ["build_chat_graph", "build_formatted_chat_graph", "build_root_chat_graph"],
)
def test_chat_messages_in_fresh_environment(
    message_key: str,
    role: str,
    factory: str,
    local_project: LocalProject,
    tmp_path: Path,
) -> None:
    local_project.write({"agent.py": Path(_langgraph_fixtures.__file__).read_text()})
    agent = local_project.load("agent")
    path = str(tmp_path / "chat.luml")
    save_langgraph(
        getattr(agent, factory),
        path=path,
        dependencies=["fnnx>=0.0.11", "langgraph>=1.0.7", "cloudpickle>=3.1.2"],
    )
    local_project.remove()

    messages = [{message_key: role, "content": "ping"}]
    graph_input = (
        messages if factory == "build_root_chat_graph" else {"messages": messages}
    )
    result = _run(
        path,
        {"payload": {"graph_input": graph_input}},
    )["graph_output"]["result"]
    output_messages = (
        result if factory == "build_root_chat_graph" else result["messages"]
    )
    assert [(m["type"], m["content"]) for m in output_messages] == [
        ("human", "ping"),
        ("ai", "pong"),
    ]


def test_explicit_input_schema_retains_required_keys(
    local_project: LocalProject, tmp_path: Path
) -> None:
    local_project.write({"agent.py": Path(_langgraph_fixtures.__file__).read_text()})
    agent = local_project.load("agent")
    path = str(tmp_path / "explicit.luml")
    save_langgraph(agent.build_explicit_graph, path=path)
    local_project.remove()

    assert _run(path, {"payload": {"graph_input": {"question": "hello"}}})[
        "graph_output"
    ]["result"] == {"question": "hello", "answer": "HELLO"}
    with pytest.raises(RuntimeError, match="does not match"):
        _run(path, {"payload": {"graph_input": {}}})


def test_unneeded_calling_script_is_not_bundled(local_project: LocalProject) -> None:
    local_project.write(
        {
            "agent.py": _GRAPH.format(nodes="agent_nodes"),
            "agent_nodes.py": _NODES,
            "package_agent.py": (
                "from agent import graph\n"
                "if __name__ == '__main__':\n"
                "    from luml.integrations.langgraph import save_langgraph\n"
                "    save_langgraph(graph, path='packaged.luml')\n"
            ),
        }
    )
    local_project.run_as_main("package_agent.py")
    path = str(local_project.root / "packaged.luml")
    assert "package_agent.py" not in _bundled(path)


@pytest.mark.parametrize("kind", ["instance", "factory"])
def test_graph_defined_in_calling_script(
    kind: str, local_project: LocalProject
) -> None:
    local_project.write(
        {
            "agent_nodes.py": _NODES,
            "package_agent.py": "def create_graph():\n"
            + indent(_GRAPH.format(nodes="agent_nodes"), "    ")
            + "    return graph\n"
            + "graph = create_graph()\n"
            + "if __name__ == '__main__':\n"
            + "    from luml.integrations.langgraph import save_langgraph\n"
            + "    save_langgraph("
            + ("graph" if kind == "instance" else "create_graph")
            + ", path='../packaged.luml')\n",
        }
    )
    local_project.run_as_main("package_agent.py")
    path = str(local_project.root.parent / "packaged.luml")
    assert ("package_agent.py" in _bundled(path)) == (kind == "instance")
    local_project.remove()

    assert _run(path, {"payload": {"graph_input": {"value": 1}}})["graph_output"][
        "result"
    ] == {"value": 2}


@pytest.mark.parametrize(
    ("payload", "error"),
    [
        ({"graph_input": {"question": 123}}, "does not match"),
        (
            {"graph_input": {"question": "hello"}, "command": {"update": {}}},
            "Provide either command or graph_input",
        ),
    ],
)
def test_invalid_inputs_are_rejected(payload: dict, error: str, tmp_path: Path) -> None:
    path = str(tmp_path / "agent.luml")
    save_langgraph(
        _langgraph_fixtures.build_graph,
        path=path,
        dependencies=["fnnx>=0.0.11"],
        extra_code_modules=None,
    )
    with pytest.raises(ValueError, match=error):
        Runtime(path).compute({"payload": payload}, dynamic_attributes={})


@pytest.mark.parametrize(
    "factory",
    ["build_chat_graph", "build_formatted_chat_graph", "build_root_chat_graph"],
)
def test_invalid_messages_are_rejected(factory: str, tmp_path: Path) -> None:
    path = str(tmp_path / "chat.luml")
    save_langgraph(
        getattr(_langgraph_fixtures, factory),
        path=path,
        dependencies=["fnnx>=0.0.11"],
        extra_code_modules=None,
    )
    messages = [{"invalid": "ping"}]
    graph_input = (
        messages if factory == "build_root_chat_graph" else {"messages": messages}
    )
    with pytest.raises(ValueError, match="role.*content"):
        Runtime(path).compute(
            {"payload": {"graph_input": graph_input}},
            dynamic_attributes={},
        )


def test_builder_without_schema_dict_support(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def define_dtype(self: PyfuncBuilder, name: str, dtype: type) -> None:
        # fnnx 0.0.8 to 0.0.11 accept only a model class
        self._extra_dtypes[name] = dtype.model_json_schema()

    monkeypatch.setattr(PyfuncBuilder, "define_dtype", define_dtype)
    path = str(tmp_path / "chat.luml")
    save_langgraph(
        _langgraph_fixtures.build_chat_graph,
        path=path,
        dependencies=["fnnx>=0.0.8"],
        extra_code_modules=None,
    )
    result = Runtime(path).compute(
        {
            "payload": {
                "graph_input": {"messages": [{"role": "user", "content": "ping"}]}
            }
        },
        dynamic_attributes={},
    )["graph_output"]["result"]
    assert [(m["type"], m["content"]) for m in result["messages"]] == [
        ("human", "ping"),
        ("ai", "pong"),
    ]


def test_graph_records_dependencies_for_a_fresh_environment(
    local_project: LocalProject,
) -> None:
    path = str(local_project.root.parent / "graph.luml")
    local_project.write(
        {
            "nodes.py": _NODES,
            "build_graph.py": (
                _GRAPH.format(nodes="nodes") + "def build():\n    return graph\n"
            ),
            "save_graph.py": (
                "from build_graph import build\n"
                "from luml.integrations.langgraph import save_langgraph\n"
                "import luml.utils.deps\n"
                "if __name__ == '__main__':\n"
                "    luml.utils.deps._site_packages = set\n"
                f"    save_langgraph(build, path={path!r}, "
                "extra_code_modules=['build_graph.py', 'nodes.py'])\n"
            ),
        }
    )
    subprocess.run(
        [sys.executable, "save_graph.py"],
        cwd=local_project.root,
        capture_output=True,
        text=True,
        check=True,
    )
    local_project.remove()
    with tarfile.open(path) as archive:
        environment = archive.extractfile("env.json")
        assert environment is not None
        requirements = json.load(environment)["python3::conda_pip"]["dependencies"]
    assert any(dep["package"].startswith("langgraph==") for dep in requirements)

    result = _run(path, {"payload": {"graph_input": {"value": 1}}})

    assert result["graph_output"]["result"] == {"value": 2}
