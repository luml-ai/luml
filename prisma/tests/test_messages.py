import asyncio
import hashlib
import json
import math
import time
from functools import partial
from io import BytesIO
from pathlib import Path
from typing import cast
from uuid import UUID
from zipfile import ZipFile

import httpx2
import pytest

from luml_prisma.client import Identity, run
from luml_prisma.harness import MockHarness
from luml_prisma.messages import (
    MIN_REQUESTED_WAIT,
    Message,
    MessageQueue,
    PlatformRefusedError,
    PollHandler,
    check_response,
)


def delivery(number: int, key: str | None, kind: str = "probe") -> dict[str, object]:
    return {
        "id": str(UUID(int=number)),
        "type": kind,
        "key": key,
        "content": {"number": number},
    }


@pytest.mark.parametrize("work_waiting", [False, True], ids=["empty", "work"])
async def test_poll_after_suspension_applies_current_role_before_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, work_waiting: bool
) -> None:
    now = 1_800_000_000.0
    monkeypatch.setattr(time, "time", lambda: now)
    role = "Original instructions"
    waiting: list[dict[str, object]] = []
    roles_used: list[object] = []

    async def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/setup":
            await asyncio.sleep(0)
            return httpx2.Response(200, json={"role": role})
        if request.url.path == "/poll" and waiting:
            return httpx2.Response(200, json=waiting)
        return httpx2.Response(204)

    async def work(harness: MockHarness, message: Message) -> None:
        roles_used.append(harness.setup["role"])

    harness = MockHarness("mock", {}, tmp_path)
    async with (
        httpx2.AsyncClient(
            base_url="https://platform.example", transport=httpx2.MockTransport(respond)
        ) as client,
        asyncio.TaskGroup() as tasks,
    ):
        queue = MessageQueue(client, harness, 30)
        queue.handlers["probe"] = work
        await queue.fetch_setup()
        await queue.poll(tasks)
        assert harness.setup["role"] == role

        role = "Changed while offline"
        now += 2 * 24 * 60 * 60
        if work_waiting:
            waiting.append(delivery(1, None))
        await queue.poll(tasks)
    assert harness.setup["role"] == role
    assert roles_used == ([role] if work_waiting else [])


