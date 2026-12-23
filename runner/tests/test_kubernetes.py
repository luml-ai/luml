import asyncio
import json
import os
import pty
import shutil
import signal
import ssl
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx2
import psutil
import pytest
import yaml
from luml_prisma.messages import Message
from websockets.asyncio.client import connect
from websockets.asyncio.server import ServerConnection, serve
from websockets.sync.client import connect as sync_connect

import test_docker
import test_runner
from luml_runner_protocol import (
    SESSION_IMAGE,
    Control,
    Probe,
    Release,
    Resume,
    Steer,
    Workspace,
)
from luml_session_runner import kubernetes, runner
from luml_session_runner.redaction import Redactor
from test_runner import COMMAND, REPO, START, TEXTS, Agent
from test_session_images import PAIRED, SCRIPTED, TARGET, UPDATE, last_report

agent = test_runner.agent
engine = test_docker.engine
logs = test_runner.logs
gated_training = test_runner.gated_training

PODS = "/api/v1/namespaces/prisma-test/pods"
DIGEST = "@sha256:" + "a" * 64


class Cluster:
    def __init__(self) -> None:
        self.created: list[dict[str, Any]] = []
        self.pods: dict[str, dict[str, Any]] = {}
        self.processes: dict[str, tuple[subprocess.Popen[bytes], int]] = {}
        self.deleted: list[str] = []
        self.failure: str = ""
        self.version: str = "0.1.0"
        self.token: str = "cluster-only"
        self.digest: str = DIGEST

    def register(self, runtime: kubernetes.KubernetesRuntime) -> dict[str, Any]:
        pod: dict[str, Any] = {
            "metadata": {
                "name": runtime.name,
                "uid": str(uuid4()),
                "labels": runtime.labels.copy(),
            },
            "spec": {},
            "status": {"phase": "Running"},
        }
        self.pods[runtime.name] = pod
        return pod

    def close(self, name: str) -> None:
        if name in self.processes:
            process, master = self.processes.pop(name)
            process.kill()
            process.wait()
            os.close(master)

    def start(self, pod: dict[str, Any]) -> None:
        name = pod["metadata"]["name"]
        container = pod["spec"]["containers"][0]
        status = pod["status"]["containerStatuses"][0]
        if self.failure:
            pod["status"]["phase"] = "Pending"
            status["state"] = {"waiting": {"reason": self.failure}}
        elif not container.get("tty"):
            pod["status"]["phase"] = "Succeeded"
            status["state"] = {"terminated": {"exitCode": 0}}
        else:
            master, slave = pty.openpty()
            try:
                process = subprocess.Popen(
                    [*container["command"], *container.get("args", [])],
                    cwd=container["workingDir"],
                    env={item["name"]: item["value"] for item in container["env"]},
                    stdin=slave,
                    stdout=slave,
                    stderr=slave,
                    start_new_session=True,
                )
            finally:
                os.close(slave)
            self.processes[name] = process, master

    def request(self, request: httpx2.Request) -> httpx2.Response:
        assert request.url.scheme == "https"
        assert request.url.host == "10.0.0.1"
        assert request.url.port == 6443
        assert request.headers["authorization"] == f"Bearer {self.token}"
        assert request.url.path.startswith(PODS)
        target = request.url.path.removeprefix(PODS)
        if request.method == "POST":
            assert not target
            pod = json.loads(request.content)
            self.created.append(pod)
            name = pod["metadata"]["name"]
            if name in self.pods:
                return httpx2.Response(409)
            if self.failure == "deny":
                return httpx2.Response(403, text="private diagnostic")
            container = pod["spec"]["containers"][0]
            pod["metadata"]["uid"] = str(uuid4())
            pod["status"] = {
                "phase": "Running",
                "containerStatuses": [
                    {
                        "name": container["name"],
                        "imageID": container["image"].rsplit(":", 1)[0] + self.digest,
                        "state": {"running": {}},
                    }
                ],
            }
            self.pods[name] = pod
            self.start(pod)
            return httpx2.Response(201, json=pod | {"status": {"phase": "Pending"}})
        if not target:
            assert request.url.params["labelSelector"]
            return httpx2.Response(200, json={"items": list(self.pods.values())})
        name, _, action = target[1:].partition("/")
        if name not in self.pods:
            return httpx2.Response(404)
        pod = self.pods[name]
        if request.method == "DELETE":
            body = json.loads(request.content)
            assert body["preconditions"]["uid"] == pod["metadata"]["uid"]
            self.close(name)
            self.deleted.append(name)
            del self.pods[name]
            return httpx2.Response(200)
        if action == "log":
            return httpx2.Response(200, text=self.version + "\n")
        if pod["status"]["phase"] == "Pending" and not self.failure:
            pod["status"]["phase"] = "Running"
            return httpx2.Response(200, json=pod | {"status": {"phase": "Pending"}})
        if name in self.processes and self.processes[name][0].poll() is not None:
            pod["status"]["phase"] = "Succeeded"
        return httpx2.Response(200, json=pod)


@pytest.fixture
def cluster(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Cluster]:
    api = Cluster()
    account = tmp_path / "serviceaccount"
    account.mkdir()
    (account / "namespace").write_text("prisma-test\n")
    (account / "token").write_text(api.token)
    monkeypatch.setattr(kubernetes, "SERVICE_ACCOUNT", account)
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.0.0.1")
    monkeypatch.setenv("KUBERNETES_SERVICE_PORT_HTTPS", "6443")
    monkeypatch.setenv("LUML_RUNNER_RUNTIME", "kubernetes")
    monkeypatch.delenv("LUML_RUNNER_SESSION_IMAGE", raising=False)
    monkeypatch.setenv("LUML_RUNNER_VOLUME", "prisma-data")
    monkeypatch.setenv("LUML_RUNNER_SERVICE_ACCOUNT", "prisma-client")
    monkeypatch.setenv("LUML_PRISMA_PAIRING_KEY", "pair_test")
    context = ssl.create_default_context()
    monkeypatch.setattr(
        kubernetes.ssl, "create_default_context", Mock(return_value=context)
    )
    monkeypatch.setattr(
        httpx2.Client,
        "_init_transport",
        Mock(return_value=httpx2.MockTransport(api.request)),
    )
    yield api
    for name in list(api.processes):
        api.close(name)


