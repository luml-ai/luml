import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import httpx2
import pytest
from luml_prisma.harness import MockHarness
from luml_prisma.messages import Message

import test_kubernetes
import test_runner
import test_session_images
from luml_runner_protocol import Resume
from luml_session_runner import harness_choice, kubernetes, runner
from luml_session_runner.harness_choice import HarnessChoice, PendingChange
from test_kubernetes import Cluster
from test_runner import START, TEXTS, Agent
from test_session_images import OLD, PAIRED, ImageEngine, last_report

agent = test_runner.agent
engine = test_session_images.engine
images = test_session_images.images
cluster = test_kubernetes.cluster
CODEX_LOGIN = "CODEX_AUTH_JSON, OPENAI_API_KEY"


def change(harness: str = "codex", paired_at: str = PAIRED) -> Message:
    content = {"harness": harness, "paired_at": paired_at}
    return Message(uuid4(), "harness_change", "harness_change", content)


class RestartedError(Exception):
    pass


@pytest.fixture
def restarts(agent: Agent, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    calls: list[list[str]] = []

    def execv(path: str, args: list[str]) -> None:
        assert path == sys.executable
        calls.append(args)
        raise RestartedError

    monkeypatch.setattr(harness_choice.os, "execv", execv)
    monkeypatch.setattr(
        harness_choice.sys,
        "argv",
        [
            "luml-prisma",
            "--data-dir",
            str(data_dir(agent)),
            "--harness-name",
            "scripted",
        ],
    )
    return calls


@pytest.fixture
def codex_image(images: ImageEngine, monkeypatch: pytest.MonkeyPatch) -> ImageEngine:
    images.checkable.add(OLD)
    images.output = "codex-cli 0.177.3"
    monkeypatch.setenv("CODEX_AUTH_JSON", '{"tokens": {}}')
    return images


async def handle(agent: Agent, message: Message) -> None:
    await agent.queue.handlers[message.type](agent.queue.harness, message)


def data_dir(agent: Agent) -> Path:
    return agent.registry.directory


async def test_change_stores_the_choice_and_restarts_with_the_start_value(
    codex_image: ImageEngine, agent: Agent, restarts: list[list[str]]
) -> None:
    message = change()
    with pytest.raises(RestartedError):
        await handle(agent, message)
    assert harness_choice.load_choice(data_dir(agent)) == HarnessChoice(
        start="scripted",
        chosen="codex",
        pending=PendingChange(message=message.id, previous="scripted"),
    )
    [args] = restarts
    assert args[1:4] == ["-P", "-m", "luml_session_runner.harness_choice"]
    assert args[4:] == [
        "--data-dir",
        str(data_dir(agent)),
        "--harness-name",
        "scripted",
    ]
    [probe] = codex_image.probes
    assert probe["Image"] == OLD
    cmd = probe["Cmd"]
    assert isinstance(cmd, list)
    assert "luml_session_runner.docker" in str(cmd)
    assert cmd[-2:] == ["/usr/local/bin/codex", "--version"]
    # A refused change must not leave the image checked for another harness.
    assert test_session_images.docker.Images.load(agent.registry.root).verified is None


async def test_restarted_client_declares_the_chosen_harness_and_reports_its_image(
    codex_image: ImageEngine,
    agent: Agent,
    restarts: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = change()
    with pytest.raises(RestartedError):
        await handle(agent, message)
    started: list[list[str]] = []
    monkeypatch.setattr(
        harness_choice.client, "main", lambda: started.append(sys.argv[1:])
    )
    monkeypatch.setattr(sys, "argv", ["luml-session-client", *restarts[0][4:]])
    harness_choice.main()
    [args] = started
    data, name = harness_choice.start_options(args)
    assert (data, name) == (data_dir(agent), "codex")
    restarted = MockHarness(name, {}, agent.queue.harness.memory)
    restarted.setup = agent.queue.harness.setup
    assert restarted.declaration()["harness"] == "codex"
    await agent.queue.handlers[message.type](restarted, message)
    assert harness_choice.load_choice(data_dir(agent)) == HarnessChoice(
        start="scripted", chosen="codex"
    )
    declare = AsyncMock(
        return_value=httpx2.Response(204, request=httpx2.Request("PUT", "http://test"))
    )
    monkeypatch.setattr(httpx2.AsyncClient, "put", declare)
    sweep = runner.Sweep()
    await sweep(restarted, [])
    assert sweep.image_worker
    await sweep.image_worker
    assert last_report(declare) == {
        "image": runner.docker.SESSION_IMAGE,
        "harness_version": "0.177.3",
        "tested_version": "0.177.3",
        "harness_login": "CODEX_AUTH_JSON",
        "login_names": ["CODEX_AUTH_JSON", "OPENAI_API_KEY"],
    }


async def test_message_checks_come_before_the_client(
    codex_image: ImageEngine, agent: Agent, restarts: list[list[str]]
) -> None:
    checks: list[tuple[dict[str, object], str]] = [
        ({"harness": "Codex!", "paired_at": PAIRED}, "Invalid harness change"),
        ({"harness": "codex"}, "Invalid harness change"),
        (
            {"harness": "codex", "paired_at": "2026-10-12T12:00:00Z"},
            "previous pairing",
        ),
    ]
    for content, reason in checks:
        message = Message(uuid4(), "harness_change", "harness_change", content)
        with pytest.raises(ValueError, match=reason):
            await handle(agent, message)
    await handle(agent, change("scripted"))
    assert not codex_image.probes
    assert not restarts
    assert harness_choice.load_choice(data_dir(agent)) is None


async def test_a_running_session_refuses_before_any_other_check(
    codex_image: ImageEngine, agent: Agent, restarts: list[list[str]]
) -> None:
    agent.scenarios(
        {"steps": [{"delay": 0, "ask": {"kind": "question", "text": "Which?"}}]}
    )
    run = uuid4()
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START.model_copy(update={"texts": TEXTS}), run))
        await agent.next("started")
        await agent.next("question")
        # Each later check would fail too: the session check decides first.
        with pytest.raises(ValueError, match="A session is running or waiting"):
            await handle(agent, change("gemini"))
        await agent.send(Resume(session_id=run, input="June"))
        await agent.next("resumed")
        assert (await agent.next("ended"))["status"] == "succeeded"
    assert not codex_image.probes
    assert not restarts


