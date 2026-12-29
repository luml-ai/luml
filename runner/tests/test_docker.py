import asyncio
import json
import os
import pty
import shutil
import signal
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx2
import pytest
from luml_prisma.client import Identity
from luml_prisma.messages import Message
from websockets.asyncio.server import ServerConnection, serve, unix_serve

import test_runner
from codex_api import Reply, Script, responses
from luml_runner_protocol import (
    SESSION_IMAGE,
    Control,
    Probe,
    Release,
    Resume,
    Steer,
    Workspace,
)
from luml_session_runner import docker, runner
from luml_session_runner.redaction import Redactor
from test_runner import COMMAND, REPO, START, TEXTS, Agent

agent = test_runner.agent
logs = test_runner.logs


class Engine:
    default_image: str = "sha256:" + "a" * 64

    def __init__(self) -> None:
        self.created: list[dict[str, Any]] = []
        self.containers: dict[str, dict[str, Any]] = {}
        self.actions: list[str] = []
        self.process: subprocess.Popen[bytes] | None = None
        self.master: int | None = None
        self.fail_start: bool = False
        self.probes: list[dict[str, Any]] = []
        self.probe_output: str | None = None
        self.sizes: list[dict[str, str]] = []

    def register(self, name: str, config: dict[str, Any], *, running: bool) -> str:
        container_id = uuid4().hex * 2
        self.containers[name] = {
            "Id": container_id,
            "Config": config,
            "State": {"Running": running, "Paused": False},
        }
        return container_id

    def close(self) -> None:
        if self.process is not None:
            self.process.kill()
            self.process.wait()
        if self.master is not None:
            os.close(self.master)
        self.process = None
        self.master = None

    def request(self, request: httpx2.Request) -> httpx2.Response:
        assert "authorization" not in request.headers
        if request.url.path == "/v1.45/images/luml-session:0.1.0/json":
            return httpx2.Response(200, json={"Id": self.default_image})
        if request.url.path == f"/v1.45/images/{self.default_image}/tag":
            return httpx2.Response(201)
        if request.url.path.endswith("/resize"):
            self.sizes.append(dict(request.url.params))
            return httpx2.Response(200)
        if request.url.path.startswith("/v1.45/containers/probe/"):
            return self.probe(request.url.path.rsplit("/", 1)[1])
        if request.url.path == "/v1.45/containers/create":
            config = json.loads(request.content)
            if config.get("NetworkDisabled"):
                self.probes.append(config)
                return httpx2.Response(201, json={"Id": "probe"})
        return self.container_request(request)

    def container_request(self, request: httpx2.Request) -> httpx2.Response:
        assert request.url.path.startswith("/v1.45/containers/")
        target = request.url.path.split("/containers/")[1]
        if target == "json":
            assert request.url.params["all"] == "1"
            return httpx2.Response(
                200,
                json=[
                    {"Id": entry["Id"], "Labels": entry["Config"]["Labels"]}
                    for entry in self.containers.values()
                ],
            )
        if target == "create":
            name = request.url.params["name"]
            assert name not in self.containers
            config = json.loads(request.content)
            self.created.append(config)
            container_id = self.register(name, config, running=False)
            return httpx2.Response(201, json={"Id": container_id})

        ref, _, action = target.partition("/")
        for name, entry in self.containers.items():
            if ref in (name, entry["Id"]):
                break
        else:
            return httpx2.Response(404)
        state = entry["State"]
        if action == "json":
            if self.process and self.process.poll() is not None:
                self.close()
                del self.containers[name]
                return httpx2.Response(404)
            return httpx2.Response(200, json=entry)
        assert ref == entry["Id"]
        if request.method == "DELETE":
            assert request.url.params["force"] == "1"
            self.close()
            del self.containers[name]
        elif action == "start":
            if self.fail_start:
                return httpx2.Response(500, text="private diagnostic")
            self.master, slave = pty.openpty()
            config = entry["Config"]
            try:
                self.process = subprocess.Popen(
                    config["Cmd"],
                    cwd=config["WorkingDir"],
                    env=dict(item.split("=", 1) for item in config["Env"]),
                    stdin=slave,
                    stdout=slave,
                    stderr=slave,
                    start_new_session=True,
                )
            finally:
                os.close(slave)
            state["Running"] = True
        else:
            assert action in {"pause", "unpause"}
            state["Paused"] = action == "pause"
        self.actions.append(action or request.method)
        return httpx2.Response(204)

    def probe(self, action: str) -> httpx2.Response:
        if action == "wait":
            return httpx2.Response(200, json={"StatusCode": 0})
        if action == "logs":
            config = self.probes[-1]
            output = self.probe_output or subprocess.check_output(
                [*config["Entrypoint"], *config["Cmd"]], text=True, timeout=10
            )
            return httpx2.Response(200, text=output)
        return httpx2.Response(204)


