import asyncio
import sys
from uuid import uuid4

import pytest

import test_runner
from luml_runner_protocol import Control
from test_runner import REPO, START, TEXTS, Agent

agent = test_runner.agent
logs = test_runner.logs


@pytest.mark.parametrize("harness", ["claude", "codex", "opencode"])
async def test_stop_keeps_output_already_delivered_to_the_shell_tool(
    agent: Agent, logs: list[str], monkeypatch: pytest.MonkeyPatch, harness: str
) -> None:
    agent.queue.harness.name = harness
    agent.queue.harness.secrets["PRIVATE"] = "synthetic-hidden-value"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    binary = agent.path.parent / harness
    binary.write_text(f"""#!{sys.executable}
import subprocess
from pathlib import Path

session = Path.home().parent
(session / "prompted").touch()
shell = session / "shell"
command = 'for i in {{1..12}}; do echo "epoch $i $PRIVATE"; done; read -r line'
with subprocess.Popen(
    [shell, command], stdin=subprocess.PIPE, stdout=subprocess.PIPE
) as job:
    for _ in range(12):
        assert job.stdout.readline().endswith(b" [REDACTED:PRIVATE]\\n")
    Path("printed").touch()
    job.wait()
""")
    binary.chmod(0o700)
    monkeypatch.setenv("PATH", str(binary.parent))
    run = uuid4()
    message = START.model_copy(update={"harness": harness, "texts": TEXTS})
    async with asyncio.timeout(12), asyncio.TaskGroup() as tasks:
        work = tasks.create_task(agent.send(message, run))
        await agent.next("started")
        while not (agent.registry.path(REPO.key) / "printed").exists():
            assert not work.done(), logs
            await asyncio.sleep(0.01)
        await agent.send(Control(action="stop", session_id=run))
        assert (await agent.next("ended"))["status"] == "stopped"
    assert "synthetic-hidden-value" not in logs[-1]
    assert [line for line in logs[-1].splitlines() if line.startswith("epoch ")] == [
        f"epoch {i} [REDACTED:PRIVATE]" for i in range(1, 13)
    ]