async def test_a_parked_session_waiting_for_its_start_message_refuses(
    codex_image: ImageEngine, agent: Agent, restarts: list[list[str]]
) -> None:
    folder = agent.registry.root / "sessions" / uuid4().hex
    folder.mkdir(parents=True)
    (folder / "message.json").write_text("{}")
    with pytest.raises(ValueError, match="A session is running or waiting"):
        await handle(agent, change())
    (agent.registry.root / "finished").mkdir(exist_ok=True)
    (agent.registry.root / "finished" / folder.name).touch()
    with pytest.raises(RestartedError):
        await handle(agent, change())


async def test_an_unknown_harness_refuses_before_the_image_check(
    codex_image: ImageEngine, agent: Agent, restarts: list[list[str]]
) -> None:
    for name in ("gemini", "mock"):
        with pytest.raises(ValueError, match=f"does not support the {name} harness"):
            await handle(agent, change(name))
    assert not codex_image.probes
    assert not restarts


async def test_local_sessions_cannot_change_the_harness(
    agent: Agent, restarts: list[list[str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    agent.queue.harness.setup = {"paired_at": PAIRED}
    monkeypatch.setenv("LUML_RUNNER_RUNTIME", "local")
    with pytest.raises(ValueError, match="sessions in containers"):
        await handle(agent, change())
    assert not restarts


@pytest.mark.parametrize("output", ["0.177.3 (Claude Code)", None])
async def test_an_image_without_the_harness_refuses_before_the_login_check(
    codex_image: ImageEngine,
    agent: Agent,
    restarts: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
    output: str | None,
) -> None:
    monkeypatch.delenv("CODEX_AUTH_JSON")
    if output is None:
        codex_image.failure = "exit"
    else:
        codex_image.output = output
    with pytest.raises(
        ValueError, match="The session image luml-session:0.1.0 has no Codex with a"
    ):
        await handle(agent, change())
    assert not restarts
    assert harness_choice.load_choice(data_dir(agent)) is None


async def test_a_missing_login_refuses_with_the_session_reason(
    codex_image: ImageEngine,
    agent: Agent,
    restarts: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CODEX_AUTH_JSON")
    with pytest.raises(ValueError, match="No Codex login") as refused:
        await handle(agent, change())
    assert str(refused.value) == (
        f"No Codex login on the client's machine. Start the client with one of: "
        f"{CODEX_LOGIN}"
    )
    assert not restarts
    assert harness_choice.load_choice(data_dir(agent)) is None


async def test_an_agent_secret_named_like_a_login_of_the_new_harness_refuses(
    codex_image: ImageEngine, agent: Agent, restarts: list[list[str]]
) -> None:
    agent.queue.harness.secrets = {"OPENAI_API_KEY": "agent-key", "OTHER": "x"}
    with pytest.raises(ValueError, match="OPENAI_API_KEY") as refused:
        await handle(agent, change())
    assert str(refused.value) == (
        "The agent secret OPENAI_API_KEY has the name of the Codex login. "
        "Remove it from the agent's secrets."
    )
    assert not restarts
    assert harness_choice.load_choice(data_dir(agent)) is None


def start_wrapper(data: Path, start: str, monkeypatch: pytest.MonkeyPatch) -> str:
    started: list[list[str]] = []
    monkeypatch.setattr(
        harness_choice.client, "main", lambda: started.append(sys.argv[1:])
    )
    monkeypatch.setattr(
        sys,
        "argv",
        ["luml-session-client", "--data-dir", str(data), "--harness-name", start],
    )
    harness_choice.main()
    [args] = started
    return harness_choice.start_options(args)[1]


def restarted_as(agent: Agent, name: str) -> MockHarness:
    restarted = MockHarness(name, {}, agent.queue.harness.memory)
    restarted.setup = agent.queue.harness.setup
    return restarted


async def test_a_client_that_never_confirms_goes_back_at_the_third_start(
    codex_image: ImageEngine,
    agent: Agent,
    restarts: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = change()
    with pytest.raises(RestartedError):
        await handle(agent, message)
    started = [
        start_wrapper(data_dir(agent), "scripted", monkeypatch) for _ in range(4)
    ]
    assert started == ["codex", "codex", "scripted", "scripted"]
    assert harness_choice.load_choice(data_dir(agent)) == HarnessChoice(
        start="scripted", failed=message.id
    )
    with pytest.raises(ValueError, match="went back") as failed:
        await handle(agent, message)
    assert str(failed.value) == (
        "The client did not start with the codex harness and went back to scripted"
    )
    assert len(restarts) == 1
    retry = change()
    with pytest.raises(RestartedError):
        await handle(agent, retry)
    assert harness_choice.load_choice(data_dir(agent)) == HarnessChoice(
        start="scripted",
        chosen="codex",
        pending=PendingChange(message=retry.id, previous="scripted"),
    )


async def test_a_confirmed_change_survives_any_number_of_starts(
    codex_image: ImageEngine,
    agent: Agent,
    restarts: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = change()
    with pytest.raises(RestartedError):
        await handle(agent, message)
    assert start_wrapper(data_dir(agent), "scripted", monkeypatch) == "codex"
    await agent.queue.handlers[message.type](restarted_as(agent, "codex"), message)
    for _ in range(4):
        assert start_wrapper(data_dir(agent), "scripted", monkeypatch) == "codex"
    assert harness_choice.load_choice(data_dir(agent)) == HarnessChoice(
        start="scripted", chosen="codex"
    )


def test_going_back_restores_the_previous_profile_choice(tmp_path: Path) -> None:
    pending = PendingChange(message=uuid4(), previous="opencode", starts=2)
    harness_choice.save_choice(
        tmp_path, HarnessChoice(start="claude", chosen="codex", pending=pending)
    )
    assert harness_choice.effective_harness(tmp_path, "claude") == "opencode"
    assert harness_choice.load_choice(tmp_path) == HarnessChoice(
        start="claude", chosen="opencode", failed=pending.message
    )


@pytest.mark.parametrize("content", [b"{", b"\xff\xfe", b'{"start": 5}'])
def test_a_corrupt_choice_never_stops_the_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, content: bytes
) -> None:
    (tmp_path / harness_choice.CHOICE_FILE).write_bytes(content)
    assert start_wrapper(tmp_path, "claude", monkeypatch) == "claude"
    assert harness_choice.load_choice(tmp_path) == HarnessChoice(start="claude")


def test_an_unreadable_choice_never_stops_the_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / harness_choice.CHOICE_FILE).mkdir()
    assert start_wrapper(tmp_path, "claude", monkeypatch) == "claude"


async def test_a_failed_restart_keeps_the_previous_choice(
    codex_image: ImageEngine, agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    previous = HarnessChoice(start="claude", chosen="scripted")
    harness_choice.save_choice(data_dir(agent), previous)
    monkeypatch.setattr(harness_choice.os, "execv", Mock(side_effect=OSError))
    with pytest.raises(ValueError, match="Could not restart the client"):
        await handle(agent, change())
    assert harness_choice.load_choice(data_dir(agent)) == previous


async def test_choosing_the_start_harness_again_clears_the_choice(
    codex_image: ImageEngine, agent: Agent, restarts: list[list[str]]
) -> None:
    harness_choice.save_choice(
        data_dir(agent), HarnessChoice(start="codex", chosen="scripted")
    )
    with pytest.raises(RestartedError):
        await handle(agent, change())
    saved = harness_choice.load_choice(data_dir(agent))
    assert saved is not None
    assert (saved.start, saved.chosen) == ("codex", None)
    assert restarts[0][-2:] == ["--harness-name", "codex"]


async def test_kubernetes_checks_the_harness_in_a_probe_pod(
    cluster: Cluster,
    agent: Agent,
    restarts: list[list[str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agent.queue.harness.setup = {"paired_at": PAIRED}
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    cluster.version = "unknown"
    with pytest.raises(ValueError, match="has no Codex with a readable version"):
        await handle(agent, change())
    cluster.version = "codex-cli 0.177.3"
    message = change()
    with pytest.raises(RestartedError):
        await handle(agent, message)
    probes = [pod["spec"]["containers"][0] for pod in cluster.created]
    assert all("luml_session_runner.kubernetes" in str(p["command"]) for p in probes)
    assert [probe["command"][-2:] for probe in probes] == [
        ["/usr/local/bin/codex", "--version"]
    ] * 2
    assert probes[-1]["image"] == kubernetes.SESSION_IMAGE
    assert message.id.hex in cluster.created[-1]["metadata"]["name"]
    assert not cluster.pods
    images = kubernetes.Images.load(agent.registry.root)
    assert (images.current, images.verified) == (None, None)


def test_first_start_remembers_the_start_value(tmp_path: Path) -> None:
    assert harness_choice.effective_harness(tmp_path, "claude") == "claude"
    assert harness_choice.load_choice(tmp_path) == HarnessChoice(start="claude")
    missing = tmp_path / "missing"
    assert harness_choice.effective_harness(missing, "claude") == "claude"
    assert not missing.exists()


def test_the_choice_survives_restarts_with_the_same_start_value(
    tmp_path: Path,
) -> None:
    chosen = HarnessChoice(start="claude", chosen="codex")
    harness_choice.save_choice(tmp_path, chosen)
    for _ in range(2):
        assert harness_choice.effective_harness(tmp_path, "claude") == "codex"
    assert harness_choice.load_choice(tmp_path) == chosen


def test_a_new_start_value_from_the_operator_drops_the_choice(tmp_path: Path) -> None:
    harness_choice.save_choice(tmp_path, HarnessChoice(start="claude", chosen="codex"))
    assert harness_choice.effective_harness(tmp_path, "opencode") == "opencode"
    assert harness_choice.load_choice(tmp_path) == HarnessChoice(start="opencode")
    assert harness_choice.effective_harness(tmp_path, "opencode") == "opencode"


def test_an_unreadable_choice_is_replaced(tmp_path: Path) -> None:
    (tmp_path / harness_choice.CHOICE_FILE).write_text("{")
    assert harness_choice.effective_harness(tmp_path, "claude") == "claude"
    assert harness_choice.load_choice(tmp_path) == HarnessChoice(start="claude")


@pytest.mark.parametrize(
    "args",
    [
        ["--harness-name", "claude", "--poll-interval", "5"],
        ["--harness-name=claude", "--poll-interval", "5"],
        ["--poll-interval", "5"],
    ],
)
def test_harness_option_is_replaced(args: list[str]) -> None:
    assert harness_choice.with_harness(args, "codex") == [
        "--poll-interval",
        "5",
        "--harness-name",
        "codex",
    ]


def test_start_uses_the_stored_choice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness_choice.save_choice(
        tmp_path, HarnessChoice(start="claude", chosen="opencode")
    )
    started: list[list[str]] = []
    monkeypatch.setattr(
        harness_choice.client, "main", lambda: started.append(sys.argv[1:])
    )
    options = ["--data-dir", str(tmp_path), "--capabilities", '{"a": {}}']
    for start in ("claude", "codex"):
        monkeypatch.setattr(
            sys, "argv", ["luml-session-client", *options, "--harness-name", start]
        )
        harness_choice.main()
    assert started == [
        [*options, "--harness-name", "opencode"],
        [*options, "--harness-name", "codex"],
    ]
    assert harness_choice.load_choice(tmp_path) == HarnessChoice(start="codex")


def test_client_image_starts_through_the_choice() -> None:
    root = Path(__file__).parents[1]
    entrypoint = next(
        line
        for line in (root / "Dockerfile").read_text().splitlines()
        if line.startswith("ENTRYPOINT")
    )
    assert "exec luml-session-client --data-dir /data" in entrypoint
    assert (
        'luml-session-client = "luml_session_runner.harness_choice:main"'
        in (root / "pyproject.toml").read_text()
    )
