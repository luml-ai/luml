import asyncio
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import httpx2
import pytest

import test_docker
import test_runner
import test_session_images
from claude_api import Reply, messages
from luml_runner_protocol import Control, Probe, Resume, Steer
from luml_session_runner import opencode, runner
from luml_session_runner.redaction import Redactor
from test_runner import REPO, START, TEXTS, Agent, Event

agent = test_runner.agent
logs = test_runner.logs
engine = test_docker.engine
images = test_session_images.images
OPENCODE = START.model_copy(
    update={
        "harness": "opencode",
        "texts": TEXTS.model_copy(
            update={"instructions": TEXTS.instructions + "\nAsk using $question"}
        ),
    }
)
CLI = shutil.which("opencode")
RIPGREP = shutil.which("rg")
NODE = shutil.which("node")


@pytest.fixture
def executable(agent: Agent, monkeypatch: pytest.MonkeyPatch) -> Path:
    agent.queue.harness.name = "opencode"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    binary = agent.path.parent / "opencode"
    binary.touch(mode=0o700)
    monkeypatch.setenv("PATH", str(binary.parent))
    return binary


async def test_missing_opencode_executable(agent: Agent, executable: Path) -> None:
    executable.unlink()
    await agent.send(OPENCODE)
    assert (await agent.next("ended"))["reason"] == "OpenCode executable not found"


@pytest.mark.parametrize(
    ("login", "secrets", "reason"),
    [
        (None, {}, "No OpenCode login on the client's machine. Start the client"),
        ("OPENCODE_API_KEY", {"OPENCODE_CONFIG": "other"}, "OpenCode settings"),
        ("OPENAI_API_KEY", {"OPENCODE_PURE": "1"}, "OpenCode settings"),
        ("ANTHROPIC_API_KEY", {"XDG_DATA_HOME": "shared"}, "OpenCode settings"),
        ("ANTHROPIC_API_KEY", {"OPENROUTER_API_KEY": "key"}, "the OpenCode login"),
        (
            None,
            {"OPENCODE_API_KEY": "key"},
            "The agent secret OPENCODE_API_KEY has the name of the OpenCode login. "
            "Remove it from the agent's secrets.",
        ),
    ],
)
@pytest.mark.usefixtures("executable")
async def test_invalid_opencode_settings(
    agent: Agent,
    monkeypatch: pytest.MonkeyPatch,
    login: str | None,
    secrets: dict[str, str],
    reason: str,
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    if login:
        monkeypatch.setenv(login, "key")
    agent.queue.harness.secrets = secrets
    await agent.send(OPENCODE)
    failure = await agent.next("ended")
    assert failure["status"] == "failed"
    assert reason in str(failure["reason"])


def test_opencode_uses_a_private_home_and_requires_a_saved_conversation(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "session"
    home = folder / "home"
    home.mkdir(parents=True)
    thread = folder / "thread"
    thread.write_text("ses_good")
    assert not opencode.has_transcript(folder)
    database = home / ".local/share/opencode/opencode.db"
    database.parent.mkdir(parents=True)
    database.write_bytes(b"saved")
    assert opencode.has_transcript(folder)
    thread.write_text("../other")
    assert not opencode.has_transcript(folder)
    (home / ".config").symlink_to(tmp_path)
    with pytest.raises(ValueError, match="Invalid OpenCode home"):
        opencode.command(
            folder,
            [tmp_path],
            tmp_path,
            {},
            login={"OPENAI_API_KEY": "key"},
            binary="/bin/true",
        )
    assert not (tmp_path / "opencode").exists()


@pytest.mark.parametrize("model", [None, "anthropic/claude-sonnet-4-5"])
def test_opencode_config_sets_only_the_chosen_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, model: str | None
) -> None:
    folder = tmp_path / "session"
    (folder / "home").mkdir(parents=True)
    args = opencode.command(
        folder,
        [tmp_path],
        tmp_path,
        {},
        login={"ANTHROPIC_API_KEY": "key"},
        binary="/bin/true",
        model=model,
        effort="high",
    )
    assert args[-1] == (model or "anthropic")
    (folder / "prompt").write_text("Train")
    monkeypatch.setattr(opencode.os, "environ", dict(os.environ))
    assert opencode.start(folder, "/bin/true", tmp_path, "anthropic", model) == 0
    settings = json.loads((folder / "opencode.json").read_text())
    assert settings.get("model") == model
    assert "variant" not in json.dumps(settings)


@pytest.mark.parametrize("indexed", [True, False])
def test_opencode_preloads_only_the_memory_index_when_present(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, indexed: bool
) -> None:
    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / "folds.md").write_text("Fold policy")
    if indexed:
        (memory / "MEMORY.md").write_text("[Policy](folds.md)")
    (tmp_path / "prompt").write_text("Train")
    monkeypatch.setattr(opencode.os, "environ", dict(os.environ))
    assert opencode.start(tmp_path, "/bin/true", memory, "anthropic") == 0
    settings = json.loads((tmp_path / "opencode.json").read_text())
    expected = "MEMORY.md" if indexed else "*.md"
    assert settings["instructions"] == [str(memory / expected)]


