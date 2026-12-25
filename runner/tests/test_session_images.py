import asyncio
import json
import subprocess
import sys
import threading
from pathlib import Path
from unittest.mock import AsyncMock, Mock
from uuid import UUID, uuid4

import httpx2
import pytest
from luml_prisma.client import Identity
from luml_prisma.harness import MockHarness
from luml_prisma.messages import Message

import test_docker
import test_runner
from luml_runner_protocol import Control, Probe, Resume, Steer
from luml_session_runner import docker, runner
from test_docker import Engine
from test_runner import COMMAND, START, TEXTS, Agent

agent = test_runner.agent
engine = test_docker.engine
gated_training = test_runner.gated_training
logs = test_runner.logs
OLD = Engine.default_image
NEW = "sha256:" + "b" * 64
LOCAL = "sha256:" + "d" * 64
NEWER = "sha256:" + "e" * 64
TARGET = "registry.example.com:5000/team/session:0.2.0"
PAIRED = "2026-10-10T12:00:00Z"
UPDATE = Message(
    uuid4(), "session_image", "session_image", {"image": TARGET, "paired_at": PAIRED}
)
SCRIPTED = {"tested_version": "0.1.0", "login_names": []}
CLAUDE_LOGINS = ["ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"]


def last_report(declare: AsyncMock) -> dict[str, object]:
    assert declare.await_args
    assert declare.await_args.args == ("session-image",)
    report = dict(declare.await_args.kwargs["json"])
    assert report.pop("sequence") > 0
    return report


def pinned(images: ImageEngine, image: str) -> bool:
    return any(
        tag.startswith(f"{docker.IMAGE_PINS}:") and value == image
        for tag, value in images.tags.items()
    )


class ImageEngine:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.tags: dict[str, str] = {docker.SESSION_IMAGE: OLD}
        self.remote: dict[str, str] = {TARGET: NEW}
        self.checkable: set[str] = {NEW}
        self.pulls: list[str] = []
        self.deleted: list[str] = []
        self.probes: list[dict[str, object]] = []
        self.started: int = 0
        self.output: str | None = None
        self.failure: str = ""
        self.busy: bool = False

    def image_request(self, request: httpx2.Request, path: str) -> httpx2.Response:
        if path == "create":
            assert request.method == "POST"
            self.pulls.append(request.url.params["fromImage"])
            if self.failure == "pull":
                return httpx2.Response(200, text='{"error":"private diagnostic"}\n')
            if self.failure == "error_detail":
                return httpx2.Response(200, text='{"errorDetail":{"message":"bad"}}\n')
            if self.pulls[-1] not in self.remote:
                return httpx2.Response(200, text='{"error":"not found"}\n')
            self.tags[self.pulls[-1]] = self.remote[self.pulls[-1]]
            return httpx2.Response(200, text='{"status":"downloaded"}\n')
        if path == "json":
            assert request.method == "GET"
            return httpx2.Response(
                200, json=[{"Id": image} for image in set(self.tags.values())]
            )
        reference = path.removesuffix("/json").removesuffix("/tag")
        image = self.tags.get(reference, reference)
        tags = [name for name, value in self.tags.items() if value == image]
        if not tags:
            return httpx2.Response(404)
        if request.method == "GET":
            return httpx2.Response(200, json={"Id": image, "RepoTags": tags})
        if request.method == "POST":
            assert path.endswith("/tag")
            params = request.url.params
            self.tags[f"{params['repo']}:{params['tag']}"] = image
            return httpx2.Response(201)
        assert request.method == "DELETE"
        assert request.url.params.get("force", "0") == "0"
        return self.delete(reference, image, tags)

    def delete(self, reference: str, image: str, tags: list[str]) -> httpx2.Response:
        if reference in self.tags and len(tags) > 1:
            del self.tags[reference]
            return httpx2.Response(200, json=[{"Untagged": reference}])
        self.deleted.append(image)
        if self.busy:
            return httpx2.Response(
                409,
                json={
                    "message": f"conflict: unable to delete {image} (cannot be "
                    "forced) - image is being used by running container 0a1b"
                },
            )
        if len(tags) > 1:
            return httpx2.Response(
                409,
                json={
                    "message": f"conflict: unable to delete {image} (must be "
                    "forced) - image is referenced in multiple repositories"
                },
            )
        del self.tags[tags[0]]
        return httpx2.Response(200, json=[{"Deleted": image}])

    def request(self, request: httpx2.Request) -> httpx2.Response:
        assert "authorization" not in request.headers
        path = request.url.path.removeprefix("/v1.45/").removeprefix("/v1.53/")
        if path.startswith("images/"):
            return self.image_request(request, path.removeprefix("images/"))
        if path.startswith("containers/check/") or path == "containers/check":
            return self.check(request, path)
        body = json.loads(request.content) if path == "containers/create" else {}
        if (
            body
            and self.tags.get(body["Image"], body["Image"]) not in self.tags.values()
        ):
            return httpx2.Response(404)
        if not body.get("NetworkDisabled"):
            return self.engine.request(request)
        assert body["Image"] in self.checkable
        assert body["User"].split(":")[0] not in ("0", "root", "")
        assert not body["HostConfig"].get("Mounts")
        assert body["HostConfig"]["CapDrop"] == ["ALL"]
        assert "no-new-privileges" in body["HostConfig"]["SecurityOpt"]
        assert "pair_test" not in str(body)
        assert "only-inside" not in str(body)
        assert {docker.CLIENT, docker.SESSION} <= body["Labels"].keys()
        if self.output is None:
            self.output = subprocess.check_output(
                [*body["Entrypoint"], *body["Cmd"]], text=True, timeout=10
            )
        self.probes.append(body)
        return httpx2.Response(201, json={"Id": "check"})

    def check(self, request: httpx2.Request, path: str) -> httpx2.Response:
        if path == "containers/check/start":
            self.started += 1
            return httpx2.Response(204)
        if path == "containers/check/wait":
            return httpx2.Response(200, json={"StatusCode": 1 if self.failure else 0})
        if path == "containers/check/logs":
            assert request.url.params["stdout"] == "1"
            return httpx2.Response(200, text=self.output)
        if path == "containers/check" and request.method == "DELETE":
            self.started -= 1
            return httpx2.Response(204)
        pytest.fail(f"Unexpected image check request {path}")