@pytest.mark.parametrize("kind", ["memory backup", "memory restore"])
async def test_role_changes_during_memory_transfer_and_confirmation(
    tmp_path: Path, kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = MockHarness("mock", {"memory": {"version": 1}}, tmp_path / "memory")
    harness.memory.mkdir()
    rows = [delivery(1, "memory", kind)]
    transferring, confirming = asyncio.Event(), asyncio.Event()
    release_transfer, release_confirmation = asyncio.Event(), asyncio.Event()
    role_applied = asyncio.Event()
    role = ""
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("note", "saved")
    data = stream.getvalue()
    receipt = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}

    async def bucket(request: httpx2.Request) -> httpx2.Response:
        transferring.set()
        await release_transfer.wait()
        content = data if request.method == "GET" else b""
        return httpx2.Response(200, stream=httpx2.ByteStream(content))

    async def respond(request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        if path == "/poll":
            return httpx2.Response(200, json=rows)
        if path == "/setup":
            return httpx2.Response(200, json={"role": role})
        if path.endswith("/transfer"):
            return httpx2.Response(
                200,
                json={"url": "https://bucket.example/checkpoint", "receipt": receipt},
            )
        if path == f"/messages/{UUID(int=1)}/confirm":
            assert json.loads(request.content) == {"status": "done"}
            if not confirming.is_set():
                confirming.set()
                return httpx2.Response(503)
            await release_confirmation.wait()
        elif path.endswith("/confirm"):
            assert json.loads(request.content) == {"status": "done"}
            role_applied.set()
        return httpx2.Response(204)

    async with (
        asyncio.timeout(3),
        httpx2.AsyncClient(
            base_url="https://platform.example", transport=httpx2.MockTransport(respond)
        ) as client,
        asyncio.TaskGroup() as tasks,
    ):
        monkeypatch.setattr(
            httpx2,
            "AsyncClient",
            partial(httpx2.AsyncClient, transport=httpx2.MockTransport(bucket)),
        )
        queue = MessageQueue(client, harness, 0)
        await queue.poll(tasks)
        for number, (stage, release) in enumerate(
            [(transferring, release_transfer), (confirming, release_confirmation)], 2
        ):
            await stage.wait()
            role = f"Role {number}"
            rows[:] = [rows[0], delivery(number, "role", "setup changed")]
            role_applied.clear()
            await queue.poll(tasks)
            await role_applied.wait()
            assert harness.setup["role"] == role
            release.set()


async def test_independent_keys_run_concurrently_across_polls(tmp_path: Path) -> None:
    agent = MockHarness("mock", {}, tmp_path)
    a1 = delivery(1, "A")
    initial = [a1]
    pending = [
        a1,
        delivery(2, "A"),
        delivery(3, "B"),
        delivery(4, None),
        delivery(5, None),
    ]
    batches = iter((initial, pending))
    first_started = asyncio.Event()
    release = asyncio.Event()
    other_keys_done = asyncio.Event()
    started: list[int] = []
    confirmed: list[int] = []

    async def probe(harness: MockHarness, message: Message) -> None:
        assert harness is agent
        number = message.id.int
        assert message.content == {"number": number}
        started.append(number)
        if number == 1:
            first_started.set()
        if number in {1, 4}:
            await release.wait()

    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/poll":
            return httpx2.Response(200, json=next(batches))
        number = UUID(request.url.path.split("/")[2]).int
        assert json.loads(request.content) == {"status": "done"}
        confirmed.append(number)
        if {3, 5} <= set(confirmed):
            other_keys_done.set()
        return httpx2.Response(204)

    async with (
        httpx2.AsyncClient(
            base_url="https://platform.example", transport=httpx2.MockTransport(respond)
        ) as client,
        asyncio.TaskGroup() as tasks,
    ):
        queue = MessageQueue(client, agent, 30)
        queue.handlers["probe"] = probe
        await queue.poll(tasks)
        await asyncio.wait_for(first_started.wait(), 2)
        await queue.poll(tasks)
        await asyncio.wait_for(other_keys_done.wait(), 2)
        assert 2 not in started
        release.set()

    assert sorted(confirmed) == [1, 2, 3, 4, 5]
    assert started.index(1) < started.index(2)
    assert confirmed.index(1) < confirmed.index(2)


@pytest.mark.parametrize("remaining", [None, [], [delivery(3, "A")]])
async def test_poll_discards_withdrawn_work_behind_a_busy_handler(
    tmp_path: Path, remaining: list[dict[str, object]] | None
) -> None:
    busy, release = asyncio.Event(), asyncio.Event()
    started: list[int] = []
    confirmed: list[int] = []
    responses = iter(
        [
            httpx2.Response(200, json=[delivery(i, "A") for i in (1, 2, 3)]),
            httpx2.Response(204)
            if remaining is None
            else httpx2.Response(200, json=remaining),
        ]
    )

    async def probe(harness: MockHarness, message: Message) -> None:
        started.append(message.id.int)
        if message.id.int == 1:
            busy.set()
            await release.wait()

    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/poll":
            return next(responses)
        confirmed.append(UUID(request.url.path.split("/")[2]).int)
        return httpx2.Response(204)

    async with (
        httpx2.AsyncClient(
            base_url="https://platform.example", transport=httpx2.MockTransport(respond)
        ) as client,
        asyncio.TaskGroup() as tasks,
    ):
        queue = MessageQueue(client, MockHarness("mock", {}, tmp_path), 30)
        queue.handlers["probe"] = probe
        await queue.poll(tasks)
        await asyncio.wait_for(busy.wait(), 2)
        await queue.poll(tasks)
        release.set()

    assert started == confirmed == ([1, 3] if remaining else [1])


async def test_stale_poll_during_confirmation_does_not_rerun_handler(
    tmp_path: Path,
) -> None:
    row = delivery(1, "A")
    confirming = asyncio.Event()
    finish_confirm = asyncio.Event()
    polled = asyncio.Event()
    finish_poll = asyncio.Event()
    attempts: list[dict[str, str]] = []
    calls: list[UUID] = []

    async def probe(harness: MockHarness, message: Message) -> None:
        calls.append(message.id)

    async def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/poll":
            if confirming.is_set():
                polled.set()
                await finish_poll.wait()
            return httpx2.Response(200, json=[row])
        attempts.append(json.loads(request.content))
        if len(attempts) == 1:
            raise httpx2.ReadError("lost confirmation response")
        confirming.set()
        await finish_confirm.wait()
        return httpx2.Response(204)

    async with (
        httpx2.AsyncClient(
            base_url="https://platform.example", transport=httpx2.MockTransport(respond)
        ) as client,
        asyncio.TaskGroup() as tasks,
    ):
        queue = MessageQueue(client, MockHarness("mock", {}, tmp_path), 0.001)
        queue.handlers["probe"] = probe
        async with asyncio.TaskGroup() as first_batch:
            await queue.poll(first_batch)
            await asyncio.wait_for(confirming.wait(), 2)
            second_poll = tasks.create_task(queue.poll(tasks))
            await asyncio.wait_for(polled.wait(), 2)
            finish_confirm.set()
        finish_poll.set()
        await second_poll
    assert calls == [UUID(int=1)]
    assert attempts == [{"status": "done"}, {"status": "done"}]


@pytest.mark.parametrize(
    ("problem", "reason"),
    [("  \x00 ", "ValueError"), ("oops", "oops"), ("a" * 2049, "a" * 2048)],
)
async def test_individual_outcomes_and_setup_refresh(
    tmp_path: Path, problem: str, reason: str
) -> None:
    responses: list[tuple[int, dict[str, str]]] = []
    setups = iter((503, 200))
    rows = [
        delivery(1, "A", "unknown"),
        delivery(2, "A"),
        delivery(3, "A", "setup changed"),
    ]

    async def fail(harness: MockHarness, message: Message) -> None:
        raise ValueError(problem)

    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/poll":
            return httpx2.Response(200, json=rows)
        if request.url.path == "/setup":
            return httpx2.Response(next(setups), json={"name": "new", "extension": 7})
        number = UUID(request.url.path.split("/")[2]).int
        responses.append((number, json.loads(request.content)))
        if number == 1:
            return httpx2.Response(404, json={"detail": "Agent message not found"})
        return httpx2.Response(204)

    harness = MockHarness("mock", {}, tmp_path)
    async with (
        httpx2.AsyncClient(
            base_url="https://platform.example", transport=httpx2.MockTransport(respond)
        ) as client,
        asyncio.TaskGroup() as tasks,
    ):
        queue = MessageQueue(client, harness, 0.001)
        queue.handlers["probe"] = fail
        await queue.poll(tasks)
    assert responses == [
        (1, {"status": "not supported"}),
        (2, {"status": "failed", "reason": reason}),
        (3, {"status": "done"}),
    ]
    assert harness.setup == {"name": "new", "extension": 7}


async def test_malformed_platform_data_is_retried_before_dispatch(
    tmp_path: Path,
) -> None:
    harness = MockHarness("mock", {}, tmp_path / "memory")
    harness.setup = {"name": "previous"}
    current_setup = {"name": "current"}
    malformed_setups = iter([b"{", b"[]"])
    prefix = delivery(1, "A")
    second = delivery(2, "A")
    malformed_rows = [
        None,
        {},
        second | {"id": 2},
        second | {"id": "not-a-uuid"},
        second | {"type": []},
        second | {"type": " "},
        second | {"key": {}},
        second | {"content": ["invalid"]},
    ]
    good = delivery(3, None, "extension")
    del good["key"]
    batches = iter(
        [
            b"[",
            b"{}",
            *(json.dumps([prefix, row]).encode() for row in malformed_rows),
            json.dumps([good]).encode(),
        ]
    )
    confirmations: list[str] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        if path == "/setup":
            invalid = next(malformed_setups, None)
            if invalid is not None:
                assert harness.setup == {"name": "previous"}
                return httpx2.Response(200, content=invalid)
            return httpx2.Response(200, json=current_setup)
        if path == "/poll":
            assert harness.setup == current_setup
            batch = next(batches, None)
            if batch is not None:
                return httpx2.Response(200, content=batch)
            if confirmations:
                return httpx2.Response(401, json={"detail": "Not authenticated"})
        if path.endswith("/confirm"):
            confirmations.append(path)
            assert json.loads(request.content) == {"status": "not supported"}
        return httpx2.Response(204)

    identity = Identity("https://platform.example", "pair_first")
    async with httpx2.AsyncClient(
        base_url=identity.platform_url, transport=httpx2.MockTransport(respond)
    ) as client:
        with pytest.raises(ValueError, match="HTTP 401"):
            await asyncio.wait_for(
                run(client, harness, identity, tmp_path / "identity.json", 0.001), 2
            )
    assert confirmations == [f"/messages/{UUID(int=3)}/confirm"]


async def test_refusal_inside_a_handler_fails_only_that_message(
    tmp_path: Path,
) -> None:
    outcomes: list[dict[str, str]] = []

    async def refused(harness: MockHarness, message: Message) -> None:
        raise PlatformRefusedError("Platform refused the agent request (HTTP 401)")

    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/poll":
            return httpx2.Response(200, json=[delivery(1, None)])
        outcomes.append(json.loads(request.content))
        return httpx2.Response(204)

    async with (
        httpx2.AsyncClient(
            base_url="https://platform.example", transport=httpx2.MockTransport(respond)
        ) as client,
        asyncio.TaskGroup() as tasks,
    ):
        queue = MessageQueue(client, MockHarness("mock", {}, tmp_path), 0.001)
        queue.handlers["probe"] = refused
        await queue.poll(tasks)
    assert outcomes == [
        {"status": "failed", "reason": "Platform refused the agent request (HTTP 401)"}
    ]


@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(401, json={"detail": "Not authenticated"}),
        httpx2.Response(401, text="Unauthorized"),
        httpx2.Response(403, json={"detail": "Not authenticated"}),
        httpx2.Response(404),
        httpx2.Response(308, headers={"Location": "https://other.example"}),
    ],
    ids=["platform-refusal", "ingress-401", "403", "404", "redirect"],
)
def test_only_the_platform_refusal_of_the_key_is_final(
    response: httpx2.Response,
) -> None:
    response.request = httpx2.Request("POST", "https://platform.example/poll")
    final = response.status_code == 401 and response.text.startswith("{")
    with pytest.raises(PlatformRefusedError if final else httpx2.HTTPStatusError):
        check_response(response)