def test_tool_output_and_metadata_are_masked_before_delivering_one_steer(
    tmp_path: Path,
) -> None:
    (tmp_path / "inputs").mkdir()
    (tmp_path / "receipts").mkdir()
    steer = uuid4()
    (tmp_path / f"inputs/{steer}.txt").write_text("Use validation")
    masks = Redactor({"PRIVATE": "hidden", "LONG": "hidden-value"})
    assert (
        opencode.handle_hook(
            tmp_path, "before", {"tool": "read", "args": {"filePath": "hidden"}}, masks
        )
        is None
    )
    assert not list((tmp_path / "receipts").iterdir())
    result = opencode.handle_hook(
        tmp_path,
        "after",
        {"output": "hidden-value", "metadata": {"lines": ["hidden", 2]}},
        masks,
    )
    assert result == {
        "output": "[REDACTED:LONG]\nUse validation",
        "metadata": {"lines": ["[REDACTED:PRIVATE]", 2]},
    }
    receipt = json.loads((tmp_path / f"receipts/{steer}.json").read_text())
    assert receipt["message_id"] == str(steer)
    assert opencode.handle_hook(tmp_path, "after", result, masks) == result
    assert "hidden" not in (tmp_path / "events").read_text()


@pytest.mark.skipif(not NODE, reason="Requires Node to run the plug-in in isolation")
def test_steer_after_a_tool_throws_reaches_only_the_current_session(
    tmp_path: Path,
) -> None:
    assert NODE
    (tmp_path / "home").mkdir()
    (tmp_path / "inputs").mkdir()
    (tmp_path / "receipts").mkdir()
    (tmp_path / "thread").write_text("ses_main")
    (tmp_path / "secret-names.json").write_text('["PRIVATE"]')
    (tmp_path / f"inputs/{uuid4()}.txt").write_text("Use validation")
    plugin = Path(opencode.__file__).with_suffix(".mjs").as_uri()
    script = f"""
import plugin from {json.dumps(plugin)}
const hooks = await plugin.server({{}}, {{ command: {json.dumps(opencode.MODULE)} }})
for (const sessionID of ["ses_child", "ses_main", "ses_main"]) {{
  const state = {{ status: "error", error: "Cannot read hidden" }}
  const part = {{ type: "tool", sessionID, state }}
  const messages = [{{ info: {{sessionID}}, parts: [part] }}]
  await hooks["experimental.chat.messages.transform"]({{}}, {{messages}})
  console.log(JSON.stringify(part.state.error))
}}
"""
    errors = subprocess.check_output(
        [NODE, "--input-type=module", "-e", script],
        env={"HOME": str(tmp_path / "home"), "PRIVATE": "hidden"},
        text=True,
        timeout=10,
    )
    hidden = "Cannot read [REDACTED:PRIVATE]"
    assert [json.loads(line) for line in errors.splitlines()] == [
        hidden,
        hidden + "\nUse validation",
        hidden,
    ]