@pytest.fixture
def images(
    engine: Engine, agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> ImageEngine:
    agent.queue.harness.setup = {"paired_at": PAIRED}
    agent.queue.harness.secrets = {"PRIVATE": "only-inside"}
    daemon = ImageEngine(engine)
    monkeypatch.setattr(
        httpx2, "HTTPTransport", Mock(return_value=httpx2.MockTransport(daemon.request))
    )
    return daemon


async def test_checked_image_is_pinned_across_restarts_and_redelivery(
    images: ImageEngine, agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = agent.queue.harness
    declare = AsyncMock(
        return_value=httpx2.Response(204, request=httpx2.Request("PUT", "http://test"))
    )
    monkeypatch.setattr(httpx2.AsyncClient, "put", declare)
    sweep = runner.Sweep()
    await sweep(harness, [])
    assert sweep.image_worker
    await sweep.image_worker
    await sweep(harness, [])
    assert declare.await_count == 1
    assert last_report(declare) == {"image": docker.SESSION_IMAGE, **SCRIPTED}
    for _ in range(2):
        await agent.queue.handlers[UPDATE.type](harness, UPDATE)
    assert images.started == 0
    assert len(images.probes) == 1
    assert "scripted" in str(images.probes[0])
    assert not images.deleted
    assert not pinned(images, OLD)
    assert images.tags[docker.SESSION_IMAGE] == OLD
    await agent.sweep()
    assert last_report(declare) == {
        "image": TARGET,
        "harness_version": "0.1.0",
        **SCRIPTED,
    }
    harness.name = "claude"
    sweep.reported_setup = None
    await sweep(harness, [])
    assert sweep.image_worker
    await sweep.image_worker
    assert last_report(declare) == {
        "image": TARGET,
        "harness_version": "0.1.0",
        "tested_version": "2.1.350",
        "login_names": CLAUDE_LOGINS,
    }
    harness.name = "scripted"
    await agent.send(COMMAND)
    assert (await agent.next("ended"))["status"] == "succeeded"
    assert images.engine.created[-1]["Image"] == NEW


async def test_cleanup_retries_and_a_failed_second_update_keeps_the_first(
    images: ImageEngine, agent: Agent
) -> None:
    update = agent.queue.handlers[UPDATE.type]
    await update(agent.queue.harness, UPDATE)
    second = "registry.example.com/team/session:0.3.0"
    images.remote[second] = NEWER
    images.checkable.add(NEWER)
    images.busy = True
    await update(
        agent.queue.harness,
        Message(uuid4(), UPDATE.type, UPDATE.key, {**UPDATE.content, "image": second}),
    )
    assert images.deleted == [NEW]
    images.busy = False
    await agent.sweep()
    assert images.deleted == [NEW, NEW]
    images.failure = "pull"
    target = "example.com/session@sha256:" + "c" * 64
    later = Message(
        uuid4(), UPDATE.type, UPDATE.key, {**UPDATE.content, "image": target}
    )
    with pytest.raises(ValueError, match="pull"):
        await update(agent.queue.harness, later)
    assert images.pulls == [TARGET, second, target]
    await agent.send(COMMAND)
    assert (await agent.next("ended"))["status"] == "succeeded"
    assert images.engine.created[-1]["Image"] == NEWER
    assert images.deleted == [NEW, NEW]
    assert images.tags[docker.SESSION_IMAGE] == OLD


@pytest.mark.parametrize("parked", [False, True])
async def test_another_agents_update_preserves_a_shared_image(
    images: ImageEngine, agent: Agent, monkeypatch: pytest.MonkeyPatch, parked: bool
) -> None:
    directory = agent.path.parent / "other-volume"
    directory.mkdir()
    Identity("http://localhost", "pair_peer", uuid4()).save(directory / "identity.json")
    peer = MockHarness("scripted", {}, directory / "memory")
    peer.setup = {"paired_at": PAIRED}
    update = agent.queue.handlers[UPDATE.type]
    await agent.sweep()
    await runner.Sweep()(peer, [])
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        if parked:
            monkeypatch.setenv("LUML_RUNNER_WAIT_SECONDS", "0")
            agent.scenarios(
                {"steps": [{"delay": 0, "ask": {"kind": "question", "text": "Which?"}}]}
            )
            run = uuid4()
            tasks.create_task(agent.send(START, run))
            await agent.next("started")
            await agent.next("question")
            while images.engine.containers:
                await asyncio.sleep(0.01)
            await update(agent.queue.harness, UPDATE)
            del images.tags[docker.SESSION_IMAGE]
        await update(peer, UPDATE)
        if parked:
            await agent.send(Resume(session_id=run, input="June"))
            await agent.next("resumed")
        else:
            await agent.send(START)
            await agent.next("started")
        assert (await agent.next("ended"))["status"] == "succeeded"
        assert images.engine.created[-1]["Image"] == OLD
    if not parked:
        await update(agent.queue.harness, UPDATE)
    assert not pinned(images, OLD)
    assert images.deleted == ([OLD] if parked else [])


async def test_session_image_update_retries_profile_without_reinstalling(
    images: ImageEngine, agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(runner, "REPORT_RETRY_SECONDS", 0)
    request = httpx2.Request("PUT", "http://test")
    put = AsyncMock(
        side_effect=[
            httpx2.Response(200, text="upstream error", request=request),
            httpx2.Response(503, request=request),
            httpx2.Response(204, request=request),
        ]
    )
    reporter = uuid4().hex
    agent.queue.harness.capabilities["sessions"] = {
        "version": 1,
        "image_reporter": reporter,
    }

    async def send(
        client: httpx2.AsyncClient, path: str, *, json: dict[str, object]
    ) -> httpx2.Response:
        assert client.headers.get("X-Image-Reporter") == reporter
        return await put(path, json=json)

    with monkeypatch.context() as outage:
        outage.setattr(httpx2.AsyncClient, "put", send)
        async with asyncio.timeout(5):
            await agent.queue.handlers[UPDATE.type](agent.queue.harness, UPDATE)
    assert put.await_count == 3
    assert all(call.args == ("session-image",) for call in put.await_args_list)
    assert last_report(put)["image"] == TARGET
    assert images.pulls == [TARGET]


async def test_image_reporting_retries_without_blocking_a_poll(
    images: ImageEngine, agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = httpx2.Request("PUT", "http://test")
    declare = AsyncMock(
        side_effect=[
            httpx2.Response(503, request=request),
            httpx2.Response(204, request=request),
        ]
    )
    with monkeypatch.context() as patch:
        patch.setattr(httpx2.AsyncClient, "put", declare)
        sweep = runner.Sweep()
        for _ in range(3):
            await sweep(agent.queue.harness, [])
            if sweep.image_worker:
                await asyncio.wait([sweep.image_worker])
    assert declare.await_count == 2


@pytest.mark.usefixtures("gated_training", "logs")
@pytest.mark.parametrize("stop", [False, True])
async def test_controls_during_a_stalled_image_declaration(
    images: ImageEngine, agent: Agent, monkeypatch: pytest.MonkeyPatch, stop: bool
) -> None:
    run = uuid4()
    folder = agent.registry.root / "sessions" / run.hex
    control = (
        Control(session_id=run, action="stop")
        if stop
        else Steer(session_id=run, text="Use holdout")
    )
    delivery = Message(uuid4(), "sessions", str(run), control.model_dump(mode="json"))
    probe = Message(
        run, "sessions", None, Probe(session_id=run).model_dump(mode="json")
    )
    stalled = asyncio.Event()
    release = asyncio.Event()

    async def declare(url: str, *, json: dict[str, str]) -> httpx2.Response:
        stalled.set()
        await release.wait()
        return httpx2.Response(204, request=httpx2.Request("PUT", "http://test"))

    queue = agent.queue
    monkeypatch.setattr(
        queue, "fetch_messages", AsyncMock(side_effect=[[], [probe, delivery]])
    )
    monkeypatch.setattr(queue, "confirm", AsyncMock())
    agent.scenarios({"steps": [{"delay": 7200}]})
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        await queue.poll(tasks)
        tasks.create_task(agent.send(START, run))
        await agent.next("started")
        while not (folder / "training").exists():
            await asyncio.sleep(0.01)
        queue.harness.setup = dict(queue.harness.setup)
        monkeypatch.setattr(httpx2.AsyncClient, "put", AsyncMock(side_effect=declare))
        try:
            tasks.create_task(queue.poll(tasks))
            await stalled.wait()
            if not stop:
                (folder / "complete").touch()
                assert (await agent.next("read"))["message_id"] == str(delivery.id)
            expected = "stopped" if stop else "succeeded"
            assert (await agent.next("ended"))["status"] == expected
        finally:
            release.set()


@pytest.mark.parametrize("version", ["0.2.0rc1", "0.2.0.post1", "0.2.0+build.3", "0.1"])
async def test_untested_scripted_release_is_used_and_reported_before_confirming(
    images: ImageEngine, agent: Agent, monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    images.output = version
    declare = AsyncMock(
        return_value=httpx2.Response(204, request=httpx2.Request("PUT", "http://test"))
    )
    monkeypatch.setattr(httpx2.AsyncClient, "put", declare)

    async def confirm(message_id: object, outcome: dict[str, str]) -> None:
        assert last_report(declare) == {
            "image": TARGET,
            "harness_version": version,
            **SCRIPTED,
        }
        assert outcome == {"status": "done"}

    confirmed = AsyncMock(side_effect=confirm)
    monkeypatch.setattr(agent.queue, "confirm", confirmed)
    agent.queue.processing.add(UPDATE.id)
    await agent.queue.handle_and_confirm(UPDATE)
    confirmed.assert_awaited_once()
    await agent.send(START)
    await agent.next("started")
    assert (await agent.next("ended"))["status"] == "succeeded"
    assert images.engine.created[-1]["Image"] == NEW


async def test_scripted_probe_rejects_non_package_output(
    images: ImageEngine, agent: Agent
) -> None:
    images.output = "0.1.0 (Claude Code)"
    with pytest.raises(ValueError, match="Could not read the scripted version"):
        await agent.queue.handlers[UPDATE.type](agent.queue.harness, UPDATE)


@pytest.mark.parametrize(
    ("failure", "output", "reason"),
    [
        ("", "", "Could not read the claude version"),
        ("", "private diagnostic\n2.1.350", "version"),
        ("exit", "2.1.350 (Claude Code)", "check"),
        ("pull", "", "pull"),
        ("error_detail", "", "pull"),
    ],
)
async def test_failed_image_check_keeps_the_old_image_and_confirms_the_reason(
    images: ImageEngine,
    agent: Agent,
    failure: str,
    output: str,
    reason: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    images.failure = failure
    images.output = output
    agent.queue.harness.name = "claude"
    confirm = AsyncMock()
    monkeypatch.setattr(agent.queue, "confirm", confirm)
    agent.queue.processing.add(UPDATE.id)
    await agent.queue.handle_and_confirm(UPDATE)
    assert confirm.await_args
    message_id, outcome = confirm.await_args.args
    assert message_id == UPDATE.id
    assert outcome["status"] == "failed"
    assert reason in outcome["reason"]
    assert "private diagnostic" not in outcome["reason"]
    assert images.started == 0
    assert OLD not in images.deleted
    if reason != "pull":
        assert "/usr/local/bin/claude" in str(images.probes[0])
        assert "--version" in str(images.probes[0])
    else:
        assert not images.probes
    await agent.send(COMMAND.model_copy(update={"command": "echo metric=1"}))
    assert (await agent.next("ended"))["status"] == "succeeded"
    assert images.engine.created[-1]["Image"] in {OLD, docker.SESSION_IMAGE}


@pytest.mark.parametrize("parked", [True, False])
async def test_an_existing_session_retains_its_image_until_it_ends(
    images: ImageEngine, agent: Agent, monkeypatch: pytest.MonkeyPatch, parked: bool
) -> None:
    if parked:
        monkeypatch.setenv("LUML_RUNNER_WAIT_SECONDS", "0")
    agent.scenarios(
        {"steps": [{"delay": 0, "ask": {"kind": "question", "text": "Which?"}}]}
    )
    run = uuid4()
    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(agent.send(START.model_copy(update={"texts": TEXTS}), run))
        await agent.next("started")
        await agent.next("question")
        if parked:
            while images.engine.containers:
                await asyncio.sleep(0.01)
        await agent.queue.handlers[UPDATE.type](agent.queue.harness, UPDATE)
        assert pinned(images, OLD)
        assert bool(images.engine.containers) is not parked
        await agent.send(Resume(session_id=run, input="June"))
        await agent.next("resumed")
        assert (await agent.next("ended"))["status"] == "succeeded"
    assert images.engine.created[-1]["Image"] == OLD
    assert not pinned(images, OLD)
    assert images.tags[docker.SESSION_IMAGE] == OLD
    agent.scenarios({"steps": []})
    await agent.send(START)
    await agent.next("started")
    assert (await agent.next("ended"))["status"] == "succeeded"
    assert images.engine.created[-1]["Image"] == NEW


async def test_parked_session_resumes_with_its_original_harness_after_restart(
    images: ImageEngine, agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    await agent.queue.handlers[UPDATE.type](agent.queue.harness, UPDATE)
    monkeypatch.setenv("LUML_RUNNER_WAIT_SECONDS", "0")
    agent.scenarios(
        {"steps": [{"delay": 0, "ask": {"kind": "question", "text": "Which?"}}]}
    )
    run = uuid4()
    async with asyncio.timeout(10):
        first = asyncio.create_task(agent.send(START, run))
        await agent.next("started")
        await agent.next("question")
        while images.engine.containers:
            await asyncio.sleep(0.01)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        agent.queue.harness.name = "claude"
        images.output = "2.2.0 (Claude Code)"
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(agent.send(Probe(session_id=run), run))
            await asyncio.sleep(0)
            await agent.send(Resume(session_id=run, input="June"))
            await agent.next("resumed")
            assert (await agent.next("ended"))["status"] == "succeeded"
    assert images.engine.created[-1]["Image"] == NEW


async def test_only_the_current_pairing_can_update_a_container_runner(
    images: ImageEngine, agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = agent.queue.harness
    update = agent.queue.handlers[UPDATE.type]
    wrong = Message(
        UPDATE.id, UPDATE.type, UPDATE.key, {**UPDATE.content, "image": "../x"}
    )
    with pytest.raises(ValueError, match="Invalid"):
        await update(harness, wrong)
    harness.setup = {"paired_at": "2026-10-12T12:00:00Z"}
    with pytest.raises(ValueError, match="pairing"):
        await update(harness, UPDATE)
    monkeypatch.setenv("LUML_RUNNER_RUNTIME", "local")
    with pytest.raises(ValueError, match="does not support"):
        await update(harness, UPDATE)
    assert not images.pulls


@pytest.mark.parametrize("output", ["2.1.350 (Claude Code)\r\n", "2.1.3500"])
async def test_claude_image_with_any_readable_version_is_used(
    images: ImageEngine, agent: Agent, output: str
) -> None:
    agent.queue.harness.name = "claude"
    images.output = output
    await agent.queue.handlers[UPDATE.type](agent.queue.harness, UPDATE)
    assert images.started == 0
    await agent.send(COMMAND.model_copy(update={"command": "echo metric=1"}))
    assert (await agent.next("ended"))["status"] == "succeeded"
    assert images.engine.created[-1]["Image"] == NEW


@pytest.mark.parametrize(
    ("output", "failure"),
    [
        ("codex-cli 0.177.3\r\n", ""),
        ("codex-cli 0.177.4", ""),
        ("0.177.3 (Claude Code)", "Could not read the codex version"),
    ],
)
async def test_codex_image_requires_a_readable_cli_version(
    images: ImageEngine, agent: Agent, output: str, failure: str
) -> None:
    agent.queue.harness.name = "codex"
    images.output = output
    update = agent.queue.handlers[UPDATE.type]
    if failure:
        with pytest.raises(ValueError, match=failure):
            await update(agent.queue.harness, UPDATE)
    else:
        await update(agent.queue.harness, UPDATE)
    probe = images.probes[0]
    cmd = probe["Cmd"]
    assert isinstance(cmd, list)
    assert "luml_session_runner.docker" in str(cmd)
    assert cmd[-2:] == ["/usr/local/bin/codex", "--version"]
    assert "HOME=/tmp" not in str(probe["Env"])
    await agent.send(COMMAND.model_copy(update={"command": "echo metric=1"}))
    assert (await agent.next("ended"))["report"] == {"metric": 1}
    assert images.engine.created[-1]["Image"] == (OLD if failure else NEW)


async def test_start_time_check_is_reported_on_the_next_poll(
    images: ImageEngine, agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    declare = AsyncMock(
        return_value=httpx2.Response(204, request=httpx2.Request("PUT", "http://test"))
    )
    monkeypatch.setattr(httpx2.AsyncClient, "put", declare)
    harness = agent.queue.harness
    await agent.queue.handlers[UPDATE.type](harness, UPDATE)
    sweep = runner.Sweep()
    await sweep(harness, [UPDATE])
    assert sweep.image_worker
    await sweep.image_worker
    harness.name = "claude"
    images.output = "2.2.0 (Claude Code)"
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "machine-token")
    await agent.send(COMMAND.model_copy(update={"command": "echo metric=1"}))
    assert (await agent.next("ended"))["status"] == "succeeded"
    assert images.engine.created[-1]["Image"] == NEW
    assert len(images.probes) == 2
    for _ in range(2):
        await sweep(harness, [])
        if sweep.image_worker:
            await sweep.image_worker
    assert last_report(declare) == {
        "image": TARGET,
        "harness_version": "2.2.0",
        "tested_version": "2.1.350",
        "harness_login": "CLAUDE_CODE_OAUTH_TOKEN",
        "login_names": CLAUDE_LOGINS,
    }
    assert "machine-token" not in str(declare.await_args_list)
    count = declare.await_count
    await sweep(harness, [])
    assert sweep.image_worker is None
    assert declare.await_count == count


@pytest.mark.parametrize("changed", [False, True])
async def test_refresh_pulls_the_current_reference_again(
    images: ImageEngine, agent: Agent, changed: bool
) -> None:
    update = agent.queue.handlers[UPDATE.type]
    await update(agent.queue.harness, UPDATE)
    if changed:
        images.remote[TARGET] = NEWER
        images.checkable.add(NEWER)
    refresh = Message(uuid4(), UPDATE.type, UPDATE.key, UPDATE.content)
    await update(agent.queue.harness, refresh)
    assert images.pulls == [TARGET, TARGET]
    assert len(images.probes) == (2 if changed else 1)
    assert images.deleted == ([NEW] if changed else [])
    assert not pinned(images, OLD)
    selected = docker.Images.load(agent.registry.root)
    assert selected.image == TARGET
    assert selected.current == (NEWER if changed else NEW)
    await agent.send(COMMAND)
    assert (await agent.next("ended"))["status"] == "succeeded"
    assert images.engine.created[-1]["Image"] == selected.current


@pytest.mark.parametrize(
    ("reference", "pulled", "inspected"),
    [
        (
            "registry.example.com:5000/team/session",
            {"fromImage": "registry.example.com:5000/team/session", "tag": "latest"},
            "registry.example.com:5000/team/session:latest",
        ),
        (TARGET, {"fromImage": TARGET}, TARGET),
        (
            f"team/session@{NEW}",
            {"fromImage": f"team/session@{NEW}"},
            f"team/session@{NEW}",
        ),
    ],
)
def test_pull_names_one_tag_and_inspects_the_same_image(
    monkeypatch: pytest.MonkeyPatch,
    reference: str,
    pulled: dict[str, str],
    inspected: str,
) -> None:
    calls: list[tuple[str, str, dict[str, str] | None]] = []

    def respond(
        method: str, path: str, *, params: dict[str, str] | None = None, **_: object
    ) -> httpx2.Response:
        calls.append((method, path, params))
        if method == "POST":
            return httpx2.Response(200, text='{"status":"downloaded"}\n')
        if path == "images/json":
            return httpx2.Response(200, json=[{"Id": OLD}])
        return httpx2.Response(200, json={"Id": NEW})

    monkeypatch.setattr(docker, "request", respond)
    assert docker.image_id(reference, pull=True) == (NEW, True)
    assert calls == [
        ("GET", "images/json", None),
        ("POST", "images/create", pulled),
        ("GET", f"images/{inspected}/json", None),
    ]


async def test_image_built_on_the_machine_is_used_when_it_cannot_be_pulled(
    images: ImageEngine, agent: Agent
) -> None:
    update = agent.queue.handlers[UPDATE.type]
    images.tags["luml-session:dev"] = LOCAL
    images.checkable.add(LOCAL)
    local = {**UPDATE.content, "image": "luml-session:dev"}
    await update(agent.queue.harness, Message(uuid4(), UPDATE.type, UPDATE.key, local))
    assert images.pulls == ["luml-session:dev"]
    assert docker.Images.load(agent.registry.root).current == LOCAL
    missing = {**UPDATE.content, "image": "luml-session:missing"}
    with pytest.raises(ValueError, match="Could not pull the session image"):
        await update(
            agent.queue.harness, Message(uuid4(), UPDATE.type, UPDATE.key, missing)
        )
    await agent.send(COMMAND)
    assert (await agent.next("ended"))["status"] == "succeeded"
    assert images.engine.created[-1]["Image"] == LOCAL


@pytest.mark.parametrize("version", ["0.1.0", "9.9.9"])
async def test_image_rebuilt_on_the_machine_replaces_the_pin_at_client_start(
    images: ImageEngine,
    agent: Agent,
    monkeypatch: pytest.MonkeyPatch,
    version: str,
) -> None:
    declare = AsyncMock(
        return_value=httpx2.Response(204, request=httpx2.Request("PUT", "http://test"))
    )
    monkeypatch.setattr(httpx2.AsyncClient, "put", declare)
    await agent.sweep()
    assert docker.Images.load(agent.registry.root).current == OLD
    images.tags[docker.SESSION_IMAGE] = LOCAL
    images.checkable.add(LOCAL)
    images.output = version
    await agent.sweep()
    selected = docker.Images.load(agent.registry.root)
    assert len(images.probes) == 1
    assert not images.pulls
    assert selected.current == LOCAL
    # The rebuild moved the operator's tag, so removing the pin frees the old image.
    assert images.deleted == [OLD]
    assert last_report(declare) == {
        "image": docker.SESSION_IMAGE,
        "harness_version": version,
        **SCRIPTED,
    }
    await agent.send(COMMAND)
    assert (await agent.next("ended"))["status"] == "succeeded"
    assert images.engine.created[-1]["Image"] == selected.current


async def test_machine_image_waits_for_running_sessions_and_pending_updates(
    images: ImageEngine, agent: Agent
) -> None:
    await agent.sweep()
    images.tags[docker.SESSION_IMAGE] = LOCAL
    images.checkable.add(LOCAL)
    sweep = runner.Sweep()
    await sweep(agent.queue.harness, [UPDATE])
    assert sweep.image_worker
    await sweep.image_worker
    root = agent.registry.root
    runtime = docker.DockerRuntime(root / "sessions" / uuid4().hex)
    images.engine.register(runtime.name, {"Labels": runtime.labels}, running=True)
    with pytest.raises(ValueError, match="running"):
        docker.Images.follow_machine(root, uuid4(), "scripted")
    assert docker.Images.load(root).current == OLD
    assert not images.probes


async def test_platform_update_waits_for_the_start_time_check(
    images: ImageEngine, agent: Agent, monkeypatch: pytest.MonkeyPatch
) -> None:
    await agent.sweep()
    images.tags[docker.SESSION_IMAGE] = LOCAL
    images.checkable.add(LOCAL)
    entered, release = threading.Event(), threading.Event()
    follow = docker.Images.follow_machine

    def blocked(
        cls: type[docker.Images], root: Path, check_id: UUID, harness: str
    ) -> bool:
        entered.set()
        assert release.wait(10)
        return follow(root, check_id, harness)

    monkeypatch.setattr(docker.Images, "follow_machine", classmethod(blocked))
    sweep = runner.Sweep()
    await sweep(agent.queue.harness, [])
    assert sweep.image_worker
    assert await asyncio.to_thread(entered.wait, 10)
    update = agent.queue.handlers[UPDATE.type]

    async def install() -> None:
        await update(agent.queue.harness, UPDATE)

    installing = asyncio.create_task(install())
    await asyncio.sleep(0.2)
    assert not images.pulls
    release.set()
    await sweep.image_worker
    await installing
    selected = docker.Images.load(agent.registry.root)
    assert images.pulls == [TARGET]
    assert (selected.image, selected.current) == (TARGET, NEW)


def image_update(image: str) -> Message:
    return Message(uuid4(), UPDATE.type, UPDATE.key, {**UPDATE.content, "image": image})


async def test_a_retired_pulled_image_is_deleted(
    images: ImageEngine, agent: Agent
) -> None:
    update = agent.queue.handlers[UPDATE.type]
    await update(agent.queue.harness, UPDATE)
    assert docker.Images.load(agent.registry.root).pulled == {NEW}
    images.tags["luml-session:dev"] = LOCAL
    images.checkable.add(LOCAL)
    await update(agent.queue.harness, image_update("luml-session:dev"))
    assert images.deleted == [NEW]
    assert TARGET not in images.tags
    assert not docker.Images.load(agent.registry.root).pulled


async def test_a_retired_image_found_on_the_machine_keeps_its_own_tags(
    images: ImageEngine, agent: Agent
) -> None:
    update = agent.queue.handlers[UPDATE.type]
    images.tags["luml-session:dev"] = LOCAL
    images.checkable.add(LOCAL)
    await update(agent.queue.harness, image_update("luml-session:dev"))
    assert pinned(images, LOCAL)
    assert not docker.Images.load(agent.registry.root).pulled
    await update(agent.queue.harness, UPDATE)
    assert not images.deleted
    assert not pinned(images, LOCAL)
    assert docker.image_id("luml-session:dev") == (LOCAL, False)


async def test_an_unmarked_image_from_an_older_client_is_kept(
    images: ImageEngine, agent: Agent
) -> None:
    root = agent.registry.root
    images.tags[TARGET] = NEW
    docker.pin_image(root, NEW)
    root.mkdir(parents=True, exist_ok=True)
    (root / "images.json").write_text(
        json.dumps({"image": TARGET, "current": NEW, "retired": {}})
    )
    images.tags["luml-session:dev"] = LOCAL
    images.checkable.add(LOCAL)
    await agent.queue.handlers[UPDATE.type](
        agent.queue.harness, image_update("luml-session:dev")
    )
    assert not images.deleted
    assert not pinned(images, NEW)
    assert images.tags[TARGET] == NEW


async def test_a_pull_of_an_image_already_on_the_machine_does_not_mark_it_pulled(
    images: ImageEngine, agent: Agent
) -> None:
    update = agent.queue.handlers[UPDATE.type]
    images.tags["luml-session:dev"] = LOCAL
    images.checkable.add(LOCAL)
    images.remote["luml-session:dev"] = LOCAL
    for _ in range(2):
        await update(agent.queue.harness, image_update("luml-session:dev"))
    assert images.pulls == ["luml-session:dev"] * 2
    assert not docker.Images.load(agent.registry.root).pulled
    await update(agent.queue.harness, UPDATE)
    assert not images.deleted
    assert images.tags["luml-session:dev"] == LOCAL


def test_a_pull_that_finds_the_image_under_another_tag_does_not_mark_it_pulled(
    images: ImageEngine,
) -> None:
    images.remote[TARGET] = OLD
    assert docker.image_id(TARGET, pull=True) == (OLD, False)
    assert images.pulls == [TARGET]


async def test_a_retired_pulled_image_with_other_tags_is_kept_and_forgotten(
    images: ImageEngine, agent: Agent
) -> None:
    update = agent.queue.handlers[UPDATE.type]
    await update(agent.queue.harness, UPDATE)
    assert docker.Images.load(agent.registry.root).pulled == {NEW}
    images.tags["team/operator:mine"] = NEW
    images.tags["luml-session:dev"] = LOCAL
    images.checkable.add(LOCAL)
    await update(agent.queue.harness, image_update("luml-session:dev"))
    assert images.deleted == [NEW]
    selected = docker.Images.load(agent.registry.root)
    assert not selected.retired
    assert not selected.pulled
    assert images.tags["team/operator:mine"] == NEW
    await agent.sweep()
    assert images.deleted == [NEW]


async def test_redelivered_refresh_does_not_follow_a_moved_tag(
    images: ImageEngine, agent: Agent
) -> None:
    update = agent.queue.handlers[UPDATE.type]
    await update(agent.queue.harness, UPDATE)
    images.remote[TARGET] = NEWER
    images.checkable.add(NEWER)
    await update(agent.queue.harness, UPDATE)
    assert docker.Images.load(agent.registry.root).current == NEW
    await update(agent.queue.harness, image_update(TARGET))
    assert docker.Images.load(agent.registry.root).current == NEWER


@pytest.mark.parametrize("kind", ["session image", "client image"])
def test_failed_registry_refresh_does_not_confirm_a_cached_tag(
    monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    def respond(method: str, path: str, **kwargs: object) -> httpx2.Response:
        if path == "images/json":
            return httpx2.Response(200, json=[{"Id": OLD}])
        if method == "POST":
            return httpx2.Response(200, json={"error": "registry unavailable"})
        digest = f"{TARGET.rsplit(':', 1)[0]}@{NEW}"
        return httpx2.Response(200, json={"Id": OLD, "RepoDigests": [digest]})

    monkeypatch.setattr(docker, "request", respond)
    with pytest.raises(ValueError, match=f"Could not pull the {kind}"):
        docker.image_id(TARGET, pull=True, kind=kind)


def containerd_store(
    monkeypatch: pytest.MonkeyPatch, identity: dict[str, object], *, old: bool = False
) -> list[str]:
    """An engine whose image store, as containerd does, gives local builds a digest."""
    apis: list[str] = []

    def respond(
        method: str, path: str, *, api: str = docker.API, **_: object
    ) -> httpx2.Response:
        if path == "images/json":
            return httpx2.Response(200, json=[{"Id": OLD}])
        if method == "POST":
            return httpx2.Response(200, json={"error": "pull access denied"})
        apis.append(api)
        if old and api == docker.IDENTITY_API:
            return httpx2.Response(400, json={"message": "client version too new"})
        image: dict[str, object] = {"Id": OLD, "RepoDigests": [f"team/client@{OLD}"]}
        if not old:
            image["Identity"] = identity
        return httpx2.Response(200, json=image)

    monkeypatch.setattr(docker, "request", respond)
    return apis


def test_a_local_build_in_the_containerd_store_needs_no_registry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    containerd_store(monkeypatch, {"Build": [{"Ref": "abc"}]})
    image = docker.image_id("team/client:dev", pull=True, kind="client image")
    assert image == (OLD, False)


@pytest.mark.parametrize(
    "source", ["docker.io/team/client", "registry.example.com/team/client"]
)
def test_a_registry_copy_in_the_containerd_store_needs_its_registry(
    monkeypatch: pytest.MonkeyPatch, source: str
) -> None:
    containerd_store(monkeypatch, {"Pull": [{"Repository": source}]})
    reference = f"{source.removeprefix('docker.io/')}:dev"
    with pytest.raises(ValueError, match="Could not pull the client image"):
        docker.image_id(reference, pull=True, kind="client image")


def test_a_registry_copy_tagged_under_another_name_is_a_local_image(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    containerd_store(monkeypatch, {"Pull": [{"Repository": "docker.io/library/base"}]})
    image = docker.image_id("team/client:dev", pull=True, kind="client image")
    assert image == (OLD, False)


def test_an_engine_without_image_identity_falls_back_to_digests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    apis = containerd_store(monkeypatch, {}, old=True)
    with pytest.raises(ValueError, match="Could not pull the client image"):
        docker.image_id("team/client:dev", pull=True, kind="client image")
    assert apis == [docker.IDENTITY_API, docker.API]


@pytest.mark.parametrize("harness", ["claude", "codex", "opencode"])
def test_cli_alone_cannot_pass_the_session_image_probe(harness: str) -> None:
    command = docker.version_command(harness, "docker")
    # A working executable in a Python environment without the runner package.
    command = [
        sys.executable if arg == f"/usr/local/bin/{harness}" else arg for arg in command
    ]
    result = subprocess.run(
        [command[0], "-S", *command[1:]], capture_output=True, check=False, timeout=5
    )
    assert result.returncode != 0
    assert b"luml_session_runner" in result.stderr


@pytest.mark.parametrize("saved", [False, True])
async def test_refresh_replay_after_crash_during_selection(
    images: ImageEngine, agent: Agent, monkeypatch: pytest.MonkeyPatch, saved: bool
) -> None:
    update = agent.queue.handlers[UPDATE.type]
    save = docker.Images.save

    def crash(selection: docker.Images, root: Path) -> None:
        if selection.current != NEW or saved:
            save(selection, root)
        if selection.current == NEW:
            raise OSError("Client stopped")

    with monkeypatch.context() as patch:
        patch.setattr(docker.Images, "save", crash)
        with pytest.raises(OSError, match="Client stopped"):
            await update(agent.queue.harness, UPDATE)
    images.remote[TARGET] = NEWER
    images.checkable.add(NEWER)
    await update(agent.queue.harness, UPDATE)
    assert docker.Images.load(agent.registry.root).current == (NEW if saved else NEWER)