@pytest.mark.parametrize("managed", [True, False])
async def test_handler_can_protect_only_the_time_it_uses_memory(
    tmp_path: Path, managed: bool
) -> None:
    harness = MockHarness("test", {}, tmp_path)
    if managed:
        harness.manages_memory.add("probe")
    active: list[tuple[int, int]] = []

    async def handler(harness: MockHarness, message: Message) -> None:
        work = harness.work
        active.append((work._active, work.memory._active))
        if managed:
            async with work.memory.running():
                active.append((work._active, work.memory._active))

    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/poll":
            return httpx2.Response(200, json=[delivery(1, None)])
        assert json.loads(request.content) == {"status": "done"}
        return httpx2.Response(204)

    async with (
        httpx2.AsyncClient(
            base_url="https://platform.example", transport=httpx2.MockTransport(respond)
        ) as client,
        asyncio.TaskGroup() as tasks,
    ):
        queue = MessageQueue(client, harness, 1)
        queue.handlers["probe"] = handler
        await queue.poll(tasks)
    assert active == ([(1, 0), (1, 1)] if managed else [(1, 1)])
    assert not harness.work._active
    assert not harness.work.memory._active


async def test_poll_hook_sees_snapshot_before_delivery(tmp_path: Path) -> None:
    rows = [delivery(1, None)]
    observed: list[list[UUID]] = []

    async def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/poll":
            return httpx2.Response(200, json=rows)
        assert observed == [[UUID(int=1)]]
        return httpx2.Response(204)

    async def observe(harness: MockHarness, messages: list[Message]) -> None:
        assert harness.memory == tmp_path
        observed.append([message.id for message in messages])

    async with httpx2.AsyncClient(
        base_url="https://platform.example", transport=httpx2.MockTransport(respond)
    ) as client:
        queue = MessageQueue(client, MockHarness("test", {}, tmp_path), 1)
        queue.poll_handlers.append(observe)
        async with asyncio.TaskGroup() as tasks:
            await queue.poll(tasks)
        rows.clear()
        async with asyncio.TaskGroup() as tasks:
            await queue.poll(tasks)
    assert observed == [[UUID(int=1)], []]