@pytest.mark.parametrize(
    ("action", "data"),
    [
        ("before", {"tool": "bash", "args": {}}),
        ("after", {"output": ["test-key"]}),
        ("mask", {"test-key": 1, "[REDACTED:ANTHROPIC_API_KEY]": 2}),
    ],
)
async def test_opencode_fails_closed_on_invalid_tool_data(
    agent: Agent, executable: Path, action: str, data: Event, logs: list[str]
) -> None:
    executable.write_text(f"""#!{sys.executable}
import json, os, subprocess
from pathlib import Path
config = json.loads(Path(os.environ["OPENCODE_CONFIG"]).read_text())
command = config["plugin"][0][1]["command"]
subprocess.run([*command, "{action}", Path.home().parent],
               input={json.dumps(data).encode()!r}, check=True)
""")
    async with asyncio.timeout(10):
        await agent.send(OPENCODE)
    await agent.next("started")
    failure = await agent.next("ended")
    assert failure["status"] == "failed"
    assert failure["reason"] == "OpenCode hook failed"
    assert "test-key" not in logs[-1]


async def test_opencode_terminal_retries_a_refused_report_in_the_same_session(
    agent: Agent, executable: Path, monkeypatch: pytest.MonkeyPatch, logs: list[str]
) -> None:
    monkeypatch.setenv("OPENCODE_API_KEY", "zen-test-key")
    executable.write_text(f"""#!{sys.executable}
import json, os, subprocess, sys
from pathlib import Path
assert os.isatty(0) and os.isatty(1)
assert "run" not in sys.argv and "serve" not in sys.argv
assert os.environ["OPENCODE_DISABLE_AUTOUPDATE"] == "1"
assert os.environ["OPENCODE_DISABLE_PROJECT_CONFIG"] == "1"
folder = Path.home().parent
config = json.loads(Path(os.environ["OPENCODE_CONFIG"]).read_text())
assert config["permission"]["*"] == "allow"
assert config["enabled_providers"] == ["opencode"]
assert "test-key" not in str(config)
assert "test-key" not in str(sys.argv)
assert "LUML_PRISMA_PAIRING_KEY" not in os.environ
assert str(folder / "ask.json") in (folder / "prompt").read_text()
command = config["plugin"][0][1]["command"]
(folder / "prompted").touch()
for account in ("first", "fixed"):
    (folder / "report.json").write_text(json.dumps({{"account": account}}))
    feedback = subprocess.check_output([*command, "idle", folder], input=b"null")
    assert json.loads(feedback) == "Try again because missing detail"
""")
    post = httpx2.AsyncClient.post

    async def refuse_first(
        client: httpx2.AsyncClient, url: str, *, json: Event
    ) -> httpx2.Response:
        if json.get("report") == {"account": "first"}:
            return httpx2.Response(
                200,
                json={"refusal": "missing detail"},
                request=client.build_request("POST", url),
            )
        return await post(client, url, json=json)

    monkeypatch.setattr(httpx2.AsyncClient, "post", refuse_first)
    async with asyncio.timeout(10):
        await agent.send(OPENCODE)
    await agent.next("started")
    assert (await agent.next("ended"))["report"] == {"account": "fixed"}
    assert "Try again because missing detail" in logs[-1]


