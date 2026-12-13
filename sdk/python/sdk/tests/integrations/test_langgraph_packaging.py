import subprocess
import sys
from pathlib import Path
from typing import TypedDict

import pytest
from fnnx.runtime import Runtime
from langgraph.graph import StateGraph
from langgraph.pregel import Pregel

from luml.integrations.langgraph import save_langgraph
from tests.conftest import LocalProject
from tests.integrations._utils import _bundled


class _State(TypedDict):
    value: int


def _increment(state: _State) -> _State:
    return {"value": state["value"] + 1}


def _build_graph() -> Pregel:
    builder = StateGraph(_State)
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


@pytest.mark.xfail(
    strict=True,
    reason="fnnx 0.1.0 imports numpy with the pyfunc builder (LM-1198)",
)
def test_importing_the_integration_loads_no_heavy_packages(tmp_path: Path) -> None:
    # the pip dependencies are read from sys.modules, so imports end up in env.json
    code = (
        "import sys\n"
        "import luml.integrations.langgraph.packaging\n"
        "heavy = ('numpy', 'pandas', 'scipy', 'pyarrow')\n"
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
