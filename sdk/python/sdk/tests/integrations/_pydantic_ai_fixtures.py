import importlib.util
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest


@pytest.fixture
def pydantic_ai_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[ModuleType]:
    monkeypatch.chdir(tmp_path)
    monkeypatch.syspath_prepend(str(tmp_path))
    (tmp_path / "agent_types.py").write_text(
        "from pydantic import BaseModel\n"
        "class Answer(BaseModel):\n"
        "    value: int\n"
        "class Dependencies:\n"
        "    def __init__(self, value):\n"
        "        self.value = value\n"
    )
    script = tmp_path / "agent_script.py"
    script.write_text(
        "from pydantic_ai import Agent, RunContext\n"
        "from pydantic_ai.models.test import TestModel\n"
        "from agent_types import Answer, Dependencies\n"
        "def make_agent():\n"
        "    agent = Agent(TestModel(custom_output_args={'value': 7}), "
        "output_type=Answer)\n"
        "    @agent.tool_plain\n"
        "    def double(value: int) -> int:\n"
        "        return value * 2\n"
        "    return agent\n"
        "agent = make_agent()\n"
        "def make_with_deps():\n"
        "    agent = Agent(TestModel(custom_output_args={'value': 9}), "
        "output_type=Answer, deps_type=Dependencies)\n"
        "    @agent.tool\n"
        "    def read_value(ctx: RunContext[Dependencies]) -> int:\n"
        "        return ctx.deps.value\n"
        "    return agent, Dependencies(9)\n"
    )
    spec = importlib.util.spec_from_file_location("agent_script", script)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    try:
        yield module
    finally:
        sys.modules.pop("agent_script", None)
        sys.modules.pop("agent_types", None)