@pytest.mark.parametrize("park", [False, True])
async def test_command_asking_a_question_reads_steer_before_waiting(
    agent: Agent, executable: Path, monkeypatch: pytest.MonkeyPatch, park: bool
) -> None:
    executable.write_text(f"""#!{sys.executable}
import json
from pathlib import Path
from luml_session_runner.files import publish, wait_for
from luml_session_runner.opencode import handle_hook, Redactor

folder = Path.home().parent
masks = Redactor.from_session(folder)
(folder / "prompted").touch()
context = handle_hook(folder, "prompt", wait_for(folder / "prompt"), masks)
if not Path("training").exists():
    Path("training").touch()
    wait_for(Path("proceed"))
    publish(folder / "ask.json", '{{"kind":"question","text":"Which month?"}}')
    context = handle_hook(folder, "after", "Training finished", masks)
later = handle_hook(folder, "context", None, masks)
publish(folder / "report.json", json.dumps({{"account": context, "later": later}}))
handle_hook(folder, "idle", None, masks)
""")
    monkeypatch.setenv("LUML_RUNNER_WAIT_SECONDS", "0" if park else "900")
    run, direction = uuid4(), uuid4()
    workspace = agent.registry.path(REPO.key)
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(OPENCODE, run))
        await agent.next("started")
        while not (workspace / "training").exists():
            await asyncio.sleep(0.01)
        await agent.send(Steer(session_id=run, text="Use holdout"), direction)
        (workspace / "proceed").touch()
        assert (await agent.next("read"))["message_id"] == str(direction)
        assert (await agent.next("question"))["text"] == "Which month?"
        await agent.send(Resume(session_id=run, input="February"))
        await agent.next("resumed")
        report = (await agent.next("ended"))["report"]
    assert isinstance(report, dict)
    assert report["account"].count("Direction: Use holdout") == 1
    assert report["account"].count("February") == 1
    assert ("Earlier question: Which month?" in report["account"]) == park
    assert not report["later"]
    assert agent.events.empty()