async def test_poll_returns_the_earliest_valid_handler_request(tmp_path: Path) -> None:
    answers: list[tuple[object, ...]] = [
        (None, None),
        (12, None, 40.0),
        (float("nan"), -5, 0, float("inf")),
        (0.2, 30),
    ]
    current: tuple[object, ...] = ()

    def handler(index: int) -> PollHandler:
        async def answer(harness: MockHarness, messages: list[Message]) -> object:
            return current[index] if index < len(current) else None

        return cast(PollHandler, answer)

    async with httpx2.AsyncClient(
        base_url="https://platform.example",
        transport=httpx2.MockTransport(lambda _: httpx2.Response(204)),
    ) as client:
        queue = MessageQueue(client, MockHarness("test", {}, tmp_path), 30)
        queue.poll_handlers.extend(handler(index) for index in range(4))
        requested = []
        async with asyncio.TaskGroup() as tasks:
            for answer in answers:
                current = answer
                requested.append(await queue.poll(tasks))
    assert requested == [math.inf, 12, math.inf, MIN_REQUESTED_WAIT]


@pytest.mark.parametrize(
    ("planned", "gap", "refetched"),
    [(30, 149, False), (30, 150, True), (600, 719, False), (600, 720, True)],
)
async def test_planned_wait_does_not_count_as_offline(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    planned: float,
    gap: float,
    refetched: bool,
) -> None:
    now = 1_800_000_000.0
    monkeypatch.setattr(time, "time", lambda: now)
    paths: list[str] = []

    def respond(request: httpx2.Request) -> httpx2.Response:
        paths.append(request.url.path)
        if request.url.path == "/setup":
            return httpx2.Response(200, json={})
        return httpx2.Response(204)

    async with httpx2.AsyncClient(
        base_url="https://platform.example", transport=httpx2.MockTransport(respond)
    ) as client:
        queue = MessageQueue(client, MockHarness("test", {}, tmp_path), 30)
        await queue.fetch_messages()
        queue.planned_wait = planned
        now += gap
        await queue.fetch_messages()
    assert paths == ["/poll", "/poll", "/setup"] if refetched else ["/poll", "/poll"]


