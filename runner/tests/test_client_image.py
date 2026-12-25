import asyncio
import json
import logging
import re
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx2
import pytest
from luml_prisma.messages import Message

import test_client_update
import test_runner
from luml_session_runner import (
    client_machines,
    client_update,
    docker,
    harness_choice,
    kubernetes,
    runner,
)
from luml_session_runner.client_update import (
    ANNOTATION,
    CAPABILITY,
    GUARD_LABEL,
    OUTCOME,
    UPDATE_LABEL,
    ChangedError,
    DockerHandover,
    GuardPlan,
    KubernetesHandover,
    NotClientError,
    Records,
    guard_label,
)
from test_client_update import (
    LIMIT,
    NEW_IMAGE,
    OLD_IMAGE,
    SLOT,
    TARGET,
    Clock,
    Container,
    Engine,
)
from test_runner import Agent

agent = test_runner.agent
cluster = test_client_update.cluster
PAIRED = "2026-10-10T12:00:00Z"
CONTAINER_ID = "f" * 64
HOST_NETWORK_MOUNTS = f"""\
24 1 0:22 / / rw,relatime - overlay overlay rw
612 600 259:2 /var/lib/docker/containers/{CONTAINER_ID}/resolv.conf \
/etc/resolv.conf rw,relatime - ext4 /dev/nvme0n1p2 rw
613 600 259:2 /var/lib/docker/containers/{CONTAINER_ID}/hostname \
/etc/hostname rw,relatime - ext4 /dev/nvme0n1p2 rw
"""


def update(image: str = TARGET, paired_at: str = PAIRED) -> Message:
    content = {"image": image, "paired_at": paired_at}
    return Message(uuid4(), "client_image", "client_image", content)


class RestartedError(Exception):
    pass


@dataclass
class Machine:
    """The Docker engine and the container whose client handles messages."""

    engine: Engine
    me: str
    clock: Clock = field(default_factory=Clock)
    restarts: list[list[str]] = field(default_factory=list)

    def handover(self, data_dir: Path) -> DockerHandover:
        return Container(self.engine, Records(data_dir), self.clock, self.me)


@pytest.fixture
def machine(agent: Agent, monkeypatch: pytest.MonkeyPatch) -> Machine:
    agent.queue.harness.setup = {"paired_at": PAIRED}
    monkeypatch.setenv("LUML_RUNNER_CLIENT_PROVING_SECONDS", "0")
    engine = Engine()
    current = Machine(engine, engine.run(SLOT))
    monkeypatch.setattr(client_machines, "handover", current.handover)

    def execv(path: str, args: list[str]) -> None:
        current.restarts.append(args)
        raise RestartedError

    monkeypatch.setattr(harness_choice.os, "execv", execv)
    monkeypatch.setattr(
        harness_choice.sys,
        "argv",
        ["luml-prisma", "--data-dir", str(agent.registry.directory)],
    )
    return current


async def handle(agent: Agent, message: Message) -> None:
    await agent.queue.handlers[message.type](agent.queue.harness, message)


async def test_update_hands_over_and_the_new_client_confirms_and_reports(
    agent: Agent, machine: Machine
) -> None:
    engine = machine.engine
    message = update()
    with pytest.raises(RestartedError):
        await handle(agent, message)
    [args] = machine.restarts
    assert args[1:4] == ["-P", "-m", "luml_session_runner.harness_choice"]
    assert args[-2:] == ["--harness-name", "scripted"]
    records = Records(agent.registry.directory)
    record = records.load()
    assert record
    assert (record.state, record.target, record.image) == (
        "starting",
        TARGET,
        NEW_IMAGE,
    )
    [checked] = engine.checks
    assert checked == NEW_IMAGE
    # The restarted wrapper stands by and starts the new container.
    machine.clock.budget = 1
    with pytest.raises(test_client_update.StuckError):
        machine.handover(agent.registry.directory).settle()
    new = test_client_update.slot_holder(engine)
    machine.me = new.id
    put = httpx2.AsyncClient.put
    assert isinstance(put, AsyncMock)
    put.reset_mock()
    await handle(agent, message)
    assert [c.id for c in engine.containers.values()] == [new.id]
    put.assert_awaited_once()
    assert put.await_args
    assert put.await_args.args == ("client-image",)
    report = dict(put.await_args.kwargs["json"])
    assert report.pop("sequence") > 0
    assert report == {"image": TARGET, "image_id": NEW_IMAGE}