async def test_replayed_refusal_preserves_credentials_for_a_late_answer(
    agent: Agent, executable: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    executable.write_text(f"""#!{sys.executable}
import os
from pathlib import Path
from luml_session_runner.files import publish, turn_feedback

folder = Path.home().parent
(folder / "prompted").touch()
if not Path("asked").exists():
    publish(folder / "report.json", '{{"account":"first"}}')
    assert turn_feedback(folder) == "Try again because missing detail"
    Path("asked").touch()
    publish(folder / "ask.json", '{{"kind":"question","text":"Which month?"}}')
    turn_feedback(folder)
assert os.environ["ANTHROPIC_API_KEY"] == "test-key"
assert os.environ["LUML_API_KEY"] == "work_test"
assert "February" in (folder / "prompt").read_text()
publish(folder / "report.json", '{{"account":"fixed"}}')
turn_feedback(folder)
""")
    run = uuid4()
    post = httpx2.AsyncClient.post
    pending = asyncio.Event()

    async def refuse_replay(
        client: httpx2.AsyncClient, url: str, *, json: Event
    ) -> httpx2.Response:
        if json.get("report") == {"account": "first"}:
            if not pending.is_set():
                pending.set()
                await asyncio.Event().wait()
            return httpx2.Response(
                200,
                json={"refusal": "missing detail"},
                request=client.build_request("POST", url),
            )
        return await post(client, url, json=json)

    monkeypatch.setattr(httpx2.AsyncClient, "post", refuse_replay)
    monkeypatch.setenv("LUML_RUNNER_WAIT_SECONDS", "0")
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        first = tasks.create_task(agent.send(OPENCODE, run))
        await agent.next("started")
        await pending.wait()
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        agent.queue.harness.secrets = {}
        monkeypatch.delenv("ANTHROPIC_API_KEY")
        agent.queue.harness.open_work = None
        tasks.create_task(agent.send(Probe(session_id=run), run))
        await agent.next("question")
        await agent.send(Resume(session_id=run, input="February"))
        await agent.next("resumed")
        assert (await agent.next("ended"))["report"] == {"account": "fixed"}


async def test_opencode_image_check_and_launch(
    agent: Agent,
    images: test_session_images.ImageEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = agent.queue.harness
    harness.name = "opencode"
    monkeypatch.setenv("OPENCODE_API_KEY", "test-key")
    update = test_session_images.UPDATE
    images.output = "codex-cli 1.19.6"
    with pytest.raises(ValueError, match="Could not read the opencode version"):
        await agent.queue.handlers[update.type](harness, update)
    images.output = "1.19.7\r\n"
    await agent.queue.handlers[update.type](harness, update)
    cmd = images.probes[-1]["Cmd"]
    assert isinstance(cmd, list)
    assert cmd[-2:] == ["/usr/local/bin/opencode", "--version"]
    images.engine.fail_start = True
    await agent.send(OPENCODE)
    assert "Docker" in str((await agent.next("ended"))["reason"])
    container = images.engine.created[-1]
    assert container["Image"] == test_session_images.NEW
    assert "/usr/local/bin/opencode" in container["Cmd"]
    assert "test-key" not in str(container["Cmd"])
    assert "OPENCODE_API_KEY=test-key" in container["Env"]


def use_local_api(executable: Path, endpoint: str) -> None:
    assert CLI
    override = {"provider": {"anthropic": {"options": {"baseURL": endpoint}}}}
    path = (
        f'export PATH="$PATH":{shlex.quote(str(Path(RIPGREP).parent))}\n'
        if RIPGREP
        else ""
    )
    executable.write_text(
        "#!/bin/sh\n"
        + path
        + f"export OPENCODE_CONFIG_CONTENT={shlex.quote(json.dumps(override))}\n"
        f'exec {shlex.quote(CLI)} "$@"\n'
    )


@pytest.mark.opencode
@pytest.mark.skipif(not CLI, reason="Requires OpenCode CLI")
@pytest.mark.parametrize("stop", [False, True])
async def test_opencode_request_error_or_stop_during_command(
    agent: Agent, executable: Path, logs: list[str], stop: bool
) -> None:
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    replies: list[Reply] = []
    if stop:
        replies.append(
            (
                "bash",
                {"description": "Training", "command": "touch running; sleep 7200"},
            )
        )
    async with (
        messages(replies, []) as endpoint,
        asyncio.timeout(30),
        asyncio.TaskGroup() as tasks,
    ):
        use_local_api(executable, endpoint)
        tasks.create_task(agent.send(OPENCODE, run))
        await agent.next("started")
        if stop:
            while not (agent.registry.path(REPO.key) / "running").exists():
                assert agent.events.empty(), logs
                await asyncio.sleep(0.02)
            await agent.send(Control(action="stop", session_id=run))
        ended = await agent.next("ended")
    assert ended["status"] == ("stopped" if stop else "failed")
    if not stop:
        assert ended["reason"]
        assert str(ended["reason"]) in logs[-1]
    assert "test-key" not in logs[-1]
    assert not runner.LocalRuntime(folder).running()
    assert not folder.exists()


@pytest.mark.opencode
@pytest.mark.skipif(not CLI or not RIPGREP, reason="Requires OpenCode CLI and ripgrep")
@pytest.mark.parametrize("park", [False, True])
async def test_opencode_terminal_with_local_model(
    agent: Agent,
    executable: Path,
    logs: list[str],
    monkeypatch: pytest.MonkeyPatch,
    park: bool,
) -> None:
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    workspace = agent.registry.path(REPO.key)
    monkeypatch.setattr(runner, "HEARTBEAT_SECONDS", 60)
    if park:
        monkeypatch.setenv("LUML_RUNNER_WAIT_SECONDS", "0")
    agent.queue.harness.secrets["PRIVATE"] = "synthetic-hidden-value"
    memory = agent.queue.harness.memory
    memory.mkdir()
    (memory / "notes.md").write_text("Shared history synthetic-hidden-value")
    start, skill = test_runner.with_discovery_skills(
        agent, OPENCODE, monkeypatch, park=park
    )
    agent.registry.checkout(REPO, {})
    (workspace / "opencode.json").write_text('{"permission":"deny"}')
    (workspace / "synthetic-hidden-value").touch()
    requests: list[str] = []
    systems: list[str] = []
    replies: list[Reply] = [
        (
            "bash",
            {
                "description": "Training",
                "command": 'echo "note $PRIVATE" > notes; touch running; '
                "while [ ! -f proceed ]; do sleep 0.02; done; env; exit 23",
            },
        ),
        ("read", {"filePath": str(workspace / "notes")}),
        ("grep", {"pattern": "note", "include": "notes"}),
        (
            "bash",
            {
                "description": "Ask",
                "command": """echo '{"kind":"question","text":"Which split?"}' > """
                + shlex.quote(str(folder / "ask.json")),
            },
        ),
        "I have measured the split.",
        ("read", {"filePath": str(workspace / "synthetic")}),
        ("skill", {"name": skill}),
        (
            "bash",
            {
                "description": "Report",
                "command": """echo '{"account":"Measured"}' > """
                + shlex.quote(str(folder / "report.json")),
            },
        ),
        "My report is ready.",
    ]
    async with (
        messages(replies, requests, systems=systems) as endpoint,
        asyncio.timeout(45),
        asyncio.TaskGroup() as tasks,
    ):
        use_local_api(executable, endpoint)
        first = tasks.create_task(agent.send(start, run))
        await agent.next("started")
        while not (workspace / "running").exists():
            assert agent.events.empty(), logs
            await asyncio.sleep(0.02)
        assert (workspace / "notes").read_text() == "note synthetic-hidden-value\n"
        (memory / "notes.md").write_text("Updated shared history")
        if not park:
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            tasks.create_task(agent.send(Probe(session_id=run), run))
            await asyncio.sleep(0)
            await agent.send(Control(action="interrupt", session_id=run))
            await agent.next("interrupted")
            await agent.send(Resume(session_id=run, input="Keep going"))
            await agent.next("resumed")
        direction = uuid4()
        await agent.send(Steer(session_id=run, text="Use holdout"), direction)
        assert agent.events.empty()
        (workspace / "proceed").touch()
        assert (await agent.next("read"))["message_id"] == str(direction)
        asked = await agent.next("question")
        assert asked["text"] == "Which split?"
        if park:
            while runner.LocalRuntime(folder).running():
                await asyncio.sleep(0.02)
        else:
            terminal = await test_runner.attached_output(
                agent, run, "Checkouts:", monkeypatch
            )
            assert "Checkouts:" in terminal
            assert "synthetic-hidden-value" not in terminal
        await agent.send(Resume(session_id=run, input="July"))
        await agent.next("resumed")
        assert (await agent.next("ended"))["report"] == {"account": "Measured"}
    assert not replies
    assert "Shared history [REDACTED:PRIVATE]" in systems[0]
    assert "Updated shared history" in systems[1]
    test_runner.assert_skill_discovery(folder, skill, requests, systems)
    for name, value in (
        agent.queue.harness.secrets
        | {"ANTHROPIC_API_KEY": "test-key", "LUML_API_KEY": "work_test"}
    ).items():
        assert value not in "".join(requests)
        assert value not in "".join(systems)
        assert value not in logs[-1]
        assert f"{name}=[REDACTED:{name}]" in requests[1]
        assert logs[-1].count(f"{name}=[REDACTED:{name}]") == 1
    assert requests[1].count("Direction: Use holdout") == 1
    if not park:
        assert "Keep going" in requests[1]
    assert requests[2].count("note [REDACTED:PRIVATE]") >= 1
    assert requests[3].count("note [REDACTED:PRIVATE]") >= 2
    assert "Training" in requests[4]
    assert requests[4].count("July") == 1
    assert "Please submit" in requests[5]
    assert logs[-1].count("Please submit") == 1
    assert "File not found" in requests[6]
    assert "/[REDACTED:PRIVATE]" in requests[6]
    assert "I have measured the split." in logs[-1]
    assert "My report is ready." in logs[-1]
    assert logs[-1].count("Checkouts:") == 1
    assert not folder.exists()