@pytest.fixture
def engine(monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    daemon = Engine()
    monkeypatch.setenv("LUML_RUNNER_RUNTIME", "docker")
    monkeypatch.setenv("LUML_RUNNER_VOLUME", "agent-data")
    transport = Mock(return_value=httpx2.MockTransport(daemon.request))
    monkeypatch.setattr(httpx2, "HTTPTransport", transport)
    yield daemon
    daemon.close()


async def test_container_mounts_controls_and_restart(
    engine: Engine, agent: Agent, logs: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUML_PRISMA_PAIRING_KEY", "pair_test")
    agent.queue.harness.secrets = {"PRIVATE": "only-inside"}
    second = Workspace(key="library", parent=REPO.key)
    start = START.model_copy(
        update={
            "workspaces": [REPO, second],
            "texts": TEXTS,
            "git_identity": test_runner.IDENTITY,
        }
    )
    agent.scenarios(
        {
            "steps": [
                {"delay": 0, "ask": {"kind": "question", "text": "Which?"}},
                {"delay": 0, "output": "only-inside"},
            ]
        }
    )
    run = uuid4()
    registry = agent.registry
    folder = registry.root / "sessions" / run.hex
    async with asyncio.timeout(10):
        first = asyncio.create_task(agent.send(start, run))
        await agent.next("started")
        await agent.next("question")
        config = engine.created[0]
        assert config["Image"] == engine.default_image
        assert config["Tty"]
        assert config["OpenStdin"]
        assert config["User"].split(":")[0] not in ("0", "root", "")
        host = config["HostConfig"]
        assert host["AutoRemove"]
        assert not host.get("Privileged")
        assert host["CapDrop"] == ["ALL"]
        assert "no-new-privileges" in host["SecurityOpt"]
        assert "pair_test" not in str(config)
        assert "docker.sock" not in str(config)
        assert "LUML_API_KEY=work_test" in config["Env"]
        assert "PRIVATE=only-inside" in config["Env"]
        assert f"HOME={folder}/home" in config["Env"]
        for name, value in test_runner.IDENTITY_ENVIRONMENT.items():
            assert f"{name}={value}" in config["Env"]
        assert config["WorkingDir"] == str(registry.path(REPO.key))
        mounts = host["Mounts"]
        expected = {
            folder,
            folder / "skills",
            agent.queue.harness.memory,
            registry.path(REPO.key),
            registry.path(second.key),
        }
        assert {Path(mount["Target"]) for mount in mounts} == expected
        for mount in mounts:
            path = Path(mount["Target"])
            assert mount["Type"] == "volume"
            assert mount["Source"] == "agent-data"
            subpath = mount["VolumeOptions"]["Subpath"]
            assert subpath == str(path.relative_to(registry.directory))
            assert mount["ReadOnly"] == (path == folder / "skills")
        for space in start.workspaces:
            assert str(registry.path(space.key)) in (folder / "prompt").read_text()
        assert {registry.agent_id.hex, run.hex} <= set(config["Labels"].values())
        await agent.send(Control(session_id=run, action="interrupt"))
        await agent.next("interrupted")
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        probe = Probe(session_id=run)
        await runner.Sweep()(
            agent.queue.harness,
            [Message(run, "sessions", None, probe.model_dump(mode="json"))],
        )
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(agent.send(probe, run))
            await asyncio.sleep(0)
            await agent.send(Resume(session_id=run, input="Continue"))
            await agent.next("resumed")
            await agent.send(Steer(session_id=run, text="Use holdout"))
            await agent.send(Resume(session_id=run, input="June"))
            await agent.next("resumed")
            await agent.next("read")
            assert (await agent.next("ended"))["status"] == "succeeded"
    assert engine.actions == ["start", "pause", "unpause", "DELETE"]
    assert not engine.containers
    assert not folder.exists()
    assert "only-inside" not in logs[-1]
    assert "[REDACTED:PRIVATE]" in logs[-1]
    assert "Direction: Use holdout" in logs[-1]


@pytest.mark.parametrize("exit_code", [0, 23])
async def test_docker_command_runs_in_its_own_terminal(
    engine: Engine, agent: Agent, logs: list[str], exit_code: int
) -> None:
    agent.queue.harness.name = "claude"
    agent.queue.harness.secrets = {"PRIVATE": "for-command"}
    command = COMMAND.model_copy(
        update={
            "command": (
                f'test -t 0 && echo "$PRIVATE" && echo score=4; exit {exit_code}'
            ),
            "context": {"prisma": {"metric": "score"}},
        }
    )
    async with asyncio.timeout(10):
        await agent.send(command)
    result = await agent.next("ended")
    if exit_code:
        assert result["reason"] == "Process exited with status 23"
    else:
        assert result["report"] == {"metric": 4}
    config = engine.created[0]
    assert not any(name.startswith("LUML_API_KEY=") for name in config["Env"])
    assert len(config["HostConfig"]["Mounts"]) == 2
    assert "for-command" not in logs[-1]
    assert "[REDACTED:PRIVATE]" in logs[-1]
    assert not engine.containers


async def test_failed_start_removes_container_and_hides_engine_diagnostic(
    engine: Engine, agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine.fail_start = True
    agent.queue.harness.name = "claude"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "only-inside")
    monkeypatch.setattr(shutil, "which", lambda binary: None)
    await agent.send(test_runner.CLAUDE)
    assert "/usr/local/bin/claude" in engine.created[0]["Cmd"]
    assert "ANTHROPIC_API_KEY=only-inside" in engine.created[0]["Env"]
    result = await agent.next("ended")
    assert result["status"] == "failed"
    assert "Docker" in str(result["reason"])
    assert "private diagnostic" not in str(result)
    assert not engine.containers


async def test_restart_between_create_and_start(engine: Engine, agent: Agent) -> None:
    run = uuid4()
    runtime = docker.DockerRuntime(agent.registry.root / "sessions" / run.hex)
    engine.register(runtime.name, {"Labels": runtime.labels}, running=False)
    async with asyncio.timeout(10):
        await agent.send(START, run)
        await agent.next("started")
        assert (await agent.next("ended"))["status"] == "succeeded"
    assert engine.actions == ["DELETE", "start", "DELETE"]


async def test_late_answer_reuses_only_the_session_data(
    engine: Engine, agent: Agent, logs: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUML_RUNNER_WAIT_SECONDS", "0")
    agent.scenarios(
        {"steps": [{"delay": 0, "ask": {"kind": "question", "text": "Which?"}}]}
    )
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START.model_copy(update={"texts": TEXTS}), run))
        await agent.next("started")
        await agent.next("question")
        while engine.containers:
            await asyncio.sleep(0.01)
        (folder / "home" / "note").write_text("saved")
        answer = Resume(session_id=run, input="February")
        answer_id = uuid4()
        await agent.send(answer, answer_id)
        await agent.send(answer, answer_id)
        await agent.next("resumed")
        assert (folder / "home" / "note").read_text() == "saved"
        assert (await agent.next("ended"))["status"] == "succeeded"
    assert engine.actions == ["start", "DELETE", "start", "DELETE"]
    first, replacement = engine.created
    assert first["HostConfig"]["Mounts"] == replacement["HostConfig"]["Mounts"]
    assert logs[-1].count("February") == 1


async def test_sweep_removes_orphans_and_checks_both_labels(
    engine: Engine, agent: Agent
) -> None:
    root = agent.registry.root
    orphan = docker.DockerRuntime(root / "sessions" / uuid4().hex)
    engine.register(orphan.name, {"Labels": orphan.labels}, running=True)
    foreign = docker.DockerRuntime(root / "sessions" / uuid4().hex)
    labels = foreign.labels | {docker.CLIENT: uuid4().hex}
    engine.register(foreign.name, {"Labels": labels}, running=True)
    unmarked = docker.DockerRuntime(root / "sessions" / uuid4().hex)
    engine.register(unmarked.name, {"Labels": {}}, running=True)
    for runtime in (foreign, unmarked):
        runtime.folder.mkdir(parents=True)
        (runtime.folder / "message.json").write_text("{}")
        assert not runtime.running()
        with pytest.raises(ValueError, match="not running"):
            await runtime.send_signal(signal.SIGSTOP)
    await agent.sweep()
    assert set(engine.containers) == {foreign.name, unmarked.name}


async def test_sweep_after_cancellation_stops_the_container_before_release(
    engine: Engine, agent: Agent
) -> None:
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    agent.scenarios({"steps": [{"delay": 0, "silent": True}]})
    async with asyncio.timeout(10):
        first = asyncio.create_task(agent.send(START, run))
        await agent.next("started")
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        assert engine.containers
        await agent.sweep()
        assert not engine.containers
        assert not folder.exists()
        assert agent.registry.path(REPO.key).exists()
        await agent.send(Release(keys=[REPO.key]))
        assert not agent.registry.path(REPO.key).exists()


async def test_stop_confirms_automatic_removal_over_the_engine_socket(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    socket = str(tmp_path / "engine.sock")
    monkeypatch.setattr(docker, "SOCKET", socket)
    runtime = docker.DockerRuntime(tmp_path / uuid4().hex / "sessions" / uuid4().hex)
    container_id = uuid4().hex * 2
    stopped = json.dumps(
        {
            "Id": container_id,
            "Config": {"Labels": runtime.labels},
            "State": {"Running": False, "Paused": False},
        }
    ).encode()
    responses = iter([(200, stopped), (409, b""), (404, b"")])
    requests: list[str] = []

    async def respond(
        reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        headers = await reader.readuntil(b"\r\n\r\n")
        requests.append(headers.decode().splitlines()[0])
        code, data = next(responses)
        writer.write(
            f"HTTP/1.1 {code} Test\r\nContent-Length: {len(data)}\r\n\r\n".encode()
            + data
        )
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    async with await asyncio.start_unix_server(respond, socket):
        await runtime.stop()
    inspect = f"GET /v1.45/containers/{runtime.name}/json HTTP/1.1"
    assert requests == [
        inspect,
        f"DELETE /v1.45/containers/{container_id}?force=1 HTTP/1.1",
        inspect,
    ]


@pytest.mark.parametrize("readonly", [True, False])
async def test_attach_uses_the_engine_socket_and_filters_split_output(
    engine: Engine, agent: Agent, monkeypatch: pytest.MonkeyPatch, readonly: bool
) -> None:
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    runtime = docker.DockerRuntime(folder)
    container_id = engine.register(
        runtime.name, {"Labels": runtime.labels}, running=True
    )
    socket_path = str(agent.path.parent / "docker.sock")
    monkeypatch.setattr(docker, "SOCKET", socket_path)
    terminal = runner.Terminal(runtime, Redactor({"PRIVATE": "only-inside"}))
    typed: list[bytes | str] = []
    output: list[str] = []
    attached = asyncio.Event()
    viewer_sent = asyncio.Event()

    async def attach(socket: ServerConnection) -> None:
        assert socket.request
        url = urlsplit(socket.request.path)
        assert url.path == f"/v1.45/containers/{container_id}/attach/ws"
        assert parse_qs(url.query) == {
            "logs": ["1"],
            "stream": ["1"],
            "stdin": ["0" if readonly else "1"],
            "stdout": ["1"],
            "stderr": ["1"],
        }
        await socket.send(b"key=only-")
        await socket.send(b"inside\r\n")
        attached.set()
        await viewer_sent.wait()
        if not readonly:
            typed.append(await socket.recv())

    async def viewer(socket: ServerConnection) -> None:
        output.append(str(await socket.recv()))
        await attached.wait()
        await socket.send("r100,30")
        await socket.send("x-unknown")
        await socket.send("r0,30")
        await socket.send("dgo\r")
        viewer_sent.set()
        async for message in socket:
            output.append(str(message))

    async with (
        asyncio.timeout(5),
        await unix_serve(attach, socket_path),
        serve(viewer, "127.0.0.1", 0) as server,
    ):
        port = next(iter(server.sockets)).getsockname()[1]
        identity = Identity(
            f"http://127.0.0.1:{port}", "pair_test", agent.registry.agent_id
        )
        await terminal.attach(identity, run, uuid4(), readonly=readonly)
    assert output[0] == ""
    assert "".join(output) == "key=[REDACTED:PRIVATE]\r\n"
    assert typed == ([] if readonly else [b"go\r"])
    assert engine.sizes == ([] if readonly else [{"h": "30", "w": "100"}])


@pytest.mark.parametrize("volume", ["", "/tmp/client", "a,b", "../data"])
async def test_invalid_volume_never_falls_back_to_local_execution(
    engine: Engine, agent: Agent, monkeypatch: pytest.MonkeyPatch, volume: str
) -> None:
    monkeypatch.setenv("LUML_RUNNER_VOLUME", volume)
    await agent.send(START)
    result = await agent.next("ended")
    assert result["status"] == "failed"
    assert "LUML_RUNNER_VOLUME" in str(result["reason"])
    assert not engine.created


def test_rejects_redirected_mounts(engine: Engine, agent: Agent) -> None:
    folder = agent.registry.root / "sessions" / uuid4().hex
    folder.mkdir(parents=True)
    (folder / "skills").symlink_to(agent.registry.directory, target_is_directory=True)
    memory = agent.queue.harness.memory
    memory.mkdir()
    runtime = docker.DockerRuntime(folder, [], memory)
    with pytest.raises(ValueError, match="subpath"):
        runtime.start(folder, ["/bin/true"])
    assert not engine.created


async def test_session_output_cannot_redirect_the_client_to_its_identity(
    engine: Engine, agent: Agent, logs: list[str]
) -> None:
    agent.queue.harness.name = "claude"
    command = COMMAND.model_copy(
        update={"command": 'ln -s "$HOME/../../../../identity.json" "$HOME/../failure"'}
    )
    async with asyncio.timeout(10):
        await agent.send(command)
    result = await agent.next("ended")
    assert result["status"] == "failed"
    assert "pair_test" not in str(result)
    assert "pair_test" not in logs[-1]
    assert not engine.containers


@pytest.mark.parametrize("code", [0, 3])
def test_execute_in_an_owned_container(
    engine: Engine, agent: Agent, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    runtime = docker.DockerRuntime(agent.registry.root / "sessions" / uuid4().hex)
    container_id = engine.register(
        runtime.name, {"Labels": runtime.labels}, running=True
    )

    def execute(request: httpx2.Request) -> httpx2.Response:
        match request.url.path:
            case "/v1.45/exec/test/start":
                assert request.method == "POST"
                return httpx2.Response(200, content=b"result")
            case "/v1.45/exec/test/json":
                return httpx2.Response(200, json={"ExitCode": code})
            case path if path.endswith("/exec"):
                assert path == f"/v1.45/containers/{container_id}/exec"
                assert json.loads(request.content)["Cmd"] == ["echo", "result"]
                return httpx2.Response(201, json={"Id": "test"})
            case _:
                return engine.request(request)

    transport = Mock(return_value=httpx2.MockTransport(execute))
    monkeypatch.setattr(httpx2, "HTTPTransport", transport)
    if code:
        with pytest.raises(ValueError, match="status 3"):
            runtime.execute(["echo", "result"])
    else:
        assert runtime.execute(["echo", "result"]) == b"result"


@pytest.mark.parametrize("existing", [False, True])
def test_docker_start_example_uses_the_built_images_and_named_volume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing: bool
) -> None:
    inspect = f'[ "$1" = container ] && exit {0 if existing else 1}'
    for binary, body in (("stat", "echo 123"), ("docker", f'{inspect}\necho "$@"')):
        stub = tmp_path / binary
        stub.write_text(f"#!/bin/sh\n{body}\n")
        stub.chmod(0o700)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.defpath}")
    monkeypatch.setenv("LUML_PRISMA_PAIRING_KEY", "pair_test")
    monkeypatch.setenv("LUML_RUNNER_VOLUME", "test-data")
    monkeypatch.setenv("LUML_RUNNER_HARNESS", "scripted")
    monkeypatch.setenv("LUML_RUNNER_WAIT_SECONDS", "5")
    monkeypatch.setenv("LUML_DOCKER_OPTIONS", " --network  host ")
    monkeypatch.setenv("LUML_OTHER", "1")
    monkeypatch.setenv("CODEX_AUTH_JSON", "codex-secret")
    monkeypatch.setenv("OPENROUTER_API_KEY", "router-secret")
    script = Path(__file__).parents[1] / "start-docker.sh"
    result = subprocess.run(
        [script, "--platform-url", "https://example.org"],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    )
    session, client, *replaced, run = result.stdout.splitlines()
    # Running the script again moves the client to the new build on the same volume.
    expected = (
        [
            "stop test-data-client-previous",
            "rm test-data-client-previous",
            "stop test-data-client",
            "rm test-data-client",
        ]
        if existing
        else []
    )
    assert replaced == expected
    assert f"--target session -t {docker.SESSION_IMAGE}" in session
    assert "--target client -t luml-client:0.1.0" in client
    assert "--group-add 123" in run
    assert f"source={docker.SOCKET},target={docker.SOCKET}" in run
    assert "type=volume,source=test-data,target=/data" in run
    assert "--env LUML_RUNNER_VOLUME=test-data" in run
    assert "--env LUML_RUNNER_CONTAINER=test-data-client" in run
    assert "--env LUML_PRISMA_PAIRING_KEY" in run
    assert "pair_test" not in run
    assert "--env LUML_RUNNER_WAIT_SECONDS --env" in run
    assert "LUML_OTHER" not in run
    # Logins of every harness reach the client, so it can switch to any of them.
    assert "--env CODEX_AUTH_JSON --env OPENROUTER_API_KEY" in run
    assert "secret" not in run
    assert "--network host luml-client:0.1.0" in run
    assert run.endswith(
        "luml-client:0.1.0 --harness-name scripted --platform-url https://example.org"
    )


@pytest.mark.docker
def test_client_launches_the_session_image() -> None:
    socket = Path(docker.SOCKET)
    if not shutil.which("docker") or not socket.is_socket():
        pytest.skip("Docker is not installed")
    client = "luml-client:0.1.0"
    available = subprocess.run(
        ["docker", "image", "inspect", client, docker.SESSION_IMAGE],
        capture_output=True,
    )
    if available.returncode:
        pytest.skip("Docker or the runner images are unavailable")
    volume = f"luml-test-{uuid4().hex}"
    try:
        subprocess.run(
            [
                "docker",
                "run",
                "--rm",
                "-i",
                "--group-add",
                str(socket.stat().st_gid),
                "--mount",
                f"type=bind,source={socket},target={socket}",
                "--mount",
                f"type=volume,source={volume},target=/data",
                "--env",
                f"LUML_RUNNER_VOLUME={volume}",
                "--entrypoint",
                "python",
                client,
                "-I",
                "-",
            ],
            input=Path(__file__).with_name("docker_smoke.py").read_bytes(),
            check=True,
            timeout=60,
        )
    finally:
        subprocess.run(["docker", "volume", "rm", volume], check=True)


@pytest.mark.docker
def test_session_image_has_inspect_and_luml_skills() -> None:
    if not shutil.which("docker") or not Path(docker.SOCKET).is_socket():
        pytest.skip("Docker is not installed")
    available = subprocess.run(
        ["docker", "image", "inspect", docker.SESSION_IMAGE], capture_output=True
    )
    if available.returncode:
        pytest.skip("Docker or the session image is unavailable")

    def run_in_image(*command: str) -> str:
        return subprocess.run(
            ["docker", "run", "--rm", "--network=none", docker.SESSION_IMAGE, *command],
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        ).stdout

    run_in_image("luml-inspect", "--help")
    run_in_image("python", "-I", "-c", "import apsw")
    for package, skill in (("luml", "luml-sdk"), ("luml_api", "luml-api")):
        text = run_in_image("python", "-m", package, "skills", "show", skill)
        assert f"name: {skill}" in text.splitlines()


@pytest.mark.docker
async def test_session_image_runs_codex_tool_calls_in_code_mode() -> None:
    if not shutil.which("docker") or not Path(docker.SOCKET).is_socket():
        pytest.skip("Docker is not installed")
    available = subprocess.run(
        ["docker", "image", "inspect", docker.SESSION_IMAGE], capture_output=True
    )
    if available.returncode:
        pytest.skip("Docker or the session image is unavailable")
    requests: list[str] = []
    replies: list[Reply] = [
        Script('text(await tools.exec_command({cmd: "echo spawned-by-$((40+2))"}));'),
        "Done.",
    ]
    async with (
        responses(replies, requests, "test-key") as endpoint,
        asyncio.timeout(60),
    ):
        codex = await asyncio.create_subprocess_exec(
            *["docker", "run", "--rm", "--network", "host"],
            *["--env", "HOME=/tmp", "--env", "CODEX_API_KEY=test-key"],
            *[docker.SESSION_IMAGE, "codex", "exec", "--skip-git-repo-check"],
            "--dangerously-bypass-approvals-and-sandbox",
            *["-c", f"openai_base_url={endpoint}"],
            *["-c", "features.enable_request_compression=false"],
            *["-c", "features.plugins=false", "--cd", "/tmp", "Run it"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        assert await codex.wait() == 0
    assert not replies
    assert "spawned-by-42" in requests[1]


@pytest.mark.parametrize(
    ("output", "version"), [(None, "0.1.0"), ("9.9.9", "9.9.9"), ("unknown", None)]
)
async def test_default_image_reports_the_version_it_was_checked_with(
    engine: Engine,
    agent: Agent,
    monkeypatch: pytest.MonkeyPatch,
    output: str | None,
    version: str | None,
) -> None:
    engine.probe_output = output
    declare = AsyncMock(
        return_value=httpx2.Response(204, request=httpx2.Request("PUT", "http://test"))
    )
    monkeypatch.setattr(httpx2.AsyncClient, "put", declare)
    await agent.sweep()
    (call,) = declare.await_args_list
    report = dict(call.kwargs["json"])
    assert report.pop("sequence") > 0
    assert report == {
        "image": SESSION_IMAGE,
        "tested_version": "0.1.0",
        "login_names": [],
    } | ({"harness_version": version} if version else {})
    assert [probe["Image"] for probe in engine.probes] == [engine.default_image]
    images = docker.Images.load(agent.registry.root)
    assert images.current == engine.default_image
    assert images.verified == (("scripted", version) if version else None)
    assert not engine.containers