async def test_message_checks_and_refusals_come_first(
    agent: Agent, machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    checks: list[tuple[dict[str, object], str]] = [
        ({"image": "Not An Image!", "paired_at": PAIRED}, "Invalid client image"),
        ({"image": TARGET, "paired_at": "2026-10-12T12:00:00Z"}, "previous pairing"),
    ]
    for content, reason in checks:
        message = Message(uuid4(), "client_image", "client_image", content)
        with pytest.raises(ValueError, match=reason):
            await handle(agent, message)
    folder = agent.registry.root / "sessions" / uuid4().hex
    folder.mkdir(parents=True)
    (folder / "message.json").write_text("{}")
    with pytest.raises(ValueError, match="A session is running or waiting"):
        await handle(agent, update())
    (agent.registry.root / "finished").mkdir()
    (agent.registry.root / "finished" / folder.name).touch()
    # The image the client already runs: done, and nothing changes.
    await handle(agent, update("luml-client:0.1.0"))
    assert not machine.engine.checks
    assert not machine.restarts
    assert not (agent.registry.directory / "client-update.json").exists()
    monkeypatch.setattr(client_machines, "handover", lambda data_dir: None)
    with pytest.raises(ValueError, match="This client cannot update itself"):
        await handle(agent, update())


async def test_sweep_reports_the_client_image_once_per_pairing(
    agent: Agent, machine: Machine
) -> None:
    put = httpx2.AsyncClient.put
    assert isinstance(put, AsyncMock)
    sweep = runner.Sweep()
    assert await sweep(agent.queue.harness, []) == runner.REPORT_RETRY_SECONDS
    assert sweep.client_worker
    await sweep.client_worker
    assert await sweep(agent.queue.harness, []) is None
    assert sweep.client_worker is None
    reports = [call for call in put.await_args_list if call.args == ("client-image",)]
    [call] = reports
    assert call.kwargs["json"]["image"] == "luml-client:0.1.0"
    assert call.kwargs["json"]["image_id"] == OLD_IMAGE
    agent.queue.harness.setup = {"paired_at": PAIRED}
    await sweep(agent.queue.harness, [])
    assert sweep.client_worker
    await sweep.client_worker
    assert len([c for c in put.await_args_list if c.args == ("client-image",)]) == 2


async def test_sweep_asks_for_a_poll_while_a_client_report_must_be_retried(
    agent: Agent, machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    put = httpx2.AsyncClient.put
    monkeypatch.setattr(
        httpx2.AsyncClient, "put", AsyncMock(side_effect=httpx2.ReadError("offline"))
    )
    sweep = runner.Sweep()
    for _ in range(2):
        assert await sweep(agent.queue.harness, []) == runner.REPORT_RETRY_SECONDS
        assert sweep.client_worker
        await sweep.client_worker
    monkeypatch.setattr(httpx2.AsyncClient, "put", put)
    assert await sweep(agent.queue.harness, []) == runner.REPORT_RETRY_SECONDS
    assert sweep.client_worker
    await sweep.client_worker
    assert await sweep(agent.queue.harness, []) is None


async def test_an_older_platform_without_client_reports_is_asked_once(
    agent: Agent,
    machine: Machine,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(runner, "client_reports_off", threading.Event())
    put = AsyncMock(
        return_value=httpx2.Response(
            404, json={"detail": "Not Found"}, request=httpx2.Request("PUT", "http://x")
        )
    )
    monkeypatch.setattr(httpx2.AsyncClient, "put", put)
    identity, registry = runner.agent(agent.queue.harness)
    handover = machine.handover(registry.directory)
    for _ in range(3):
        assert await runner.report_client(identity, handover)
    put.assert_awaited_once()
    assert caplog.text.count("The platform takes no client image reports.") == 1


@pytest.mark.parametrize("status", [404, 200])
async def test_temporary_client_image_gateway_response_is_retried(
    agent: Agent, machine: Machine, monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    monkeypatch.setattr(runner, "client_reports_off", threading.Event())
    request = httpx2.Request("PUT", "http://test")
    put = AsyncMock(
        side_effect=[
            httpx2.Response(status, text="gateway unavailable", request=request),
            httpx2.Response(204, request=request),
        ]
    )
    monkeypatch.setattr(httpx2.AsyncClient, "put", put)
    identity, registry = runner.agent(agent.queue.harness)
    handover = machine.handover(registry.directory)
    assert not await runner.report_client(identity, handover)
    assert await runner.report_client(identity, handover)
    assert put.await_count == 2


async def test_new_client_waits_for_profile_confirmation_without_restarting_twice(
    agent: Agent, machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    message = update()
    with pytest.raises(RestartedError):
        await handle(agent, message)
    machine.clock.budget = 1
    with pytest.raises(test_client_update.StuckError):
        machine.handover(agent.registry.directory).settle()
    machine.me = test_client_update.slot_holder(machine.engine).id
    monkeypatch.setattr(runner, "REPORT_RETRY_SECONDS", 0)
    unsupported = threading.Event()
    unsupported.set()
    monkeypatch.setattr(runner, "client_reports_off", unsupported)
    request = httpx2.Request("PUT", "http://test")
    put = AsyncMock(
        side_effect=[
            httpx2.Response(404, json={"detail": "Not Found"}, request=request),
            httpx2.Response(503, request=request),
            httpx2.Response(204, request=request),
        ]
    )
    monkeypatch.setattr(httpx2.AsyncClient, "put", put)
    async with asyncio.timeout(5):
        await handle(agent, message)
    assert put.await_count == 3
    assert all(call.args == ("client-image",) for call in put.await_args_list)
    assert all(
        call.kwargs["json"]["image_id"] == NEW_IMAGE for call in put.await_args_list
    )
    assert len(machine.restarts) == 1
    assert len(machine.engine.containers) == 1


def test_own_container_is_found_with_host_networking(tmp_path: Path) -> None:
    mountinfo = tmp_path / "mountinfo"
    mountinfo.write_text(HOST_NETWORK_MOUNTS)
    assert client_machines.own_container_id(mountinfo) == CONTAINER_ID
    mountinfo.write_text("24 1 0:22 / / rw,relatime - overlay overlay rw\n")
    assert client_machines.own_container_id(mountinfo) is None
    assert client_machines.own_container_id(tmp_path / "missing") is None


def test_no_capability_when_the_client_cannot_find_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUML_RUNNER_RUNTIME", "docker")
    monkeypatch.setattr(client_machines, "own_container_id", lambda: CONTAINER_ID)
    monkeypatch.delenv("LUML_RUNNER_CONTAINER", raising=False)
    assert client_machines.handover(tmp_path) is None
    assert not client_machines.settle(tmp_path)
    monkeypatch.setenv("LUML_RUNNER_CONTAINER", "luml-prisma-client")
    assert isinstance(client_machines.handover(tmp_path), DockerHandover)
    monkeypatch.setattr(client_machines, "own_container_id", lambda: None)
    assert client_machines.handover(tmp_path) is None
    monkeypatch.setenv("LUML_RUNNER_RUNTIME", "kubernetes")
    monkeypatch.setenv("LUML_RUNNER_DEPLOYMENT", "luml-prisma")
    assert client_machines.handover(tmp_path) is None
    monkeypatch.setenv("LUML_RUNNER_POD", "luml-prisma-5d8f-x2")
    assert isinstance(client_machines.handover(tmp_path), KubernetesHandover)
    monkeypatch.setenv("LUML_RUNNER_RUNTIME", "local")
    assert client_machines.handover(tmp_path) is None


def test_docker_errors_without_a_record_start_the_client_without_updates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUML_RUNNER_RUNTIME", "docker")
    monkeypatch.setenv("LUML_RUNNER_CONTAINER", "luml-prisma-client")
    monkeypatch.setattr(client_machines, "own_container_id", lambda: CONTAINER_ID)

    def unavailable(*args: object, **kwargs: object) -> httpx2.Response:
        raise OSError("Docker engine unavailable")

    monkeypatch.setattr(docker, "request", unavailable)
    assert not client_machines.settle(tmp_path)
    # With a record, the client waits for Docker rather than risk a second client.
    (tmp_path / "client-update.json").write_text("{}")
    slept: list[float] = []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        raise test_client_update.StuckError

    monkeypatch.setattr(client_machines.time, "sleep", sleep)
    with pytest.raises(test_client_update.StuckError):
        client_machines.settle(tmp_path)
    assert slept


def docker_api(
    calls: list[tuple[str, str, dict[str, Any] | None]],
    inspect: dict[str, Any],
    image: dict[str, Any],
    target: dict[str, Any] | None = None,
) -> Callable[..., httpx2.Response]:
    def request(
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
        allowed: tuple[int, ...] = (),
        timeout: float = 5,
    ) -> httpx2.Response:
        calls.append((method, path, body))
        if path == f"containers/{CONTAINER_ID}/json":
            return httpx2.Response(200, json=inspect)
        if path == f"images/{OLD_IMAGE}/json":
            return httpx2.Response(200, json=image)
        if path == f"images/{TARGET}/json":
            return httpx2.Response(200, json=target or {"Config": {}})
        if path == "containers/create":
            assert params == {"name": SLOT}
            return httpx2.Response(201, json={"Id": "e" * 64})
        pytest.fail(f"Unexpected Docker request {method} {path}")

    return request


CLIENT_ENTRYPOINT = ["/usr/bin/tini", "--", "/bin/sh", "-c", "exec client"]


def client_inspect(host_config: dict[str, Any], **config: object) -> dict[str, Any]:
    return {
        "Id": CONTAINER_ID,
        "Name": f"/{SLOT}-previous",
        "Image": OLD_IMAGE,
        "Config": {
            "Image": "luml-client:0.1.0",
            "Hostname": CONTAINER_ID[:12],
            "Env": [
                "PATH=/app/runner/.venv/bin:/usr/bin",
                "HOME=/data",
                "LUML_RUNNER_VOLUME=luml-prisma",
                "ANTHROPIC_API_KEY=sk-only-on-this-machine",
            ],
            "Cmd": ["--harness-name", "claude", "--platform-url", "https://x.org"],
            "Entrypoint": CLIENT_ENTRYPOINT,
            "Labels": {"org.opencontainers.image.title": "client", "team": "ml"},
            "User": "10001:0",
            "WorkingDir": "/",
            "Tty": False,
            "OpenStdin": False,
            **config,
        },
        "HostConfig": host_config,
        "NetworkSettings": {"Networks": {"host": {"MacAddress": ""}}},
        "State": {"Running": True, "Status": "running"},
    }


def image_config(**config: object) -> dict[str, Any]:
    return {
        "Config": {
            "Env": ["PATH=/app/runner/.venv/bin:/usr/bin", "HOME=/data"],
            "Entrypoint": CLIENT_ENTRYPOINT,
            "Labels": {"org.opencontainers.image.title": "client"},
            "User": "10001:0",
            "WorkingDir": "",
            **config,
        }
    }


def created_body(
    monkeypatch: pytest.MonkeyPatch,
    inspect: dict[str, Any],
    target: dict[str, Any] | None = None,
) -> dict[str, Any]:
    calls: list[tuple[str, str, dict[str, Any] | None]] = []
    monkeypatch.setattr(
        docker, "request", docker_api(calls, inspect, image_config(), target)
    )
    labels = {UPDATE_LABEL: "message"}
    created = client_machines.DockerEngine().clone(CONTAINER_ID, SLOT, TARGET, labels)
    assert created == "e" * 64
    [body] = [body for method, path, body in calls if path == "containers/create"]
    assert body
    return body


def test_new_container_copies_the_configuration_but_not_the_image(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    host_config = {
        "NetworkMode": "host",
        "RestartPolicy": {"Name": "unless-stopped", "MaximumRetryCount": 0},
        "GroupAdd": ["998"],
        "Mounts": [
            {"Type": "volume", "Source": "luml-prisma", "Target": "/data"},
            {
                "Type": "bind",
                "Source": "/var/run/docker.sock",
                "Target": "/var/run/docker.sock",
            },
        ],
    }
    caplog.set_level(logging.DEBUG)
    body = created_body(
        monkeypatch, client_inspect(host_config), image_config(Env=["PATH=/v2/bin"])
    )
    assert body == {
        "Image": TARGET,
        # HOME stays: the new image no longer sets it.
        "Env": [
            "HOME=/data",
            "LUML_RUNNER_VOLUME=luml-prisma",
            "ANTHROPIC_API_KEY=sk-only-on-this-machine",
        ],
        "Cmd": ["--harness-name", "claude", "--platform-url", "https://x.org"],
        "Labels": {"team": "ml", UPDATE_LABEL: "message"},
        "Tty": False,
        "OpenStdin": False,
        "ExposedPorts": None,
        "HostConfig": host_config,
        "WorkingDir": "/",
    }
    assert "sk-only-on-this-machine" not in caplog.text


def test_new_container_keeps_what_the_operator_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    host_config = {"NetworkMode": "luml-net"}
    healthcheck = {"Test": ["CMD", "true"], "Interval": 30_000_000_000}
    inspect = client_inspect(
        host_config,
        Hostname="client-host",
        Domainname="example.org",
        Entrypoint=["/usr/bin/tini", "--", "/custom-start"],
        Healthcheck=healthcheck,
        StopSignal="SIGINT",
        StopTimeout=30,
        MacAddress="02:42:ac:11:00:99",
        Env=[
            "PATH=/app/runner/.venv/bin:/usr/bin",
            "LUML_RUNNER_VOLUME=luml-prisma",
            # Set by the operator to the old image's own value: it stays.
            "HOME=/data",
        ],
    )
    inspect["NetworkSettings"]["Networks"] = {
        "luml-net": {
            "Aliases": ["prisma", CONTAINER_ID[:12]],
            "IPAMConfig": {"IPv4Address": "172.30.0.9"},
            "Links": None,
            "DriverOpts": None,
            "MacAddress": "02:42:ac:11:00:99",
        },
        "monitoring": {"Aliases": None, "IPAMConfig": None, "MacAddress": "x"},
    }
    previous = image_config(Env=["PATH=/app/runner/.venv/bin:/usr/bin"])
    calls: list[tuple[str, str, dict[str, Any] | None]] = []
    monkeypatch.setattr(
        docker,
        "request",
        docker_api(calls, inspect, previous, image_config(Env=["PATH=/v2/bin"])),
    )
    client_machines.DockerEngine().clone(CONTAINER_ID, SLOT, TARGET, {})
    [body] = [body for method, path, body in calls if path == "containers/create"]
    assert body
    assert body["Env"] == ["LUML_RUNNER_VOLUME=luml-prisma", "HOME=/data"]
    assert body["Entrypoint"] == ["/usr/bin/tini", "--", "/custom-start"]
    assert body["Healthcheck"] == healthcheck
    assert (body["StopSignal"], body["StopTimeout"]) == ("SIGINT", 30)
    assert (body["Hostname"], body["Domainname"]) == ("client-host", "example.org")
    assert body["NetworkingConfig"] == {
        "EndpointsConfig": {
            "luml-net": {
                "Aliases": ["prisma"],
                "IPAMConfig": {"IPv4Address": "172.30.0.9"},
                "MacAddress": "02:42:ac:11:00:99",
            },
            "monitoring": {},
        }
    }


def test_new_container_takes_the_new_images_defaults(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inspect = client_inspect({"NetworkMode": "bridge"})
    inspect["NetworkSettings"]["Networks"] = {"bridge": {"MacAddress": "x"}}
    body = created_body(monkeypatch, inspect)
    for key in ("Entrypoint", "Healthcheck", "StopSignal", "StopTimeout", "Hostname"):
        assert key not in body
    assert body["NetworkingConfig"] == {"EndpointsConfig": {"bridge": {}}}


def test_output_of_a_container_without_terminal_is_demultiplexed() -> None:
    frames = b"".join(
        bytes([stream, 0, 0, 0]) + len(text).to_bytes(4, "big") + text
        for stream, text in ((1, b"Paired\n"), (2, b"Traceback\n"))
    )
    assert client_machines.demultiplex(frames) == b"Paired\nTraceback\n"


def test_check_mode_imports_the_client_and_the_runner(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        sys, "argv", ["luml-session-client", "--data-dir", "/data", "--check"]
    )
    settled: list[Path] = []
    monkeypatch.setattr(client_machines, "settle", settled.append)
    harness_choice.main()
    report = json.loads(capsys.readouterr().out)
    assert report == {"client": "0.2.0", "runner": "0.1.0", CAPABILITY: 1}
    assert not settled


def test_guard_mode_runs_the_guard_and_never_the_client(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(client_machines, "GUARD_READY", tmp_path / "ready")
    monkeypatch.setattr(client_machines.ClusterApi, "deployment", lambda self: None)
    plan = GuardPlan(
        deployment="luml-prisma",
        job="luml-guard-x",
        message=uuid4(),
        image="new@sha256:" + "b" * 64,
        deadline=0,
        limit=60,
    )
    monkeypatch.setattr(
        sys, "argv", ["x", "--data-dir", "/data", "--guard", plan.model_dump_json()]
    )
    guarded: list[GuardPlan] = []
    monkeypatch.setattr(
        client_machines, "guard", lambda api, plan: guarded.append(plan) or "done"
    )
    monkeypatch.setattr(client_machines, "settle", pytest.fail)
    monkeypatch.setattr(harness_choice.client, "main", pytest.fail)
    monkeypatch.setattr(harness_choice.signal, "signal", pytest.fail)
    harness_choice.main()
    assert guarded == [plan]
    assert (tmp_path / "ready").exists()


def test_client_stopped_by_its_platform_ends_as_succeeded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sys, "argv", ["x", "--data-dir", str(tmp_path)])
    monkeypatch.setattr(client_machines, "settle", lambda data_dir: False)
    monkeypatch.setattr(harness_choice.client, "main", lambda: None)
    handlers: dict[int, Callable[..., object]] = {}
    monkeypatch.setattr(
        harness_choice.signal,
        "signal",
        lambda signum, handler: handlers.update({signum: handler}),
    )
    harness_choice.main()
    exits: list[int] = []
    monkeypatch.setattr(harness_choice.os, "_exit", exits.append)
    handlers[harness_choice.signal.SIGTERM](harness_choice.signal.SIGTERM, None)
    assert exits == [0]


def test_restart_holds_a_stop_signal_until_the_fresh_start_handles_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signal = harness_choice.signal
    held: list[bool] = []

    def execv(path: str, args: list[str]) -> None:
        held.append(signal.SIGTERM in signal.pthread_sigmask(signal.SIG_BLOCK, []))
        raise FileNotFoundError

    monkeypatch.setattr(harness_choice.os, "execv", execv)
    with pytest.raises(FileNotFoundError):
        harness_choice.restart("scripted")
    assert held == [True]
    assert signal.SIGTERM not in signal.pthread_sigmask(signal.SIG_BLOCK, [])

    monkeypatch.setattr(sys, "argv", ["x", "--data-dir", str(tmp_path)])
    monkeypatch.setattr(client_machines, "settle", lambda data_dir: False)
    monkeypatch.setattr(harness_choice.client, "main", lambda: None)
    monkeypatch.setattr(signal, "signal", lambda signum, handler: None)
    signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM})
    try:
        harness_choice.main()
        assert signal.SIGTERM not in signal.pthread_sigmask(signal.SIG_BLOCK, [])
    finally:
        signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM})


def test_guard_job_and_marks_need_only_the_clients_permissions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    jobs: list[tuple[str, str, dict[str, Any] | None]] = []
    deployments: list[dict[str, object] | None] = []

    def jobs_request(
        method: str,
        name: str = "",
        *,
        params: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
        missing_ok: bool = False,
    ) -> httpx2.Response:
        if method == "GET" and name == "luml-guard-1":
            return httpx2.Response(200, json={"status": {"ready": 1}})
        jobs.append((method, name, body))
        if method == "GET":
            assert params == {"labelSelector": f"{GUARD_LABEL}={guard_label('d')}"}
            return httpx2.Response(200, json={"items": [{"metadata": {"name": "g0"}}]})
        return httpx2.Response(200, json={})

    def deployment_request(
        method: str, name: str, *, patch: dict[str, object] | None = None
    ) -> httpx2.Response:
        assert (method, name) == ("PATCH", "d")
        deployments.append(patch)
        return httpx2.Response(200, json={})

    monkeypatch.setattr(kubernetes, "jobs_request", jobs_request)
    monkeypatch.setattr(kubernetes, "deployment_request", deployment_request)
    monkeypatch.setenv("LUML_RUNNER_SERVICE_ACCOUNT", "luml-prisma")
    api = client_machines.ClusterApi("d", "pod-1")
    plan = GuardPlan(
        job="luml-guard-1",
        message=uuid4(),
        image="new@sha256:" + "b" * 64,
        deadline=100,
        limit=60,
    )
    monkeypatch.setattr(client_machines.time, "time", lambda: 10)
    api.start_guard(plan, "old@sha256:" + "a" * 64, 420)
    # A guard left behind is removed first, with its pod.
    assert [(m, n) for m, n, _ in jobs] == [("GET", ""), ("DELETE", "g0"), ("POST", "")]
    assert jobs[1][2] == {"propagationPolicy": "Background"}
    body = jobs[-1][2]
    assert body
    labels = {GUARD_LABEL: guard_label("d")}
    assert (body["kind"], body["metadata"]) == (
        "Job",
        {"name": "luml-guard-1", "labels": labels},
    )
    # A lost guard pod is replaced; the Job ends at its deadline and is removed.
    job = body["spec"]
    assert job["backoffLimit"] >= 3
    assert job["activeDeadlineSeconds"] == 420
    assert job["ttlSecondsAfterFinished"] > 0
    template = job["template"]
    assert template["metadata"] == {"labels": labels}
    spec = template["spec"]
    assert spec["restartPolicy"] == "OnFailure"
    assert spec["automountServiceAccountToken"]
    assert "volumes" not in spec
    [container] = spec["containers"]
    assert container["args"][0] == "--guard"
    assert container["readinessProbe"]["exec"]["command"] == [
        "test",
        "-f",
        str(client_machines.GUARD_READY),
    ]
    sent = GuardPlan.model_validate_json(container["args"][1])
    assert sent == plan.model_copy(update={"deployment": "d"})
    api.mark("confirmed", "17")
    api.patch("client", "old:1", None, outcome="failed", version="18")
    # The mark leaves the pod template alone: it starts no rollout.
    assert deployments[0] == {
        "metadata": {"resourceVersion": "17", "annotations": {OUTCOME: "confirmed"}}
    }
    assert deployments[1] == {
        "spec": {
            "template": {
                "metadata": {"annotations": {ANNOTATION: None}},
                "spec": {"containers": [{"name": "client", "image": "old:1"}]},
            }
        },
        "metadata": {"annotations": {OUTCOME: "failed"}, "resourceVersion": "18"},
    }


@pytest.mark.parametrize(
    ("status", "error", "reason"),
    [
        (409, ChangedError, "HTTP 409"),
        (403, ValueError, "Role needs get and patch on deployments named d"),
    ],
)
def test_deployment_conflicts_and_missing_permissions_are_named(
    monkeypatch: pytest.MonkeyPatch, status: int, error: type[Exception], reason: str
) -> None:
    def refused(*args: object, **kwargs: object) -> httpx2.Response:
        raise kubernetes.StatusError(f"Kubernetes failed (HTTP {status})", status)

    monkeypatch.setattr(kubernetes, "deployment_request", refused)
    monkeypatch.setattr(kubernetes, "jobs_request", refused)
    monkeypatch.setenv("LUML_RUNNER_SERVICE_ACCOUNT", "luml-prisma")
    api = client_machines.ClusterApi("d", "pod-1")
    with pytest.raises(error, match=reason):
        api.patch("client", "old:1", None, version="3")
    if status == 403:
        with pytest.raises(ValueError, match="needs create, get, list and delete"):
            api.start_guard(
                GuardPlan(job="g", message=uuid4(), image="x", deadline=1, limit=1),
                "old:1",
                1,
            )


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        ("ErrImagePull", f"Could not pull the client image {TARGET}."),
        ("ImagePullBackOff", f"Could not pull the client image {TARGET}."),
        ("CreateContainerConfigError", None),
    ],
)
def test_kubernetes_check_names_pull_failures_and_images_that_are_no_client(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failure: str, reason: str | None
) -> None:
    def check_client(
        self: kubernetes.KubernetesRuntime, image: str
    ) -> tuple[bool, str, str | None]:
        raise kubernetes.PodStartError(failure)

    monkeypatch.setattr(kubernetes.KubernetesRuntime, "check_client", check_client)
    api = client_machines.ClusterApi("d", "pod-1")
    if reason is None:
        with pytest.raises(NotClientError):
            api.check(tmp_path / "probe", TARGET)
    else:
        with pytest.raises(ValueError, match=f"^{re.escape(reason)}$"):
            api.check(tmp_path / "probe", TARGET)


def test_docker_check_names_images_that_are_no_client(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def check_client(
        self: docker.DockerRuntime, image: str, seconds: float
    ) -> tuple[bool, str]:
        raise docker.StartError("The image's entrypoint cannot start")

    def missing(*args: object, **kwargs: object) -> tuple[str, bool]:
        raise ValueError("Could not pull the client image")

    monkeypatch.setattr(docker.DockerRuntime, "check_client", check_client)
    monkeypatch.setattr(docker, "image_id", missing)
    engine = client_machines.DockerEngine()
    with pytest.raises(NotClientError):
        engine.check(tmp_path / "probe", NEW_IMAGE)
    with pytest.raises(
        ValueError, match=f"^{re.escape('Could not pull the client image alpine:3.')}$"
    ):
        engine.resolve("alpine:3")


async def test_new_client_confirms_only_after_its_proving_time(
    agent: Agent, machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LUML_RUNNER_CLIENT_PROVING_SECONDS", "30")
    monkeypatch.setattr(runner, "PROVING_POLL_SECONDS", 0.001)
    polls = runner.PollTimes()
    monkeypatch.setattr(runner, "poll_times", polls)
    message = update()
    with pytest.raises(RestartedError):
        await handle(agent, message)
    machine.clock.budget = 1
    with pytest.raises(test_client_update.StuckError):
        machine.handover(agent.registry.directory).settle()
    machine.me = test_client_update.slot_holder(machine.engine).id
    # The new client polled once, then waits; other messages go on meanwhile.
    await runner.Sweep()(agent.queue.harness, [])
    waiting = asyncio.create_task(handle(agent, message))
    for _ in range(50):
        await asyncio.sleep(0)
    assert not waiting.done()
    record = Records(agent.registry.directory).load()
    assert record
    assert record.state == "starting"
    assert len(machine.engine.containers) == 2
    # Polls go on until the proving time has passed: then it confirms.
    assert polls.first is not None
    polls.last = polls.first + 30
    await asyncio.wait_for(waiting, 5)
    record = Records(agent.registry.directory).load()
    assert record
    assert record.state == "confirmed"
    assert [c.id for c in machine.engine.containers.values()] == [machine.me]


async def test_sweep_asks_for_the_poll_that_proves_a_client_update_in_time(
    agent: Agent, machine: Machine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "PROVING_POLL_SECONDS", 0.001)
    polls = runner.PollTimes()
    monkeypatch.setattr(runner, "poll_times", polls)
    sweep = runner.Sweep()
    await sweep(agent.queue.harness, [])
    assert sweep.client_worker
    await sweep.client_worker
    message = update()
    # The new client polls before its update handler starts the proof.
    assert await sweep(agent.queue.harness, [message]) == client_update.PROVING_SECONDS
    proof = asyncio.create_task(runner.prove(30))
    await asyncio.sleep(0)
    assert polls.first is not None
    polls.first -= 12
    assert await sweep(agent.queue.harness, [message]) == pytest.approx(18, abs=1)
    assert not proof.done()
    polls.first -= 30
    assert await sweep(agent.queue.harness, [message]) is None
    await asyncio.wait_for(proof, 5)
    assert polls.proving is None
    assert await sweep(agent.queue.harness, []) is None


def test_proving_time_must_be_shorter_than_the_update_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert client_update.proving_time(LIMIT) == 30
    for value, expected in (("5", 5), ("0", 0), ("60", 30), ("-1", 30), ("x", 30)):
        monkeypatch.setenv("LUML_RUNNER_CLIENT_PROVING_SECONDS", value)
        assert client_update.proving_time(LIMIT) == expected
    monkeypatch.setenv("LUML_RUNNER_CLIENT_PROVING_SECONDS", "30")
    assert client_update.proving_time(20) == 10


def test_kubernetes_problem_names_the_missing_permission(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*args: object, **kwargs: object) -> httpx2.Response:
        raise kubernetes.StatusError("Kubernetes GET failed (HTTP 403)", 403)

    monkeypatch.setattr(kubernetes, "deployment_request", forbidden)
    api = client_machines.ClusterApi("luml-prisma", "pod-1")
    monkeypatch.setattr(api, "own", lambda: None)
    handover = KubernetesHandover(Records(Path("/nonexistent")), api, "pod-1", limit=60)
    problem = handover.problem()
    assert problem
    assert problem.startswith("This client cannot update itself: Kubernetes does not")
    assert "get and patch on deployments named luml-prisma" in problem


@pytest.mark.parametrize("capable", [True, False])
def test_wrapper_settles_before_the_client_and_declares_the_capability(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capable: bool
) -> None:
    declared = json.dumps({"sessions": {"version": 1}})
    monkeypatch.setattr(
        sys,
        "argv",
        ["x", "--data-dir", str(tmp_path), "--capabilities", declared],
    )
    monkeypatch.setattr(client_machines, "settle", lambda data_dir: capable)
    started: list[list[str]] = []
    monkeypatch.setattr(
        harness_choice.client, "main", lambda: started.append(sys.argv[1:])
    )
    harness_choice.main()
    [args] = started
    capabilities = json.loads(args[args.index("--capabilities") + 1])
    reporter = capabilities["sessions"].pop("image_reporter")
    assert re.fullmatch("[0-9a-f]{32}", reporter)
    harness_choice.main()
    second = started[-1]
    declared_again = json.loads(second[second.index("--capabilities") + 1])
    assert declared_again["sessions"]["image_reporter"] != reporter
    expected = {"sessions": {"version": 1}}
    if capable:
        expected[CAPABILITY] = {"version": 1}
    assert capabilities == expected
    assert args.count("--capabilities") == 1
    assert harness_choice.with_capability(["--data-dir", "x"], CAPABILITY) == [
        "--data-dir",
        "x",
    ]


def test_deployment_and_job_requests_address_the_clients_namespace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    endpoint = "10.0.0.1:443/api/v1/namespaces/luml/pods"
    monkeypatch.setattr(kubernetes, "connection", lambda: (endpoint, None, {}))
    sent: list[tuple[str, str]] = []

    def request(
        self: httpx2.Client, method: str, url: str, **kwargs: object
    ) -> httpx2.Response:
        sent.append((method, url))
        status = 409 if method == "PATCH" else 200
        return httpx2.Response(status, json={}, request=httpx2.Request(method, url))

    monkeypatch.setattr(httpx2.Client, "request", request)
    kubernetes.deployment_request("GET", "luml-prisma")
    kubernetes.jobs_request("GET", params={"labelSelector": "a=b"})
    kubernetes.jobs_request("DELETE", "luml-guard-1", missing_ok=True)
    with pytest.raises(kubernetes.StatusError) as conflict:
        kubernetes.deployment_request("PATCH", "luml-prisma", patch={})
    assert conflict.value.status == 409
    assert str(conflict.value) == "Kubernetes PATCH of the Deployment failed (HTTP 409)"
    base = "https://10.0.0.1:443/apis"
    assert sent == [
        ("GET", f"{base}/apps/v1/namespaces/luml/deployments/luml-prisma"),
        ("GET", f"{base}/batch/v1/namespaces/luml/jobs"),
        ("DELETE", f"{base}/batch/v1/namespaces/luml/jobs/luml-guard-1"),
        ("PATCH", f"{base}/apps/v1/namespaces/luml/deployments/luml-prisma"),
    ]


def test_a_pending_guard_cannot_protect_a_rollout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def pending(method: str, name: str = "", **kwargs: object) -> httpx2.Response:
        return httpx2.Response(200, json={"items": [], "status": {"active": 1}})

    monkeypatch.setattr(kubernetes, "jobs_request", pending)
    monkeypatch.setenv("LUML_RUNNER_SERVICE_ACCOUNT", "luml-prisma")
    api = client_machines.ClusterApi("d", "pod-1")
    plan = GuardPlan(job="guard", message=uuid4(), image="new", deadline=0, limit=60)
    with pytest.raises(ValueError, match="guard.*ready"):
        api.start_guard(plan, "old", 420)


@pytest.mark.parametrize("runtime", ["docker", "kubernetes"])
@pytest.mark.parametrize("code", [409, 422, 503])
async def test_profile_outage_leaves_rollback_armed_until_the_guard_recovers(
    agent: Agent,
    machine: Machine,
    cluster: test_client_update.Cluster,
    monkeypatch: pytest.MonkeyPatch,
    runtime: str,
    code: int,
) -> None:
    root = agent.registry.directory
    records = Records(root)
    previous = machine.handover(root)
    clock = machine.clock
    message = update()
    if runtime == "docker":
        with pytest.raises(RestartedError):
            await handle(agent, message)
        clock.budget = 1
        with pytest.raises(test_client_update.StuckError):
            previous.settle()
        clock.budget = 200
        machine.me = test_client_update.slot_holder(machine.engine).id
    else:
        record = test_client_update.kubernetes_request(cluster, records, clock)
        message = Message(record.message, message.type, message.key, message.content)
        pod = test_client_update.new_pod_runs(cluster, records, clock)
        monkeypatch.setattr(client_machines, "handover", lambda _: pod)

    reporting = asyncio.Event()
    reporter = uuid4().hex
    agent.queue.harness.capabilities["sessions"] = {
        "version": 1,
        "image_reporter": reporter,
    }

    async def unavailable(
        client: httpx2.AsyncClient, path: str, *, json: dict[str, object]
    ) -> httpx2.Response:
        assert path == "client-image"
        assert client.headers.get("X-Image-Reporter") == reporter
        reporting.set()
        return httpx2.Response(code, request=client.build_request("PUT", path))

    monkeypatch.setattr(httpx2.AsyncClient, "put", unavailable)
    monkeypatch.setattr(runner, "REPORT_RETRY_SECONDS", 600)
    async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
        work = tasks.create_task(handle(agent, message))
        await reporting.wait()
        assert not work.done()
        current = records.load()
        assert current
        assert current.state == "starting"
        if runtime == "docker":
            assert len(machine.engine.containers) == 2
            previous.settle()
            [restored] = machine.engine.containers.values()
            assert restored.id == previous.me
            assert restored.running
            with pytest.raises(ValueError, match="did not confirm"):
                previous.redelivered(message.id)
        else:
            assert cluster.marker().state == "starting"
            plan = test_client_update.started_guard(cluster)
            test_client_update.run_guard(cluster, plan, clock)
            assert cluster.deployment.image == test_client_update.ROLLBACK
            assert cluster.marker().state == "failed"
        assert clock.now >= LIMIT
        work.cancel()