async def test_session_isolation_restart_controls_and_log(
    cluster: Cluster, agent: Agent, logs: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    agent.queue.harness.secrets = {"PRIVATE": "only-inside"}
    second = Workspace(key="library", parent=REPO.key)
    start = START.model_copy(update={"workspaces": [REPO, second], "texts": TEXTS})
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
    execute = Mock(return_value=b"")
    monkeypatch.setattr(kubernetes.KubernetesRuntime, "execute", execute)
    async with asyncio.timeout(10):
        first = asyncio.create_task(agent.send(start, run))
        await agent.next("started")
        await agent.next("question")
        (pod,) = cluster.created
        assert {registry.agent_id.hex, run.hex} <= set(
            pod["metadata"]["labels"].values()
        )
        spec = pod["spec"]
        assert spec["restartPolicy"] == "Never"
        assert spec["serviceAccountName"] == "prisma-client"
        assert spec["automountServiceAccountToken"] is False
        assert not spec.get("hostPID")
        assert not spec.get("hostNetwork")
        assert spec["securityContext"]["runAsNonRoot"]
        assert "runAsUser" not in spec["securityContext"]
        assert spec["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
        (volume,) = spec["volumes"]
        assert volume["persistentVolumeClaim"]["claimName"] == "prisma-data"
        (container,) = spec["containers"]
        assert container["stdin"]
        assert container["tty"]
        assert container["workingDir"] == str(registry.path(REPO.key))
        security = container["securityContext"]
        assert security["allowPrivilegeEscalation"] is False
        assert security["capabilities"]["drop"] == ["ALL"]
        assert not security.get("privileged")
        assert "runAsUser" not in security
        for secret in ("pair_test", "cluster-only", "only-inside", "work_test"):
            assert secret not in str(pod)
        paths = {
            folder,
            folder / "skills",
            agent.queue.harness.memory,
            registry.path(REPO.key),
            registry.path(second.key),
        }
        mounts = container["volumeMounts"]
        assert {Path(m["mountPath"]) for m in mounts} == paths
        for mount in mounts:
            path = Path(mount["mountPath"])
            assert mount["name"] == volume["name"]
            assert mount["subPath"] == str(path.relative_to(registry.directory))
            assert mount.get("readOnly", False) == (path == folder / "skills")
        await agent.send(Control(session_id=run, action="interrupt"))
        await agent.next("interrupted")
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        cluster.token = "rotated"
        (kubernetes.SERVICE_ACCOUNT / "token").write_text(cluster.token)
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(agent.send(Probe(session_id=run), run))
            await asyncio.sleep(0)
            await agent.send(Resume(session_id=run, input="Continue"))
            await agent.next("resumed")
            await agent.send(Steer(session_id=run, text="Use holdout"))
            await agent.send(Resume(session_id=run, input="June"))
            await agent.next("resumed")
            await agent.next("read")
            assert (await agent.next("ended"))["status"] == "succeeded"
    assert "STOP" in str(execute.call_args_list[0])
    assert "CONT" in str(execute.call_args_list[-1])
    assert len(cluster.created) == len(cluster.deleted) == 1
    assert not folder.exists()
    assert "[REDACTED:PRIVATE]" in logs[-1]
    assert "only-inside" not in logs[-1]
    assert "Direction: Use holdout" in logs[-1]


async def test_harness_login_reaches_the_session_only_through_the_launch_file(
    cluster: Cluster, agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent.queue.harness.name = "claude"
    agent.queue.harness.secrets = {"PRIVATE": "only-inside"}
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "machine-token")
    launched: list[tuple[dict[str, str], list[str]]] = []
    create = kubernetes.KubernetesRuntime.create

    def capture(
        runtime: kubernetes.KubernetesRuntime,
        container: dict[str, object],
        *,
        probe: bool = False,
    ) -> object:
        launched.append(json.loads((runtime.folder / "launch.json").read_text()))
        return create(runtime, container, probe=probe)

    monkeypatch.setattr(kubernetes.KubernetesRuntime, "create", capture)
    cluster.failure = "ErrImagePull"
    await agent.send(test_runner.CLAUDE)
    assert "ErrImagePull" in str((await agent.next("ended"))["reason"])
    [[environment, command]] = launched
    assert environment["ANTHROPIC_AUTH_TOKEN"] == "machine-token"
    assert environment["PRIVATE"] == "only-inside"
    assert "/usr/local/bin/claude" in command
    assert "machine-token" not in str(cluster.created)


@pytest.mark.parametrize("exit_code", [0, 3])
async def test_command_pod_has_only_its_workspace_and_session(
    cluster: Cluster,
    agent: Agent,
    logs: list[str],
    monkeypatch: pytest.MonkeyPatch,
    exit_code: int,
) -> None:
    agent.queue.harness.name = "claude"
    agent.queue.harness.secrets = {"PRIVATE": "a$(HOME)$$b"}
    monkeypatch.setenv("ANTHROPIC_API_KEY", "machine-key")
    command = COMMAND.model_copy(
        update={
            "command": "test -t 0 && test \"$PRIVATE\" = 'a$(HOME)$$b'"
            ' && test -z "${ANTHROPIC_API_KEY:-}"'
            f' && test "$GIT_COMMITTER_EMAIL" = {test_runner.IDENTITY.email}'
            ' && echo "$PRIVATE" && echo metric=5'
            f"; exit {exit_code}",
            "git_identity": test_runner.IDENTITY,
        }
    )
    async with asyncio.timeout(10):
        await agent.send(command)
    result = await agent.next("ended")
    if exit_code:
        assert result["reason"] == "Process exited with status 3"
    else:
        assert result["report"] == {"metric": 5}
    assert "[REDACTED:PRIVATE]" in logs[-1]
    assert "a$(HOME)$$b" not in str(cluster.created) + logs[-1]
    assert len(cluster.created[0]["spec"]["containers"][0]["volumeMounts"]) == 2
    assert not cluster.pods


@pytest.mark.parametrize("failure", ["deny", "ErrImagePull", "ImagePullBackOff"])
async def test_failed_launch_cleans_up_and_hides_api_diagnostics(
    cluster: Cluster, agent: Agent, failure: str
) -> None:
    cluster.failure = failure
    async with asyncio.timeout(5):
        await agent.send(START)
    result = await agent.next("ended")
    assert result["status"] == "failed"
    assert "private diagnostic" not in str(result)
    assert ("403" if failure == "deny" else failure) in str(result["reason"])
    assert not cluster.pods


@pytest.mark.parametrize("client", [False, True])
@pytest.mark.parametrize("failure", ["timeout", "overload", "denied", "offline"])
async def test_image_probe_read_outage_does_not_repeat_the_pod(
    cluster: Cluster,
    agent: Agent,
    monkeypatch: pytest.MonkeyPatch,
    client: bool,
    failure: str,
) -> None:
    handle = httpx2.MockTransport.handle_request
    attempts = 0

    def interrupt(
        transport: httpx2.MockTransport, request: httpx2.Request
    ) -> httpx2.Response:
        nonlocal attempts
        logs = request.url.path.endswith("/log")
        if cluster.pods and request.method == "GET" and logs == (failure == "overload"):
            attempts += 1
            if failure == "offline":
                return httpx2.Response(503)
            if failure == "denied":
                return httpx2.Response(403)
            if attempts == 1:
                if failure == "overload":
                    return httpx2.Response(429)
                raise httpx2.ReadTimeout("Lost pod status", request=request)
        return handle(transport, request)

    folder = agent.registry.root / "sessions" / uuid4().hex
    runtime = kubernetes.KubernetesRuntime(folder)

    def verify() -> None:
        if client:
            passed, output, pin = runtime.check_client(TARGET)
            assert passed
            assert output.strip() == cluster.version
        else:
            pin, version = runtime.check_image(TARGET, "scripted")
            assert version == ("scripted", cluster.version)
        assert pin
        assert pin.endswith(DIGEST)

    with monkeypatch.context() as probe:
        probe.setattr(httpx2.MockTransport, "handle_request", interrupt)
        if failure in ("denied", "offline"):
            with pytest.raises(kubernetes.StatusError):
                await asyncio.to_thread(verify)
            assert attempts == (1 if failure == "denied" else 3)
        else:
            await asyncio.to_thread(verify)
            assert attempts == 2
    assert len(cluster.created) == len(cluster.deleted) == 1
    assert not cluster.pods


@pytest.mark.parametrize("checking_image", [False, True])
async def test_stop_removes_a_pending_pod_without_waiting_for_startup(
    cluster: Cluster,
    agent: Agent,
    monkeypatch: pytest.MonkeyPatch,
    checking_image: bool,
) -> None:
    if checking_image:
        monkeypatch.setenv("LUML_RUNNER_SESSION_IMAGE", TARGET)
    cluster.failure = "Unschedulable"
    run = uuid4()
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        work = tasks.create_task(agent.send(START, run))
        while not cluster.pods and not work.done():
            await asyncio.sleep(0.01)
        (pod,) = cluster.pods.values()
        assert pod["status"]["phase"] == "Pending"
        assert bool(pod["spec"]["containers"][0].get("tty")) != checking_image
        tasks.create_task(agent.send(Control(action="stop", session_id=run)))
        done, _ = await asyncio.wait([work], timeout=3)
        cluster.failure = ""
        if not done:
            pod["status"]["phase"] = "Failed"
    assert done
    assert (await agent.next("ended"))["status"] == "stopped"
    assert agent.events.empty()
    assert len(cluster.created) == 1
    assert cluster.deleted == [pod["metadata"]["name"]]
    assert not cluster.pods


async def test_stop_does_not_wait_for_another_sessions_image_probe(
    cluster: Cluster, agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUML_RUNNER_SESSION_IMAGE", TARGET)
    cluster.failure = "Unschedulable"
    first, second = uuid4(), uuid4()
    other = REPO.model_copy(update={"key": "other"})
    start = START.model_copy(update={"workspaces": [other]})
    entering = threading.Event()
    launch = kubernetes.KubernetesRuntime.start

    def launching(
        runtime: kubernetes.KubernetesRuntime, cwd: Path, command: list[str]
    ) -> None:
        if runtime.folder.name == second.hex:
            entering.set()
        launch(runtime, cwd, command)

    monkeypatch.setattr(kubernetes.KubernetesRuntime, "start", launching)
    async with asyncio.timeout(12), asyncio.TaskGroup() as tasks:
        original = tasks.create_task(agent.send(START, first))
        while not cluster.pods and not original.done():
            await asyncio.sleep(0.01)
        (probe,) = cluster.pods.values()
        assert probe["status"]["phase"] == "Pending"
        try:
            waiting = tasks.create_task(agent.send(start, second))
            while not entering.is_set() and not waiting.done():
                await asyncio.sleep(0.01)
            assert entering.is_set()
            tasks.create_task(agent.send(Control(action="stop", session_id=second)))
            done, _ = await asyncio.wait([waiting], timeout=3)
            assert not original.done()
            assert list(cluster.pods.values()) == [probe]
        finally:
            tasks.create_task(agent.send(Control(action="stop", session_id=first)))
    cluster.failure = ""
    assert done
    assert (await agent.next("ended"))["status"] == "stopped"
    assert (await agent.next("ended"))["status"] == "stopped"
    assert agent.events.empty()
    assert cluster.created == [probe]
    assert not cluster.pods


async def test_cancelled_while_offline_stops_before_release(
    cluster: Cluster, agent: Agent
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
        assert cluster.pods
        await agent.sweep()
        assert not cluster.pods
        assert not folder.exists()
        assert agent.registry.path(REPO.key).exists()
        await agent.send(Release(keys=[REPO.key]))
        assert not agent.registry.path(REPO.key).exists()


async def test_restart_recovers_a_scheduling_pod_without_starting_another(
    cluster: Cluster, agent: Agent
) -> None:
    runtime = kubernetes.KubernetesRuntime(
        agent.registry.root / "sessions" / uuid4().hex
    )
    pod = cluster.register(runtime)
    pod["status"]["phase"] = "Pending"
    runtime.folder.mkdir(parents=True)
    starting = asyncio.create_task(
        asyncio.to_thread(runtime.start, runtime.folder, ["/bin/false"])
    )
    await asyncio.sleep(1)
    # A running pod cannot take signals before its supervisor starts the session.
    assert not starting.done()
    (runtime.folder / kubernetes.STARTED).write_text("2")
    await asyncio.wait_for(starting, 5)
    assert runtime.running()
    assert not cluster.created
    assert not (runtime.folder / "launch.json").exists()
    await runtime.stop()
    assert not cluster.pods


def test_supervisor_ends_cleanly_when_its_pod_is_deleted(tmp_path: Path) -> None:
    folder = tmp_path / "session"
    folder.mkdir()
    (folder / "secret-names.json").write_text("[]")
    (folder / "launch.json").write_text(json.dumps([{}, ["sleep", "60"]]))
    master, slave = pty.openpty()
    try:
        supervisor = subprocess.Popen(
            [sys.executable, "-I", "-m", "luml_session_runner.kubernetes", folder],
            stdin=slave,
            stdout=slave,
            stderr=slave,
        )
    finally:
        os.close(slave)
    try:
        started = folder / kubernetes.STARTED
        deadline = time.monotonic() + 10
        while not started.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        worker = int(started.read_text())
        supervisor.send_signal(signal.SIGTERM)
        assert supervisor.wait(timeout=5) == 0
        assert not psutil.pid_exists(worker)
        assert not (folder / "exit").exists()
    finally:
        supervisor.kill()
        supervisor.wait()
        os.close(master)


@pytest.mark.parametrize("setting", ["hostPID", "shareProcessNamespace"])
async def test_cannot_signal_in_a_shared_pid_namespace(
    cluster: Cluster, agent: Agent, setting: str
) -> None:
    runtime = kubernetes.KubernetesRuntime(
        agent.registry.root / "sessions" / uuid4().hex
    )
    cluster.register(runtime)["spec"][setting] = True
    with pytest.raises(ValueError, match="private PID namespace"):
        await runtime.send_signal(signal.SIGSTOP)


@pytest.mark.usefixtures("gated_training")
async def test_stop_does_not_wait_for_training(cluster: Cluster, agent: Agent) -> None:
    run = uuid4()
    agent.scenarios({"steps": [{"delay": 7200}]})
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START, run))
        await agent.next("started")
        while not (agent.registry.root / "sessions" / run.hex / "training").exists():
            await asyncio.sleep(0.01)
        await agent.send(Control(session_id=run, action="stop"))
        assert (await agent.next("ended"))["status"] == "stopped"
    assert not cluster.pods


async def test_sweep_only_touches_pods_marked_for_this_client_and_session(
    cluster: Cluster, agent: Agent
) -> None:
    directory = agent.registry.root / "sessions"
    orphan = kubernetes.KubernetesRuntime(directory / uuid4().hex)
    cluster.register(orphan)
    for label in (kubernetes.CLIENT, kubernetes.SESSION):
        foreign = kubernetes.KubernetesRuntime(directory / uuid4().hex)
        pod = cluster.register(foreign)
        pod["metadata"]["labels"][label] = uuid4().hex
        foreign.folder.mkdir(parents=True)
        (foreign.folder / "message.json").write_text("{}")
        assert not foreign.running()
        with pytest.raises(ValueError, match="not running"):
            await foreign.send_signal(signal.SIGSTOP)
    other = kubernetes.KubernetesRuntime(directory / uuid4().hex)
    cluster.register(other)["metadata"].pop("labels")
    await agent.sweep()
    probes = {pod["metadata"]["name"] for pod in cluster.created}
    assert [name for name in cluster.deleted if name not in probes] == [orphan.name]
    assert len(cluster.pods) == 3


async def test_daily_sweep_spares_the_running_version_check(
    cluster: Cluster, agent: Agent
) -> None:
    directory = agent.registry.root / "sessions"
    orphan = kubernetes.KubernetesRuntime(directory / uuid4().hex)
    check = kubernetes.KubernetesRuntime(directory / uuid4().hex)
    for runtime in (orphan, check):
        cluster.register(runtime)
    sweep = runner.Sweep()
    sweep.version_check = check.folder.name
    sweep.reported_setup = agent.queue.harness.setup
    await sweep(agent.queue.harness, [])
    assert cluster.deleted == [orphan.name]
    assert check.name in cluster.pods


@pytest.mark.parametrize("volume", ["", "../data", "/data", "my_PVC", "a..b"])
async def test_invalid_claim_never_falls_back_to_local_execution(
    cluster: Cluster, agent: Agent, monkeypatch: pytest.MonkeyPatch, volume: str
) -> None:
    monkeypatch.setenv("LUML_RUNNER_VOLUME", volume)
    await agent.send(START)
    result = await agent.next("ended")
    assert result["status"] == "failed"
    assert "LUML_RUNNER_VOLUME" in str(result["reason"])
    assert not cluster.created


def test_rejects_redirected_mounts(cluster: Cluster, agent: Agent) -> None:
    folder = agent.registry.root / "sessions" / uuid4().hex
    folder.mkdir(parents=True)
    (folder / "skills").symlink_to(agent.registry.directory, target_is_directory=True)
    memory = agent.queue.harness.memory
    memory.mkdir()
    runtime = kubernetes.KubernetesRuntime(folder, [], memory)
    with pytest.raises(ValueError, match="subpath"):
        runtime.start(folder, ["/bin/true"])
    assert not cluster.created


async def test_unreadable_version_keeps_the_release_image(
    cluster: Cluster, agent: Agent
) -> None:
    harness = agent.queue.harness
    harness.setup = {"paired_at": PAIRED}
    harness.secrets = {"PRIVATE": "only-inside"}
    cluster.version = "unknown"
    with pytest.raises(ValueError, match="Could not read the scripted version"):
        await agent.queue.handlers[UPDATE.type](harness, UPDATE)
    assert not cluster.pods
    probe = cluster.created[0]["spec"]
    assert not probe.get("volumes")
    assert not probe["automountServiceAccountToken"]
    assert "only-inside" not in str(probe)
    container = probe["containers"][0]
    assert container["image"] == TARGET
    assert container["imagePullPolicy"] == "Always"
    assert container["command"][-1] == "--version"
    await agent.send(COMMAND)
    assert (await agent.next("ended"))["status"] == "succeeded"
    assert (
        cluster.created[-1]["spec"]["containers"][0]["image"]
        == kubernetes.SESSION_IMAGE
    )


async def test_update_does_not_replace_a_parked_sessions_image(
    cluster: Cluster, agent: Agent, logs: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUML_RUNNER_WAIT_SECONDS", "0")
    harness = agent.queue.harness
    harness.setup = {"paired_at": PAIRED}
    agent.scenarios(
        {"steps": [{"delay": 0, "ask": {"kind": "question", "text": "Which?"}}]}
    )
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START.model_copy(update={"texts": TEXTS}), run))
        await agent.next("started")
        await agent.next("question")
        while cluster.pods:
            await asyncio.sleep(0.01)
        (folder / "home" / "note").write_text("saved")
        cluster.digest = "@sha256:" + "b" * 64
        cluster.version = "0.2.0"
        for _ in range(2):
            await agent.queue.handlers[UPDATE.type](harness, UPDATE)
        answer = Resume(session_id=run, input="February")
        answer_id = uuid4()
        await agent.send(answer, answer_id)
        await agent.send(answer, answer_id)
        await agent.next("resumed")
        assert (folder / "home" / "note").read_text() == "saved"
        assert (await agent.next("ended"))["status"] == "succeeded"
    assert logs[-1].count("February") == 1
    assert not cluster.pods
    first, probe, replacement = (
        pod["spec"]["containers"][0] for pod in cluster.created
    )
    assert probe["image"] == TARGET
    assert first["volumeMounts"] == replacement["volumeMounts"]
    assert replacement["image"] == "luml-session" + DIGEST
    declare = AsyncMock(
        return_value=httpx2.Response(204, request=httpx2.Request("PUT", "http://test"))
    )
    monkeypatch.setattr(httpx2.AsyncClient, "put", declare)
    await agent.sweep()
    declare.assert_awaited_once()
    assert last_report(declare) == {
        "image": TARGET,
        "harness_version": "0.2.0",
        **SCRIPTED,
    }
    agent.scenarios({"steps": []})
    await agent.send(COMMAND)
    assert (await agent.next("ended"))["status"] == "succeeded"
    current = cluster.created[-1]["spec"]["containers"][0]["image"]
    assert current == TARGET.rsplit(":", 1)[0] + cluster.digest


async def test_unresolved_tag_cannot_replace_the_selected_image(
    cluster: Cluster, agent: Agent
) -> None:
    harness = agent.queue.harness
    harness.setup = {"paired_at": PAIRED}
    cluster.digest = ""
    with pytest.raises(ValueError, match="digest"):
        await agent.queue.handlers[UPDATE.type](harness, UPDATE)
    assert not cluster.pods


def local_socket[Socket](
    connector: Callable[..., Socket], port: int
) -> Callable[..., Socket]:
    def open_socket(uri: str, **kwargs: object) -> Socket:
        assert uri.startswith("wss://10.0.0.1:6443/")
        assert isinstance(kwargs.pop("ssl"), ssl.SSLContext)
        return connector(
            uri.replace("wss://10.0.0.1:6443", f"ws://127.0.0.1:{port}"), **kwargs
        )

    return open_socket


@pytest.mark.parametrize("readonly", [True, False])
async def test_pod_attach_channels_and_split_secret_filter(
    cluster: Cluster, agent: Agent, monkeypatch: pytest.MonkeyPatch, readonly: bool
) -> None:
    runtime = kubernetes.KubernetesRuntime(
        agent.registry.root / "sessions" / uuid4().hex
    )
    cluster.register(runtime)
    terminal = runner.Terminal(runtime, Redactor({"PRIVATE": "only-inside"}))
    typed: list[str | bytes] = []
    viewer = AsyncMock()
    written = asyncio.Event()

    async def attach(socket: ServerConnection) -> None:
        assert socket.request
        assert socket.request.headers["Authorization"] == f"Bearer {cluster.token}"
        assert socket.subprotocol == "v5.channel.k8s.io"
        url = urlsplit(socket.request.path)
        assert url.path == f"{PODS}/{runtime.name}/attach"
        assert parse_qs(url.query) == {
            "container": ["session"],
            "stdin": [str(not readonly).lower()],
            "stdout": ["true"],
            "tty": ["true"],
        }
        await socket.send(b"\x01key=only-")
        await socket.send(b"\x01inside\r\n")
        await socket.send(b'\x03{"status":"Success"}')
        await written.wait()
        if not readonly:
            typed.extend([await socket.recv(), await socket.recv()])

    async with (
        asyncio.timeout(5),
        serve(attach, "127.0.0.1", 0, subprotocols=[kubernetes.PROTOCOL]) as server,
    ):
        port = next(iter(server.sockets)).getsockname()[1]
        monkeypatch.setattr(kubernetes, "connect", local_socket(connect, port))
        async with runtime.attach(readonly=readonly) as (output, write, resize):
            await write(b"answer\r")
            if not readonly:
                await resize(100, 30)
            written.set()
            await terminal.stream(viewer, output)
    assert (
        "".join(call.args[0] for call in viewer.send.await_args_list)
        == "key=[REDACTED:PRIVATE]\r\n"
    )
    assert typed == (
        [] if readonly else [b"\x00answer\r", b'\x04{"Width": 100, "Height": 30}']
    )


@pytest.mark.parametrize("code", [0, 7])
async def test_pod_exec_uses_argv_and_checks_status(
    cluster: Cluster, agent: Agent, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    runtime = kubernetes.KubernetesRuntime(
        agent.registry.root / "sessions" / uuid4().hex
    )
    cluster.register(runtime)
    command = ["printf", "a & b"]

    async def execute(socket: ServerConnection) -> None:
        assert socket.request
        assert socket.request.headers["Authorization"] == f"Bearer {cluster.token}"
        assert socket.subprotocol == "v5.channel.k8s.io"
        url = urlsplit(socket.request.path)
        assert url.path == f"{PODS}/{runtime.name}/exec"
        assert parse_qs(url.query) == {
            "container": ["session"],
            "command": command,
            "stdout": ["true"],
            "stderr": ["true"],
        }
        await socket.send(b"\x01a & b")
        status = (
            {"status": "Success"}
            if not code
            else {
                "status": "Failure",
                "message": "private diagnostic",
                "details": {"causes": [{"reason": "ExitCode", "message": str(code)}]},
            }
        )
        await socket.send(b"\x03" + json.dumps(status).encode())

    async with (
        asyncio.timeout(5),
        serve(execute, "127.0.0.1", 0, subprotocols=[kubernetes.PROTOCOL]) as server,
    ):
        port = next(iter(server.sockets)).getsockname()[1]
        monkeypatch.setattr(
            kubernetes, "sync_connect", local_socket(sync_connect, port)
        )
        if code:
            with pytest.raises(
                ValueError, match="^Kubernetes command exited with status 7$"
            ):
                await asyncio.to_thread(runtime.execute, command)
        else:
            assert await asyncio.to_thread(runtime.execute, command) == b"a & b"


def test_deployment_uses_a_shared_claim_and_namespace_permissions() -> None:
    example = Path(__file__).parents[1] / "start-kubernetes.yaml"
    resources = {doc["kind"]: doc for doc in yaml.safe_load_all(example.read_text())}
    deployment = resources["Deployment"]["spec"]
    assert deployment["replicas"] == 1
    assert deployment["strategy"]["type"] == "Recreate"
    spec = deployment["template"]["spec"]
    assert spec["securityContext"]["runAsNonRoot"]
    assert "runAsUser" not in spec["securityContext"]
    assert spec["securityContext"]["fsGroup"] == 0
    (client,) = spec["containers"]
    assert client["securityContext"]["allowPrivilegeEscalation"] is False
    assert client["securityContext"]["capabilities"]["drop"] == ["ALL"]
    assert "runAsUser" not in client["securityContext"]
    env = {item["name"]: item for item in client["env"]}
    assert env["LUML_RUNNER_RUNTIME"]["value"] == "kubernetes"
    assert env["LUML_RUNNER_SESSION_IMAGE"]["value"].endswith(kubernetes.SESSION_IMAGE)
    assert env["LUML_PRISMA_PAIRING_KEY"]["valueFrom"]["secretKeyRef"]["key"]
    login = env["ANTHROPIC_API_KEY"]["valueFrom"]["secretKeyRef"]
    assert login == {"name": "luml-prisma", "key": "harness-login"}
    assert "--harness-name" in client["args"]
    assert client["args"][client["args"].index("--harness-name") + 1] == "claude"
    account = env["LUML_RUNNER_SERVICE_ACCOUNT"]["valueFrom"]["fieldRef"]
    assert account["fieldPath"] == "spec.serviceAccountName"
    claim = resources["PersistentVolumeClaim"]
    assert claim["spec"]["accessModes"] == ["ReadWriteMany"]
    assert env["LUML_RUNNER_VOLUME"]["value"] == claim["metadata"]["name"]
    (volume,) = spec["volumes"]
    assert volume["persistentVolumeClaim"]["claimName"] == claim["metadata"]["name"]
    assert client["volumeMounts"] == [{"name": volume["name"], "mountPath": "/data"}]
    binding = resources["RoleBinding"]
    assert binding["roleRef"]["name"] == resources["Role"]["metadata"]["name"]
    assert binding["subjects"][0]["name"] == spec["serviceAccountName"]
    assert spec["serviceAccountName"] == resources["ServiceAccount"]["metadata"]["name"]
    permissions = {
        resource: set(rule["verbs"])
        for rule in resources["Role"]["rules"]
        for resource in rule["resources"]
    }
    assert permissions == {
        "pods": {"create", "get", "list", "delete"},
        "pods/log": {"get"},
        "pods/exec": {"get", "create"},
        "pods/attach": {"get", "create"},
        "deployments": {"get", "patch"},
        # The guard Job of a client image change.
        "jobs": {"create", "get", "list", "delete"},
    }
    (jobs,) = (r for r in resources["Role"]["rules"] if "jobs" in r["resources"])
    assert jobs["apiGroups"] == ["batch"]
    # Client image changes: only the client's own Deployment, found by name.
    (own,) = (r for r in resources["Role"]["rules"] if "deployments" in r["resources"])
    name = resources["Deployment"]["metadata"]["name"]
    assert own["apiGroups"] == ["apps"]
    assert own["resourceNames"] == [name]
    assert env["LUML_RUNNER_DEPLOYMENT"]["value"] == name
    pod = env["LUML_RUNNER_POD"]["valueFrom"]["fieldRef"]
    assert pod["fieldPath"] == "metadata.name"


async def test_registry_image_is_checked_before_first_use(
    cluster: Cluster, agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUML_RUNNER_SESSION_IMAGE", TARGET)
    await agent.send(COMMAND)
    assert (await agent.next("ended"))["status"] == "succeeded"
    probe, command = (pod["spec"]["containers"][0] for pod in cluster.created)
    assert probe["image"] == TARGET
    assert probe["command"][-1] == "--version"
    assert command["image"] == TARGET.rsplit(":", 1)[0] + DIGEST
    assert not cluster.pods


@pytest.mark.kubernetes
def test_client_launches_a_real_pod() -> None:
    cli = shutil.which("kubectl") or shutil.which("oc")
    client = os.getenv("LUML_KUBERNETES_TEST_CLIENT")
    if not cli or not client:
        pytest.skip(
            "Set LUML_KUBERNETES_TEST_CLIENT to the test client pod or deployment"
        )
    target = [
        f"--{option}={value}"
        for option in ("context", "namespace")
        if (value := os.getenv(f"LUML_KUBERNETES_TEST_{option.upper()}"))
    ]
    subprocess.run(
        [cli, *target, "exec", "-i", client, "-c", "client", "--", "python", "-I", "-"],
        input=Path(__file__).with_name("kubernetes_smoke.py").read_bytes(),
        check=True,
        timeout=400,
    )


@pytest.mark.parametrize(
    ("output", "version"), [("0.1.0", "0.1.0"), ("9.9.9", "9.9.9"), ("unknown", None)]
)
async def test_default_image_reports_the_version_it_was_checked_with(
    cluster: Cluster,
    agent: Agent,
    monkeypatch: pytest.MonkeyPatch,
    output: str,
    version: str | None,
) -> None:
    cluster.version = output
    declare = AsyncMock(
        return_value=httpx2.Response(204, request=httpx2.Request("PUT", "http://test"))
    )
    monkeypatch.setattr(httpx2.AsyncClient, "put", declare)
    await agent.sweep()
    declare.assert_awaited_once()
    assert last_report(declare) == {"image": SESSION_IMAGE, **SCRIPTED} | (
        {"harness_version": version} if version else {}
    )
    [probe] = cluster.created
    assert probe["spec"]["containers"][0]["command"][-1] == "--version"
    images = kubernetes.Images.load(agent.registry.root)
    if version:
        assert images.current == "luml-session" + DIGEST
        assert images.verified == ("scripted", version)
    else:
        assert (images.current, images.verified) == (None, None)
    assert not cluster.pods


@pytest.mark.parametrize("changed", [False, True])
@pytest.mark.parametrize("crash", [False, True])
async def test_refresh_selects_a_new_digest_and_keeps_an_unchanged_one(
    cluster: Cluster,
    agent: Agent,
    changed: bool,
    crash: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = agent.queue.harness
    harness.setup = {"paired_at": PAIRED}
    update = agent.queue.handlers[UPDATE.type]
    if crash:
        save = kubernetes.Images.save

        def stop_after_save(selection: kubernetes.Images, root: Path) -> None:
            save(selection, root)
            raise OSError("Client stopped")

        with monkeypatch.context() as patch:
            patch.setattr(kubernetes.Images, "save", stop_after_save)
            with pytest.raises(OSError, match="Client stopped"):
                await update(harness, UPDATE)
    else:
        await update(harness, UPDATE)
    repository = TARGET.rsplit(":", 1)[0]
    parked = agent.registry.root / "sessions" / uuid4().hex
    parked.mkdir(parents=True)
    if changed:
        cluster.digest = "@sha256:" + "c" * 64
    await update(harness, UPDATE)
    assert kubernetes.Images.load(agent.registry.root).current == repository + DIGEST
    await update(harness, Message(uuid4(), UPDATE.type, UPDATE.key, UPDATE.content))
    probes = [pod["spec"]["containers"][0]["image"] for pod in cluster.created]
    assert probes == [TARGET, TARGET]
    images = kubernetes.Images.load(agent.registry.root)
    assert images.image == TARGET
    assert images.current == repository + cluster.digest
    expected = {repository + DIGEST: {parked.name}} if changed else {}
    assert images.retired == expected


@pytest.mark.parametrize("version", ["0.1.0", "0.2.0"])
async def test_changed_deployment_image_is_selected_at_client_start(
    cluster: Cluster,
    agent: Agent,
    monkeypatch: pytest.MonkeyPatch,
    version: str,
) -> None:
    declare = AsyncMock(
        return_value=httpx2.Response(204, request=httpx2.Request("PUT", "http://test"))
    )
    monkeypatch.setattr(httpx2.AsyncClient, "put", declare)
    await agent.sweep()
    root = agent.registry.root
    assert kubernetes.Images.load(root).configured == SESSION_IMAGE
    monkeypatch.setenv("LUML_RUNNER_SESSION_IMAGE", TARGET)
    cluster.version = version
    cluster.digest = "@sha256:" + "c" * 64
    await agent.sweep()
    images = kubernetes.Images.load(root)
    assert images.configured == TARGET
    assert cluster.created[-1]["spec"]["containers"][0]["image"] == TARGET
    assert images.image == TARGET
    assert images.current == TARGET.rsplit(":", 1)[0] + cluster.digest
    assert last_report(declare) == {
        "image": TARGET,
        "harness_version": version,
        **SCRIPTED,
    }
    probes = len(cluster.created)
    await agent.sweep()
    assert len(cluster.created) == probes


async def test_unchanged_deployment_image_keeps_the_platform_choice(
    cluster: Cluster, agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUML_RUNNER_SESSION_IMAGE", "registry.example.com/session")
    harness = agent.queue.harness
    harness.setup = {"paired_at": PAIRED}
    await agent.sweep()
    await agent.queue.handlers[UPDATE.type](harness, UPDATE)
    probes = len(cluster.created)
    await agent.sweep()
    images = kubernetes.Images.load(agent.registry.root)
    assert images.image == TARGET
    assert images.configured == "registry.example.com/session"
    assert len(cluster.created) == probes


def test_pin_keeps_a_registry_port_of_an_untagged_reference() -> None:
    pod = {"status": {"containerStatuses": [{"name": "session", "imageID": DIGEST}]}}
    for image, pin in (
        ("localhost:5000/session", "localhost:5000/session"),
        ("localhost:5000/session:dev", "localhost:5000/session"),
        ("session", "session"),
    ):
        assert kubernetes.pinned_image(image, pod) == pin + DIGEST


async def test_failed_deployment_image_check_is_retried_on_restart(
    cluster: Cluster,
    agent: Agent,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await agent.sweep()
    root = agent.registry.root
    before = kubernetes.Images.load(root)
    monkeypatch.setenv("LUML_RUNNER_SESSION_IMAGE", TARGET)
    cluster.version = "unreadable"
    await agent.sweep()
    assert kubernetes.Images.load(root) == before
    cluster.version = "0.2.0"
    await agent.sweep()
    updated = kubernetes.Images.load(root)
    assert updated.configured == TARGET
    assert updated.image == TARGET
    assert updated.verified == ("scripted", "0.2.0")


@pytest.mark.usefixtures("gated_training")
@pytest.mark.parametrize("runtime", ["cluster", "engine"])
@pytest.mark.parametrize("method", ["GET", "DELETE"])
async def test_runtime_outage_does_not_abandon_running_work(
    agent: Agent,
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    runtime: str,
    method: str,
) -> None:
    machine: Cluster | test_docker.Engine = request.getfixturevalue(runtime)
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    training = folder / "training"
    agent.scenarios({"steps": [{"delay": 7200}]})
    handle = httpx2.MockTransport.handle_request
    attempts = 0

    def unavailable(
        transport: httpx2.MockTransport, req: httpx2.Request
    ) -> httpx2.Response:
        nonlocal attempts
        if (
            req.method == method
            and (run.hex in req.url.path or "/containers/" in req.url.path)
            and training.exists()
        ):
            attempts += 1
            if attempts == 1:
                raise httpx2.ReadTimeout("Lost runtime response", request=req)
            if attempts == 2:
                return httpx2.Response(503)
            if method == "GET":
                (folder / "complete").touch()
        return handle(transport, req)

    monkeypatch.setattr(httpx2.MockTransport, "handle_request", unavailable)
    async with asyncio.timeout(12), asyncio.TaskGroup() as tasks:
        if method == "GET":
            tasks.create_task(agent.send(COMMAND, run))
        else:
            tasks.create_task(agent.send(START, run))
            await agent.next("started")
            while not training.exists():
                await asyncio.sleep(0.02)
            await agent.send(Control(action="stop", session_id=run))
        result = await agent.next("ended")
        assert attempts >= 3
        assert result["status"] == ("succeeded" if method == "GET" else "stopped")
    assert len(machine.created) == 1
    assert not (machine.pods if isinstance(machine, Cluster) else machine.containers)
    assert agent.events.empty()


@pytest.mark.parametrize(
    ("runtime", "lost"),
    [("engine", "start"), ("cluster", "create"), ("cluster", "inspect")],
)
async def test_lost_launch_response_recovers_the_original_command(
    agent: Agent,
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    runtime: str,
    lost: str,
) -> None:
    machine: Cluster | test_docker.Engine = request.getfixturevalue(runtime)
    handle = httpx2.MockTransport.handle_request
    run = uuid4()
    dropped = False

    def lose_response(
        transport: httpx2.MockTransport, req: httpx2.Request
    ) -> httpx2.Response:
        nonlocal dropped
        response = handle(transport, req)
        if (
            not dropped
            and machine.created
            and (
                (lost == "start" and req.url.path.endswith("/start"))
                or (lost == "create" and req.method == "POST")
                or (
                    lost == "inspect"
                    and req.method == "GET"
                    and run.hex in req.url.path
                )
            )
        ):
            dropped = True
            raise httpx2.ReadTimeout("Lost launch response", request=req)
        return response

    agent.scenarios({"steps": [], "report": {"metric": 0.81}})
    monkeypatch.setattr(httpx2.MockTransport, "handle_request", lose_response)
    async with asyncio.timeout(10):
        await agent.send(COMMAND, run)
    assert dropped
    result = await agent.next("ended")
    assert result["report"] == {"metric": 0.81}
    assert len(machine.created) == 1
    assert not (machine.pods if isinstance(machine, Cluster) else machine.containers)


@pytest.mark.parametrize("runtime", ["cluster", "engine"])
@pytest.mark.parametrize("failure", ["timeout", "503", "invalid"])
async def test_startup_sweep_retries_runtime_inventory_before_dispatch(
    agent: Agent,
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    runtime: str,
    failure: str,
) -> None:
    request.getfixturevalue(runtime)
    handle = httpx2.MockTransport.handle_request
    attempts = 0

    def unavailable(
        transport: httpx2.MockTransport, req: httpx2.Request
    ) -> httpx2.Response:
        nonlocal attempts
        if req.method == "GET" and req.url.path.endswith(("/containers/json", "/pods")):
            attempts += 1
            if attempts == 1:
                if failure == "timeout":
                    raise httpx2.ReadTimeout("Lost list response", request=req)
                if failure == "invalid":
                    return httpx2.Response(200, text="gateway error")
                return httpx2.Response(503)
        return handle(transport, req)

    monkeypatch.setattr(httpx2.MockTransport, "handle_request", unavailable)
    sweep = runner.Sweep()
    sweep.reported_setup = agent.queue.harness.setup
    sweep.client_setup = agent.queue.harness.setup
    monkeypatch.setattr(runner, "report_changed", lambda *args: False)
    agent.queue.poll_handlers = [sweep]
    delivery = Message(uuid4(), "sessions", None, START.model_dump(mode="json"))
    fetch = AsyncMock(side_effect=[[delivery], []])
    monkeypatch.setattr(agent.queue, "fetch_messages", fetch)
    async with asyncio.TaskGroup() as tasks:
        with pytest.raises(httpx2.TransportError):
            await agent.queue.poll(tasks)
        assert not agent.queue.processing
        assert not sweep.next
        await agent.queue.poll(tasks)
    assert attempts == 2
    assert sweep.next > 0
    assert agent.events.empty()