@pytest.mark.parametrize(
    "reply",
    [
        httpx2.Response(200, text="gateway login"),
        httpx2.Response(404, text="route unavailable"),
        httpx2.Response(410, text="upstream gone"),
        httpx2.Response(404, json={"detail": "Not Found"}),
        httpx2.Response(202),
    ],
)
async def test_bad_confirmation_does_not_repeat_the_handler(
    tmp_path: Path, reply: httpx2.Response
) -> None:
    waiting = [delivery(1, "A")]
    calls: list[UUID] = []
    outcomes: list[bytes] = []

    async def work(harness: MockHarness, message: Message) -> None:
        calls.append(message.id)

    def respond(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/poll":
            return httpx2.Response(200, json=waiting)
        outcomes.append(request.content)
        if len(outcomes) == 1:
            return reply
        waiting.clear()
        return httpx2.Response(204)

    async with httpx2.AsyncClient(
        base_url="https://platform.example", transport=httpx2.MockTransport(respond)
    ) as client:
        queue = MessageQueue(client, MockHarness("test", {}, tmp_path), 0)
        queue.handlers["probe"] = work
        for _ in range(2):
            async with asyncio.TaskGroup() as tasks:
                await queue.poll(tasks)
    assert calls == [UUID(int=1)]
    assert len(outcomes) == 2
    assert outcomes[0] == outcomes[1]


def fail_memory_switch(
    monkeypatch: pytest.MonkeyPatch, memory: Path, stage: str, lost: asyncio.Event
) -> None:
    loop = asyncio.get_running_loop()
    rename = Path.rename
    replace = Path.replace
    failures = 0

    def move(path: Path, target: Path) -> Path:
        nonlocal failures
        if stage == "rollback" and target == memory and failures < 2:
            failures += 1
            if failures == 2:
                loop.call_soon_threadsafe(lost.set)
            raise OSError("Temporary storage outage")
        return rename(path, target)

    def publish(path: Path, target: Path) -> Path:
        nonlocal failures
        if (
            stage == "receipt"
            and target.name == ".last-memory-restore"
            and not failures
        ):
            failures += 1
            loop.call_soon_threadsafe(lost.set)
            raise OSError("Temporary storage outage")
        return replace(path, target)

    monkeypatch.setattr(Path, "rename", move)
    monkeypatch.setattr(Path, "replace", publish)


@pytest.mark.parametrize("stage", ["rollback", "receipt"])
async def test_restore_settles_before_releasing_memory_or_confirming(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stage: str
) -> None:
    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / "note").write_text("before")
    harness = MockHarness("mock", {"memory": {"version": 1}}, memory)
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        archive.writestr("note", "installed")
    data = stream.getvalue()
    receipt = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    restored = asyncio.Event()
    lost = asyncio.Event()
    outcomes: list[str] = []
    observed: list[str] = []
    rows = [delivery(1, "memory", "memory restore")]
    fail_memory_switch(monkeypatch, memory, stage, lost)

    def platform(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/poll":
            return httpx2.Response(200, json=rows)
        if request.url.path.endswith("/transfer"):
            return httpx2.Response(
                200, json={"url": "https://bucket.test/checkpoint", "receipt": receipt}
            )
        if request.url.path == f"/messages/{UUID(int=1)}/confirm":
            outcomes.append(json.loads(request.content)["status"])
            restored.set()
        return httpx2.Response(204)

    def download(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, stream=httpx2.ByteStream(data))

    async def probe(harness: MockHarness, message: Message) -> None:
        harness.memory.mkdir(exist_ok=True)
        note = harness.memory / "note"
        observed.append(note.read_text() if note.exists() else "missing")
        note.write_text("later")

    async with (
        asyncio.timeout(5),
        httpx2.AsyncClient(
            base_url="https://platform.test", transport=httpx2.MockTransport(platform)
        ) as client,
        asyncio.TaskGroup() as tasks,
    ):
        monkeypatch.setattr(
            httpx2,
            "AsyncClient",
            partial(httpx2.AsyncClient, transport=httpx2.MockTransport(download)),
        )
        queue = MessageQueue(client, harness, 0)
        queue.handlers["probe"] = probe
        await queue.poll(tasks)
        await lost.wait()
        rows.append(delivery(2, "work"))
        await queue.poll(tasks)
        await restored.wait()
    assert observed == ["before" if stage == "rollback" else "installed"]
    assert outcomes == ["failed" if stage == "rollback" else "done"]
    assert not (tmp_path / ".memory-restore").exists()
    assert (memory / "note").read_text() == "later"
    assert (tmp_path / ".last-memory-restore").exists() == (stage == "receipt")


async def test_replacement_during_poll_leaves_work_for_new_client(
    tmp_path: Path,
) -> None:
    async def respond(request: httpx2.Request) -> httpx2.Response:
        queue.replaced = True
        return httpx2.Response(200, json=[delivery(1, None)])

    async with (
        httpx2.AsyncClient(
            base_url="https://platform.example", transport=httpx2.MockTransport(respond)
        ) as client,
        asyncio.TaskGroup() as tasks,
    ):
        queue = MessageQueue(client, MockHarness("test", {}, tmp_path), 30)
        await queue.poll(tasks)
        assert not queue.processing
