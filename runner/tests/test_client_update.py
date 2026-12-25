import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from luml_session_runner.client_update import (
    ANNOTATION,
    CAPABILITY,
    CHANGED,
    GUARD_JOB_SECONDS,
    GUARD_MARGIN_SECONDS,
    LOST,
    NOT_SWITCHED,
    POLL_SECONDS,
    REASON_LIMIT,
    RECORD,
    REPLACED,
    UPDATE_LABEL,
    WATCHDOG_MARGIN_SECONDS,
    ChangedError,
    ClientContainer,
    Deployment,
    DockerHandover,
    GuardPlan,
    KubernetesHandover,
    Marker,
    NotClientError,
    PodImage,
    Record,
    Records,
    annotated_reference,
    annotation,
    guard,
    label_of,
    marker_of,
    with_output,
)

SLOT = "luml-prisma-client"
ASIDE = f"{SLOT}-previous"
OLD_IMAGE = "sha256:" + "a" * 64
NEW_IMAGE = "sha256:" + "b" * 64
TARGET = "registry.example.com/prisma/luml-client:0.2.0"
CHECKED = json.dumps({"client": "0.2.0", "runner": "0.1.0", CAPABILITY: 1})
LIMIT = 60.0


class GoneError(Exception):
    """The container of the calling client was removed: its process ended."""


class StuckError(Exception):
    """A client waited longer than a test allows."""


@dataclass
class Clock:
    now: float = 0.0
    budget: int = 200
    hooks: list[Callable[[], object]] = field(default_factory=list)

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.budget -= 1
        if self.budget < 0:
            raise StuckError
        self.now += seconds
        for hook in list(self.hooks):
            hook()


class Engine:
    def __init__(self) -> None:
        self.containers: dict[str, ClientContainer] = {}
        self.tags = {"luml-client:0.1.0": OLD_IMAGE, TARGET: NEW_IMAGE}
        self.logs: dict[str, str] = {}
        self.crashing: set[str] = set()
        self.failing_checks: set[str] = set()
        self.not_clients: set[str] = set()
        self.checks: list[str] = []
        self.check_output = CHECKED
        self.clones: list[tuple[str, str, str]] = []
        # Another removal of these is in progress: Docker answers 409, they stay.
        self.removing: set[str] = set()
        self.failing_removals: set[str] = set()
        self.failing_renames = 0
        self.failing_finds = 0

    def run(self, name: str, image: str = OLD_IMAGE) -> str:
        container_id = uuid4().hex * 2
        reference = next(ref for ref, value in self.tags.items() if value == image)
        self.containers[container_id] = ClientContainer(
            container_id, name, image, reference, True, False, 0
        )
        return container_id

    def view(self, me: str) -> View:
        return View(self, me)


class View:
    """The Docker API as one client sees it; its calls end once it is removed."""

    def __init__(self, engine: Engine, me: str) -> None:
        self.engine = engine
        self.me = me

    def alive(self) -> dict[str, ClientContainer]:
        if self.me not in self.engine.containers:
            raise GoneError
        return self.engine.containers

    def find(self, name: str) -> ClientContainer | None:
        containers = self.alive()
        if self.engine.failing_finds:
            self.engine.failing_finds -= 1
            raise OSError("Docker engine unavailable")
        return next((c for c in containers.values() if name in (c.id, c.name)), None)

    def rename(self, container: str, name: str) -> None:
        containers = self.alive()
        if self.engine.failing_renames:
            self.engine.failing_renames -= 1
            raise ValueError("Docker POST rename failed (HTTP 500)")
        if any(c.name == name for c in containers.values()):
            raise ValueError("Docker POST rename failed (HTTP 409)")
        containers[container] = replace(containers[container], name=name)

    def clone(
        self, source: str, name: str, reference: str, labels: dict[str, str]
    ) -> str:
        containers = self.alive()
        if any(c.name == name for c in containers.values()):
            raise ValueError("Docker POST containers/create failed (HTTP 409)")
        container_id = uuid4().hex * 2
        containers[container_id] = ClientContainer(
            container_id,
            name,
            self.engine.tags[reference],
            reference,
            False,
            True,
            0,
            containers[source].labels | labels,
        )
        self.engine.clones.append((source, name, reference))
        return container_id

    def start(self, container: str) -> None:
        containers = self.alive()
        started = containers[container]
        crashed = started.image in self.engine.crashing
        containers[container] = replace(
            started, created=False, running=not crashed, restarts=2 if crashed else 0
        )

    def remove(self, container: str) -> None:
        containers = self.alive()
        if container in self.engine.failing_removals:
            raise OSError("Docker engine unavailable")
        if container not in self.engine.removing:
            containers.pop(container, None)
        self.alive()

    def output(self, container: str) -> str:
        return self.engine.logs.get(container, "")

    def resolve(self, reference: str) -> str:
        if reference not in self.engine.tags:
            raise ValueError("Could not pull the client image")
        return self.engine.tags[reference]

    def check(self, probe: Path, image: str) -> str:
        self.engine.checks.append(image)
        if image in self.engine.failing_checks:
            raise ValueError("The client image failed its check.")
        if image in self.engine.not_clients:
            raise NotClientError
        return self.engine.check_output


@pytest.fixture
def records(tmp_path: Path) -> Records:
    return Records(tmp_path)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def engine() -> Engine:
    return Engine()


class Container(DockerHandover):
    """A container's start wrapper; the watch for its time limit is only recorded."""

    def __init__(
        self, engine: Engine, records: Records, clock: Clock, container: str
    ) -> None:
        super().__init__(
            records,
            engine.view(container),
            container,
            SLOT,
            limit=LIMIT,
            clock=clock.time,
            sleep=clock.sleep,
        )
        self.watched: list[Record] = []

    def watch(self, record: Record) -> None:
        self.watched.append(record)


def client(engine: Engine, records: Records, clock: Clock, container: str) -> Container:
    return Container(engine, records, clock, container)


def requested(old: DockerHandover, message: UUID | None = None) -> Record:
    record = old.prepare(Path("probe"), message or uuid4(), TARGET)
    assert record is not None
    old.begin(record)
    return record


def slot_holder(engine: Engine) -> ClientContainer:
    return next(c for c in engine.containers.values() if c.name == SLOT)


def new_container(engine: Engine, old_id: str) -> ClientContainer | None:
    return next(
        (c for c in engine.containers.values() if c.name == SLOT and c.id != old_id),
        None,
    )


def handed_over(engine: Engine, records: Records, clock: Clock) -> tuple[str, str]:
    """The previous client stood aside and created the new one, then stopped."""
    old_id = engine.run(SLOT)
    requested(client(engine, records, clock, old_id))
    clock.budget = 1
    with pytest.raises(StuckError):
        client(engine, records, clock, old_id).settle()
    clock.budget = 200
    return old_id, slot_holder(engine).id


def only_client(engine: Engine) -> ClientContainer:
    [current] = engine.containers.values()
    assert current.name == SLOT
    return current


def test_handover_confirms_and_removes_the_previous_client(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old_id = engine.run(SLOT)
    old = client(engine, records, clock, old_id)
    assert old.capable()
    record = requested(old)
    assert engine.checks == [NEW_IMAGE]
    confirmed: list[bool] = []

    def new_client_starts() -> None:
        new = client(engine, records, clock, slot_holder(engine).id)
        new.settle()
        confirmed.append(new.redelivered(record.message))

    clock.hooks.append(new_client_starts)
    # The old client restarts into its start wrapper, which stands by.
    with pytest.raises(GoneError):
        old.settle()
    assert confirmed == [True]
    [(source, name, reference)] = engine.clones
    assert (source, name, reference) == (old_id, SLOT, TARGET)
    [current] = engine.containers.values()
    assert current.name == SLOT
    assert current.image == NEW_IMAGE
    assert current.running
    label = label_of(current)
    assert label
    assert (label.message, label.previous) == (record.message, old_id)
    saved = records.load()
    assert saved
    assert saved.state == "confirmed"
    assert saved.starts == 1
    new = client(engine, records, clock, current.id)
    assert new.capable()
    assert new.own_image() == (TARGET, NEW_IMAGE)
    # A redelivery after the success finds it done.
    assert new.redelivered(record.message)


def test_checks_refuse_before_anything_changes(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old_id = engine.run(SLOT)
    old = client(engine, records, clock, old_id)
    with pytest.raises(ValueError, match="Could not pull the client image"):
        old.prepare(Path("probe"), uuid4(), "registry.example.com/missing:1")
    engine.failing_checks.add(NEW_IMAGE)
    with pytest.raises(ValueError, match="failed its check"):
        old.prepare(Path("probe"), uuid4(), TARGET)
    # The image the client already runs: done, and nothing changes.
    assert old.prepare(Path("probe"), uuid4(), "luml-client:0.1.0") is None
    assert not records.path.exists()
    assert not engine.clones
    assert slot_holder(engine).id == old_id


@pytest.mark.parametrize(
    "output",
    ["", "booting\n", "not json\n", json.dumps({"client": "1", "runner": "1"})],
)
def test_an_image_without_the_update_check_is_refused(
    engine: Engine, records: Records, clock: Clock, output: str
) -> None:
    old = client(engine, records, clock, engine.run(SLOT))
    engine.check_output = output
    with pytest.raises(ValueError, match="cannot update this client"):
        old.prepare(Path("probe"), uuid4(), TARGET)


def test_a_second_request_while_one_is_in_flight_is_refused(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old = client(engine, records, clock, engine.run(SLOT))
    record = requested(old)
    with pytest.raises(ValueError, match="Another client update is in progress"):
        old.redelivered(uuid4())
    with pytest.raises(ValueError, match="Another client update is in progress"):
        old.begin(record.model_copy(update={"message": uuid4()}))
    with pytest.raises(ValueError, match="in progress"):
        old.redelivered(record.message)


def test_new_client_never_confirms_and_the_previous_one_runs_again(
    engine: Engine,
    records: Records,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret-login")
    old_id = engine.run(SLOT)
    old = client(engine, records, clock, old_id)
    record = requested(old)

    def new_client_writes() -> None:
        new = slot_holder(engine)
        if new.id != old_id:
            engine.logs[new.id] = "Platform unavailable. Retrying.\nsk-secret-login\n"

    clock.hooks.append(new_client_writes)
    old.settle()
    [current] = engine.containers.values()
    assert (current.id, current.name) == (old_id, SLOT)
    saved = records.load()
    assert saved
    assert saved.state == "failed"
    assert saved.reason
    assert saved.reason.startswith(
        "The new client did not confirm the update within 60 seconds."
    )
    assert "Platform unavailable. Retrying." in saved.reason
    assert "sk-secret-login" not in saved.reason
    assert clock.now >= LIMIT
    # The previous client answers the redelivery with the reason, once and for all.
    with pytest.raises(ValueError, match="did not confirm the update"):
        old.redelivered(record.message)
    # A new request may try again.
    assert not old.redelivered(uuid4())
    retry = requested(old)
    assert retry.state == "starting"


def test_new_client_that_exits_at_once_is_removed(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old_id = engine.run(SLOT)
    engine.crashing.add(NEW_IMAGE)
    old = client(engine, records, clock, old_id)
    record = requested(old)
    old.settle()
    [current] = engine.containers.values()
    assert (current.id, current.name) == (old_id, SLOT)
    saved = records.load()
    assert saved
    assert saved.reason == "The new client kept exiting."
    assert clock.now < LIMIT
    with pytest.raises(ValueError, match="kept exiting"):
        old.redelivered(record.message)


def test_crash_after_the_rename_resumes_the_handover(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old_id = engine.run(SLOT)
    old = client(engine, records, clock, old_id)
    record = requested(old)
    old.api.rename(old_id, ASIDE)
    # The previous container restarts under its new name: it never runs the client.
    confirmed: list[bool] = []

    def new_client_starts() -> None:
        new = client(engine, records, clock, slot_holder(engine).id)
        new.settle()
        confirmed.append(new.redelivered(record.message))

    clock.hooks.append(new_client_starts)
    with pytest.raises(GoneError):
        client(engine, records, clock, old_id).settle()
    assert confirmed == [True]
    assert slot_holder(engine).image == NEW_IMAGE


def test_crash_between_create_and_record_adopts_the_new_container(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old_id = engine.run(SLOT)
    old = client(engine, records, clock, old_id)
    record = requested(old)
    old.api.rename(old_id, ASIDE)
    labels = {UPDATE_LABEL: str(record.message)}
    created = old.api.clone(old_id, SLOT, TARGET, labels)
    clock.budget = 0
    with pytest.raises(StuckError):
        client(engine, records, clock, old_id).settle()
    saved = records.load()
    assert saved
    assert saved.new == created
    assert engine.containers[created].running
    assert len(engine.containers) == 2


def test_reboot_in_the_starting_state(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old_id = engine.run(SLOT)
    old = client(engine, records, clock, old_id)
    record = requested(old)
    clock.budget = 1
    with pytest.raises(StuckError):
        old.settle()
    new_id = slot_holder(engine).id
    clock.budget = 200
    new = client(engine, records, clock, new_id)
    new.settle()
    # After a reboot Docker starts both; the new one runs, the old one stands by.
    new.settle()
    saved = records.load()
    assert saved
    assert saved.starts == 2
    clock.hooks.append(lambda: new.redelivered(record.message))
    with pytest.raises(GoneError):
        client(engine, records, clock, old_id).settle()
    [current] = engine.containers.values()
    assert current.id == new_id


@pytest.mark.parametrize("old_first", [True, False])
def test_reboot_after_confirmation_removes_the_previous_container(
    engine: Engine, records: Records, clock: Clock, old_first: bool
) -> None:
    old_id = engine.run(SLOT)
    old = client(engine, records, clock, old_id)
    record = requested(old)
    clock.budget = 1
    with pytest.raises(StuckError):
        old.settle()
    clock.budget = 200
    new_id = slot_holder(engine).id
    saved = records.load()
    assert saved
    records.change(saved, state="confirmed")
    if old_first:
        with pytest.raises(GoneError):
            client(engine, records, clock, old_id).settle()
    client(engine, records, clock, new_id).settle()
    [current] = engine.containers.values()
    assert (current.id, current.name) == (new_id, SLOT)
    assert client(engine, records, clock, new_id).redelivered(record.message)


def test_reboot_after_failure_removes_the_new_container(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old_id = engine.run(SLOT)
    old = client(engine, records, clock, old_id)
    requested(old)
    clock.budget = 1
    with pytest.raises(StuckError):
        old.settle()
    clock.budget = 200
    new_id = slot_holder(engine).id
    saved = records.load()
    assert saved
    records.fail(saved, "The new client kept exiting.")
    # The failed client removes itself; the previous one takes its name back.
    with pytest.raises(GoneError):
        client(engine, records, clock, new_id).settle()
    client(engine, records, clock, old_id).settle()
    [current] = engine.containers.values()
    assert (current.id, current.name) == (old_id, SLOT)


def test_previous_client_removes_a_failed_new_one_that_still_runs(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old_id = engine.run(SLOT)
    old = client(engine, records, clock, old_id)
    requested(old)
    clock.budget = 1
    with pytest.raises(StuckError):
        old.settle()
    clock.budget = 200
    saved = records.load()
    assert saved
    records.fail(saved, "The new client kept exiting.")
    client(engine, records, clock, old_id).settle()
    [current] = engine.containers.values()
    assert (current.id, current.name) == (old_id, SLOT)


def test_operator_replacing_the_client_ends_the_update(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old_id = engine.run(SLOT)
    old = client(engine, records, clock, old_id)
    record = requested(old)
    clock.budget = 1
    with pytest.raises(StuckError):
        old.settle()
    clock.budget = 200
    # start-docker.sh removes both containers and starts a fresh one.
    engine.containers.clear()
    fresh = engine.run(SLOT)
    client(engine, records, clock, fresh).settle()
    saved = records.load()
    assert saved
    assert (saved.state, saved.reason) == ("failed", REPLACED)
    with pytest.raises(ValueError, match="replaced on its machine"):
        client(engine, records, clock, fresh).redelivered(record.message)


@pytest.mark.parametrize("content", [None, b"{not json", b'{"state": "starting"}', b""])
@pytest.mark.parametrize("new_first", [True, False])
def test_lost_record_fails_the_update_whichever_container_starts_first(
    engine: Engine,
    records: Records,
    clock: Clock,
    content: bytes | None,
    new_first: bool,
) -> None:
    old_id, new_id = handed_over(engine, records, clock)
    record = records.load()
    assert record
    # Both containers were killed, then the record was lost.
    for stopped in (old_id, new_id):
        engine.containers[stopped] = replace(engine.containers[stopped], running=False)
    if content is None:
        records.path.unlink()
    else:
        records.path.write_bytes(content)
    if new_first:
        new = client(engine, records, clock, new_id)
        # The new container knows from its label that it is this update's: it
        # never answers done for it without its record.
        with pytest.raises(ValueError, match="record was lost"):
            new.redelivered(record.message)
        # It starts the previous container and removes itself.
        with pytest.raises(GoneError):
            new.settle()
        assert engine.containers[old_id].running
        assert not new.watched
    client(engine, records, clock, old_id).settle()
    assert only_client(engine).id == old_id
    saved = records.load()
    assert saved
    assert (saved.message, saved.state, saved.reason) == (
        record.message,
        "failed",
        LOST,
    )
    with pytest.raises(ValueError, match="record was lost"):
        client(engine, records, clock, old_id).redelivered(record.message)


def test_new_container_without_a_record_or_a_previous_one_runs_but_never_confirms(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old_id, new_id = handed_over(engine, records, clock)
    record = records.load()
    assert record
    records.path.unlink()
    del engine.containers[old_id]
    new = client(engine, records, clock, new_id)
    # Nothing to go back to: it stays the client.
    new.settle()
    with pytest.raises(ValueError, match="record was lost"):
        new.redelivered(record.message)
    new.settle()
    assert only_client(engine).id == new_id
    with pytest.raises(ValueError, match="record was lost"):
        new.redelivered(record.message)


def test_container_set_aside_without_a_record_never_runs_beside_another_client(
    engine: Engine, records: Records, clock: Clock
) -> None:
    holder = engine.run(SLOT, NEW_IMAGE)
    aside = engine.run(ASIDE)
    clock.budget = 2
    with pytest.raises(StuckError):
        client(engine, records, clock, aside).settle()
    # Once the name is free, it takes the name back and runs.
    del engine.containers[holder]
    clock.budget = 200
    client(engine, records, clock, aside).settle()
    assert engine.containers[aside].name == SLOT


def test_record_is_written_atomically_and_survives_reload(records: Records) -> None:
    record = Record(message=uuid4(), target=TARGET, image=NEW_IMAGE, old="a" * 64)
    records.begin(record)
    assert json.loads(records.path.read_text())["state"] == "starting"
    assert records.load() == record
    assert records.change(record, state="confirmed")
    # A step against a record that moved on changes nothing.
    assert records.change(record, state="failed") is None
    assert records.load() == record.model_copy(update={"state": "confirmed"})
    assert sorted(p.name for p in records.path.parent.iterdir()) == [
        RECORD,
        "client-update.lock",
    ]


def test_container_started_under_another_name_takes_no_part(
    engine: Engine, records: Records, clock: Clock
) -> None:
    other = engine.run("my-client")
    handover = client(engine, records, clock, other)
    handover.settle()
    assert not handover.capable()
    assert engine.containers[other].name == "my-client"


@pytest.mark.parametrize("cause", ["removal in progress", "rename error"])
def test_previous_client_stays_until_it_holds_the_name_again(
    engine: Engine, records: Records, clock: Clock, cause: str
) -> None:
    old_id, new_id = handed_over(engine, records, clock)
    saved = records.load()
    assert saved
    records.fail(saved, "The new client kept exiting.")
    if cause == "removal in progress":
        # The failed client removes itself at the same time: Docker answers 409
        # to the second removal, and the name is still taken for a moment.
        engine.removing.add(new_id)
        clock.hooks.append(lambda: engine.containers.pop(new_id, None))
    else:
        del engine.containers[new_id]
        engine.failing_renames = 1
    client(engine, records, clock, old_id).settle()
    assert only_client(engine).id == old_id


def test_newer_clients_record_still_rolls_back(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old_id = engine.run(SLOT)
    requested(client(engine, records, clock, old_id))

    def newer_client_crash_loops() -> None:
        new = new_container(engine, old_id)
        data = json.loads(records.path.read_text())
        if new is None or data["state"] == "failed":
            return
        data |= {"state": "warming-up", "added_later": {"attempt": 1}}
        records.path.write_text(json.dumps(data))
        engine.containers[new.id] = replace(new, running=False, restarts=2)

    clock.hooks.append(newer_client_crash_loops)
    client(engine, records, clock, old_id).settle()
    assert only_client(engine).id == old_id
    saved = records.load()
    assert saved
    assert saved.state == "failed"
    assert saved.reason == "The new client kept exiting."


@pytest.mark.parametrize("content", [None, b'{"message": "torn'])
def test_record_lost_during_the_standby_rolls_back(
    engine: Engine, records: Records, clock: Clock, content: bytes | None
) -> None:
    old_id = engine.run(SLOT)
    requested(client(engine, records, clock, old_id))

    lost: list[bool] = []

    def lose_the_record() -> None:
        if new_container(engine, old_id) and not lost:
            lost.append(True)
            if content is None:
                records.path.unlink()
            else:
                records.path.write_bytes(content)

    clock.hooks.append(lose_the_record)
    client(engine, records, clock, old_id).settle()
    assert only_client(engine).id == old_id
    saved = records.load()
    assert saved
    assert (saved.state, saved.reason) == ("failed", LOST)


@pytest.mark.parametrize("confirm_first", [True, False])
def test_confirmation_and_time_limit_have_one_outcome(
    engine: Engine, records: Records, clock: Clock, confirm_first: bool
) -> None:
    old_id = engine.run(SLOT)
    record = requested(client(engine, records, clock, old_id))
    answers: list[bool] = []

    def confirm_just_in_time() -> None:
        new = new_container(engine, old_id)
        if new and not answers and clock.now >= LIMIT - POLL_SECONDS:
            answers.append(
                client(engine, records, clock, new.id).redelivered(record.message)
            )

    if confirm_first:
        clock.hooks.append(confirm_just_in_time)
        with pytest.raises(GoneError):
            client(engine, records, clock, old_id).settle()
        assert answers == [True]
        assert only_client(engine).image == NEW_IMAGE
        saved = records.load()
        assert saved
        assert saved.state == "confirmed"
        return
    client(engine, records, clock, old_id).settle()
    assert only_client(engine).id == old_id
    saved = records.load()
    assert saved
    assert saved.new
    # The new client's late confirmation finds the failure and answers with it.
    late = client(engine, records, clock, saved.new)
    with pytest.raises(ValueError, match="did not confirm the update within"):
        late.redelivered(record.message)
    saved = records.load()
    assert saved
    assert saved.state == "failed"


def test_confirmation_survives_errors_of_docker(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old_id, new_id = handed_over(engine, records, clock)
    record = records.load()
    assert record
    new = client(engine, records, clock, new_id)
    new.settle()
    engine.failing_finds = 2
    engine.failing_removals.add(old_id)
    assert new.redelivered(record.message)
    saved = records.load()
    assert saved
    assert saved.state == "confirmed"
    # The previous container removes itself once it sees the confirmation.
    engine.failing_removals.clear()
    with pytest.raises(GoneError):
        client(engine, records, clock, old_id).settle()
    assert only_client(engine).id == new_id
    # A confirmed update is never answered as failed, whatever Docker answers.
    engine.failing_finds = 100
    assert new.redelivered(record.message)


def test_standby_restarts_do_not_extend_the_time_limit(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old_id = engine.run(SLOT)
    requested(client(engine, records, clock, old_id))
    clock.budget = 20
    with pytest.raises(StuckError):
        client(engine, records, clock, old_id).settle()
    assert clock.now == 40
    clock.budget = 200
    client(engine, records, clock, old_id).settle()
    assert clock.now <= LIMIT + POLL_SECONDS
    saved = records.load()
    assert saved
    assert saved.reason
    assert saved.reason.startswith("The new client did not confirm the update")


def test_new_container_with_another_image_fails_the_update(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old_id = engine.run(SLOT)
    requested(client(engine, records, clock, old_id))

    def image_changes() -> None:
        new = new_container(engine, old_id)
        if new and new.image == NEW_IMAGE:
            engine.containers[new.id] = replace(new, image="sha256:" + "e" * 64)

    clock.hooks.append(image_changes)
    client(engine, records, clock, old_id).settle()
    assert only_client(engine).id == old_id
    saved = records.load()
    assert saved
    assert saved.reason == (
        "Could not start the new client: "
        "the image changed on the machine during the update"
    )


def test_other_container_under_the_name_ends_the_handover(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old_id = engine.run(SLOT)
    old = client(engine, records, clock, old_id)
    requested(old)
    old.api.rename(old_id, ASIDE)
    # The operator started a client under the name before the new one was created.
    other = engine.run(SLOT, NEW_IMAGE)
    with pytest.raises(GoneError):
        client(engine, records, clock, old_id).settle()
    assert only_client(engine).id == other
    saved = records.load()
    assert saved
    assert (saved.state, saved.reason, saved.new) == ("failed", REPLACED, None)
    assert not engine.clones


def test_container_under_another_name_runs_once_the_update_ended(
    engine: Engine, records: Records, clock: Clock
) -> None:
    other = engine.run("my-client")
    record = Record(message=uuid4(), target=TARGET, image=NEW_IMAGE, old="a" * 64)
    records.begin(record)
    clock.budget = 1
    with pytest.raises(StuckError):
        client(engine, records, clock, other).settle()
    records.fail(record, "The new client kept exiting.")
    client(engine, records, clock, other).settle()


def test_records_of_one_file_share_a_lock_between_threads(tmp_path: Path) -> None:
    assert Records(tmp_path).guard is Records(tmp_path).guard
    assert Records(tmp_path).guard is not Records(tmp_path / "other").guard


def test_reason_hides_a_secret_cut_at_the_edge_of_the_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secret = "sk-" + "q7" * 30
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret)
    reason = with_output("Failed.", secret + "x" * (REASON_LIMIT // 2 - 20))
    assert secret[-20:] not in reason
    assert reason.startswith("Failed. Last output:\n")


@dataclass
class Cluster:
    deployment: Deployment
    pods: dict[str, PodImage] = field(default_factory=dict)
    patches: list[tuple[str, str | None]] = field(default_factory=list)
    output: str = CHECKED
    available: bool = True
    guards: dict[str, tuple[GuardPlan, str, int]] = field(default_factory=dict)
    removed: list[str] = field(default_factory=list)
    failing_reads: int = 0
    # A pod of the Deployment runs, or ran, the new image.
    seen: bool = False
    not_client: bool = False
    # Run before a change of the Deployment is applied: another party acts first.
    before_change: list[Callable[[], object]] = field(default_factory=list)

    def change(self, version: str | None, **changes: object) -> None:
        for hook in list(self.before_change):
            self.before_change.remove(hook)
            hook()
        if version and version != self.deployment.version:
            raise ChangedError("Kubernetes PATCH of the Deployment failed (HTTP 409)")
        self.edit(**changes)

    def edit(self, **changes: object) -> None:
        """Any change of the Deployment gives it a new resourceVersion."""
        version = str(int(self.deployment.version or "0") + 1)
        self.deployment = replace(self.deployment, version=version, **changes)

    def marker(self) -> Marker:
        marker = marker_of(self.deployment)
        assert marker
        return marker


PINNED = f"registry.example.com/prisma/luml-client@{NEW_IMAGE}"
PREVIOUS = "registry.example.com/prisma/luml-client:0.1.0"
ROLLBACK = "registry.example.com/prisma/luml-client@sha256:" + "c" * 64
RESTORED = (ROLLBACK, annotation(PREVIOUS, ROLLBACK))


class ClusterView:
    def __init__(self, cluster: Cluster, pod: str) -> None:
        self.cluster = cluster
        self.pod = pod

    def own(self) -> PodImage:
        if self.pod not in self.cluster.pods:
            raise GoneError
        return self.cluster.pods[self.pod]

    def deployment(self) -> Deployment:
        self.own()
        if not self.cluster.available:
            raise ValueError("Kubernetes GET of the Deployment failed (HTTP 403)")
        if self.cluster.failing_reads:
            self.cluster.failing_reads -= 1
            raise OSError("Kubernetes API unavailable")
        return self.cluster.deployment

    def patch(
        self,
        container: str,
        image: str,
        annotation: str | None,
        *,
        outcome: str | None = None,
        version: str | None = None,
    ) -> None:
        self.own()
        assert container == "client"
        changes: dict[str, object] = {"image": image, "annotation": annotation}
        if outcome is not None:
            changes["outcome"] = outcome
        self.cluster.change(version, **changes)
        self.cluster.patches.append((image, annotation))

    def mark(self, outcome: str, version: str) -> None:
        self.own()
        self.cluster.change(version, outcome=outcome)

    def check(self, probe: Path, target: str) -> tuple[str, str]:
        assert target == TARGET
        if self.cluster.not_client:
            raise NotClientError
        return PINNED, self.cluster.output

    def start_guard(self, plan: GuardPlan, image: str, seconds: int) -> None:
        self.own()
        self.remove_guards()
        self.cluster.guards[plan.job] = (plan, image, seconds)
        self.cluster.pods[plan.job] = PodImage(image, None, None)

    def remove_guards(self) -> None:
        for name in list(self.cluster.guards):
            self.cluster.guards.pop(name, None)
            self.cluster.pods.pop(name, None)
            self.cluster.removed.append(name)

    def client_seen(self, image: str) -> bool:
        return self.cluster.seen and image == self.cluster.deployment.image


@pytest.fixture
def cluster() -> Cluster:
    return Cluster(
        Deployment(PREVIOUS, "client", recreate=True, annotation=None, version="1"),
        {"pod-1": PodImage(PREVIOUS, None, "sha256:" + "c" * 64)},
    )


class Pod(KubernetesHandover):
    """A pod's start wrapper; the watch for its time limit is only recorded."""

    def __init__(
        self, cluster: Cluster, records: Records, clock: Clock, name: str
    ) -> None:
        super().__init__(
            records,
            ClusterView(cluster, name),
            name,
            limit=LIMIT,
            clock=clock.time,
            sleep=clock.sleep,
        )
        self.watched: list[Record] = []

    def watch(self, record: Record) -> None:
        self.watched.append(record)


def pod(cluster: Cluster, records: Records, clock: Clock, name: str) -> Pod:
    return Pod(cluster, records, clock, name)


def rollout(cluster: Cluster, name: str) -> None:
    """The Deployment replaces its pod (Recreate: the old one ends first)."""
    reference = annotated_reference(
        cluster.deployment.annotation, cluster.deployment.image
    )
    guards = {pod: cluster.pods[pod] for pod in cluster.guards if pod in cluster.pods}
    cluster.pods = guards | {
        name: PodImage(cluster.deployment.image, reference, "sha256:" + "d" * 64)
    }


def kubernetes_request(cluster: Cluster, records: Records, clock: Clock) -> Record:
    old = pod(cluster, records, clock, "pod-1")
    assert old.capable()
    record = old.prepare(Path("probe"), uuid4(), TARGET)
    assert record is not None
    old.begin(record)
    return record


def new_pod_runs(cluster: Cluster, records: Records, clock: Clock) -> Pod:
    rollout(cluster, "pod-2")
    new = pod(cluster, records, clock, "pod-2")
    new.settle()
    return new


def test_kubernetes_switches_its_deployment_and_the_new_pod_confirms(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    record = kubernetes_request(cluster, records, clock)
    assert cluster.patches == [(PINNED, annotation(TARGET, PINNED))]
    # The marker came with the image, in the same change.
    marker = cluster.marker()
    assert (marker.message, marker.state, marker.image, marker.target) == (
        record.message,
        "starting",
        PINNED,
        TARGET,
    )
    assert (marker.previous, marker.deadline) == (ROLLBACK, clock.now + LIMIT)
    # The previous pod stands by until the Deployment replaces it.
    clock.hooks.append(lambda: rollout(cluster, "pod-2"))
    with pytest.raises(GoneError):
        pod(cluster, records, clock, "pod-1").settle()
    new = pod(cluster, records, clock, "pod-2")
    new.settle()
    assert [r.starts for r in new.watched] == [1]
    assert new.awaits_proof(record.message)
    assert cluster.guards
    assert new.redelivered(record.message)
    assert cluster.marker().state == "confirmed"
    assert not cluster.guards
    assert not new.awaits_proof(record.message)
    # The time limit of this start passes after the confirmation: nothing changes.
    new.expire(new.watched[0])
    saved = records.load()
    assert saved
    assert saved.state == "confirmed"
    assert cluster.deployment.image == PINNED
    assert new.own_image() == (TARGET, "sha256:" + "d" * 64)
    pod(cluster, records, clock, "pod-2").settle()
    assert new.redelivered(record.message)


def test_kubernetes_refuses_without_recreate_or_permission(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    cluster.deployment = replace(cluster.deployment, recreate=False)
    with pytest.raises(ValueError, match="Recreate strategy"):
        pod(cluster, records, clock, "pod-1").prepare(Path("probe"), uuid4(), TARGET)
    cluster.available = False
    old = pod(cluster, records, clock, "pod-1")
    assert not old.capable()
    assert old.problem() == (
        "This client cannot update itself: "
        "Kubernetes GET of the Deployment failed (HTTP 403)"
    )


def test_kubernetes_image_already_running_or_failing_its_check(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    cluster.pods["pod-1"] = PodImage(PINNED, TARGET, NEW_IMAGE)
    old = pod(cluster, records, clock, "pod-1")
    assert old.prepare(Path("probe"), uuid4(), TARGET) is None
    cluster.pods["pod-1"] = PodImage(PREVIOUS, None, None)
    cluster.output = "Traceback: no module named luml_session_runner"
    with pytest.raises(ValueError, match="cannot update this client"):
        old.prepare(Path("probe"), uuid4(), TARGET)
    cluster.not_client = True
    with pytest.raises(
        ValueError,
        match=f"^{re.escape(f'The image {TARGET} is not a Prisma client image.')}$",
    ):
        old.prepare(Path("probe"), uuid4(), TARGET)
    assert not cluster.patches


def test_kubernetes_switches_back_at_the_third_unconfirmed_start(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    record = kubernetes_request(cluster, records, clock)
    rollout(cluster, "pod-2")
    pod(cluster, records, clock, "pod-2").settle()
    pod(cluster, records, clock, "pod-2").settle()
    clock.hooks.append(lambda: rollout(cluster, "pod-3"))
    with pytest.raises(GoneError):
        pod(cluster, records, clock, "pod-2").settle()
    assert cluster.patches[-1] == RESTORED
    reason = "The new client did not confirm the update in 3 starts."
    assert (cluster.marker().state, cluster.marker().reason) == ("failed", reason)
    previous = pod(cluster, records, clock, "pod-3")
    previous.settle()
    saved = records.load()
    assert saved
    assert (saved.state, saved.reason, saved.settled) == ("failed", reason, True)
    with pytest.raises(ValueError, match="in 3 starts"):
        previous.redelivered(record.message)
    # A later deliberate switch to that image is the operator's and stays.
    cluster.edit(image=PINNED)
    rollout(cluster, "pod-4")
    pod(cluster, records, clock, "pod-4").settle()
    assert cluster.deployment.image == PINNED


def test_kubernetes_new_pod_that_never_confirms_switches_back(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    kubernetes_request(cluster, records, clock)
    new = new_pod_runs(cluster, records, clock)
    new.expire(new.watched[0])
    reason = "The new client did not confirm the update within 60 seconds."
    assert cluster.marker().reason == reason
    assert cluster.deployment.image == ROLLBACK
    saved = records.load()
    assert saved
    assert (saved.state, saved.reason) == ("failed", reason)


def test_kubernetes_crash_before_the_switch_fails_the_update(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    old = pod(cluster, records, clock, "pod-1")
    record = old.prepare(Path("probe"), uuid4(), TARGET)
    assert record
    records.begin(record)
    # The client restarts in the same pod before it patched the Deployment.
    old.settle()
    saved = records.load()
    assert saved
    assert (saved.state, saved.reason) == ("failed", NOT_SWITCHED)
    assert not cluster.patches
    with pytest.raises(ValueError, match="restarted before it switched"):
        old.redelivered(record.message)


def test_kubernetes_annotation_names_the_reference_only_for_its_image() -> None:
    value = annotation(TARGET, PINNED)
    assert annotated_reference(value, PINNED) == TARGET
    assert annotated_reference(value, PREVIOUS) is None
    assert annotated_reference("{broken", PINNED) is None
    assert annotated_reference(None, PINNED) is None
    assert ANNOTATION.startswith("ai.luml.prisma/")


def started_guard(cluster: Cluster) -> GuardPlan:
    [(plan, image, seconds)] = cluster.guards.values()
    assert image == f"registry.example.com/prisma/luml-client@sha256:{'c' * 64}"
    assert seconds == GUARD_JOB_SECONDS
    return plan


def run_guard(cluster: Cluster, plan: GuardPlan, clock: Clock) -> str:
    return guard(
        ClusterView(cluster, plan.job), plan, clock=clock.time, sleep=clock.sleep
    )


@pytest.mark.parametrize("seen", [False, True])
def test_guard_switches_back_a_new_client_that_never_confirms(
    cluster: Cluster, records: Records, clock: Clock, seen: bool
) -> None:
    record = kubernetes_request(cluster, records, clock)
    plan = started_guard(cluster)
    assert (plan.message, plan.image, plan.limit) == (record.message, PINNED, LIMIT)
    assert plan.deadline == clock.now + LIMIT
    # Recreate ended the previous pod; the new one never starts, or hangs.
    del cluster.pods["pod-1"]
    cluster.seen = seen
    result = run_guard(cluster, plan, clock)
    assert result == "Switched the Deployment back to the previous image."
    assert clock.now >= LIMIT
    assert cluster.deployment.image == ROLLBACK
    reason = (
        "The pod of the new client ran, but the client did not confirm the update "
        "within 60 seconds."
        if seen
        else "The new client did not start within 60 seconds."
    )
    assert cluster.marker().reason == reason
    rollout(cluster, "pod-3")
    previous = pod(cluster, records, clock, "pod-3")
    previous.settle()
    saved = records.load()
    assert saved
    assert (saved.state, saved.settled) == ("failed", True)
    with pytest.raises(ValueError, match=f"^{re.escape(reason)}$"):
        previous.redelivered(record.message)


def test_replaced_guard_pod_goes_on_to_the_same_deadline(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    record = kubernetes_request(cluster, records, clock)
    plan = started_guard(cluster)
    del cluster.pods["pod-1"]
    # The guard pod is lost halfway (eviction, drain): its Job starts another one.
    clock.budget = int(LIMIT / 2 / 5)
    with pytest.raises(StuckError):
        run_guard(cluster, plan, clock)
    assert cluster.marker().state == "starting"
    clock.budget = 200
    assert run_guard(cluster, plan, clock).startswith("Switched the Deployment back")
    assert LIMIT <= clock.now < LIMIT + 10
    assert cluster.marker().message == record.message
    assert cluster.deployment.image == ROLLBACK


def test_guard_leaves_a_confirmed_client(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    record = kubernetes_request(cluster, records, clock)
    plan = started_guard(cluster)
    new = new_pod_runs(cluster, records, clock)
    assert new.redelivered(record.message)
    assert cluster.marker().state == "confirmed"
    # The confirmed client removes the guard; one that still runs ends unchanged.
    assert not cluster.guards
    cluster.pods[plan.job] = PodImage(PREVIOUS, None, None)
    patches = list(cluster.patches)
    clock.now = plan.deadline
    assert run_guard(cluster, plan, clock) == "The client update has an outcome."
    assert cluster.patches == patches
    assert cluster.deployment.image == PINNED


def test_guard_and_new_pod_switching_back_together_give_one_result(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    record = kubernetes_request(cluster, records, clock)
    plan = started_guard(cluster)
    new = new_pod_runs(cluster, records, clock)
    clock.now = plan.deadline
    # The new pod's own time limit switches back just before the guard's switch.
    cluster.before_change.append(lambda: new.expire(new.watched[0]))
    run_guard(cluster, plan, clock)
    assert [p for p in cluster.patches if p[0] == ROLLBACK] == [RESTORED]
    assert cluster.deployment.image == ROLLBACK
    marker = cluster.marker()
    assert (marker.message, marker.state) == (record.message, "failed")
    assert (
        marker.reason == "The new client did not confirm the update within 60 seconds."
    )


def test_late_confirmation_after_the_guard_switched_back_fails(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    record = kubernetes_request(cluster, records, clock)
    plan = started_guard(cluster)
    new = new_pod_runs(cluster, records, clock)
    clock.now = plan.deadline
    run_guard(cluster, plan, clock)
    with pytest.raises(ValueError, match="did not start within"):
        new.redelivered(record.message)
    saved = records.load()
    assert saved
    assert saved.state == "failed"


@pytest.mark.parametrize("image", [PREVIOUS, "registry.example.com/other:3"])
def test_kubernetes_deployment_changed_on_the_cluster_ends_the_update(
    cluster: Cluster, records: Records, clock: Clock, image: str
) -> None:
    record = kubernetes_request(cluster, records, clock)
    plan = started_guard(cluster)
    # kubectl rollout undo, set image or a re-applied manifest, during the update.
    cluster.edit(image=image, annotation=None)
    rollout(cluster, "pod-3")
    current = pod(cluster, records, clock, "pod-3")
    current.settle()
    assert cluster.deployment.image == image
    assert (cluster.marker().state, cluster.marker().reason) == ("failed", CHANGED)
    saved = records.load()
    assert saved
    assert (saved.state, saved.reason) == ("failed", CHANGED)
    with pytest.raises(ValueError, match="changed on the cluster"):
        current.redelivered(record.message)
    # A guard still running finds the outcome and leaves the operator's image.
    cluster.pods[plan.job] = PodImage(PREVIOUS, None, None)
    clock.now = plan.deadline
    assert run_guard(cluster, plan, clock) == "The client update has an outcome."
    assert cluster.deployment.image == image


def test_guard_marks_a_change_on_the_cluster_and_keeps_it(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    kubernetes_request(cluster, records, clock)
    plan = started_guard(cluster)
    cluster.edit(image="registry.example.com/other:3")
    assert run_guard(cluster, plan, clock) == CHANGED
    assert cluster.deployment.image == "registry.example.com/other:3"
    assert cluster.marker().reason == CHANGED


@pytest.mark.parametrize("damage", ["unreadable", "garbage", "removed"])
def test_previous_client_after_a_switch_back_runs_from_the_marker(
    cluster: Cluster, records: Records, clock: Clock, damage: str
) -> None:
    record = kubernetes_request(cluster, records, clock)
    plan = started_guard(cluster)
    new_pod_runs(cluster, records, clock)
    if damage == "unreadable":
        records.path.unlink()
        records.path.mkdir()
    elif damage == "garbage":
        records.path.write_bytes(b"\x00garbage")
    else:
        records.path.unlink()
    clock.now = plan.deadline
    run_guard(cluster, plan, clock)
    rollout(cluster, "pod-3")
    previous = pod(cluster, records, clock, "pod-3")
    # It runs at once, though the record cannot tell it anything.
    clock.budget = 0
    previous.settle()
    assert not records.path.is_dir()
    # The outcome in the marker is final: the redelivery is never a new request.
    with pytest.raises(ValueError, match="did not start within"):
        previous.redelivered(record.message)
    assert not cluster.guards
    assert [p for p in cluster.patches if p[0] == PINNED] == [
        (PINNED, annotation(TARGET, PINNED))
    ]


@pytest.mark.parametrize("damage", ["removed", "garbage"])
def test_new_pod_without_its_record_confirms_from_the_marker(
    cluster: Cluster, records: Records, clock: Clock, damage: str
) -> None:
    record = kubernetes_request(cluster, records, clock)
    plan = started_guard(cluster)
    if damage == "removed":
        records.path.unlink()
    else:
        records.path.write_bytes(b"{garbage")
    new = new_pod_runs(cluster, records, clock)
    assert [r.starts for r in new.watched] == [1]
    assert new.awaits_proof(record.message)
    assert new.redelivered(record.message)
    assert cluster.marker().state == "confirmed"
    saved = records.load()
    assert saved
    assert saved.state == "confirmed"
    clock.now = plan.deadline
    cluster.pods[plan.job] = PodImage(PREVIOUS, None, None)
    assert run_guard(cluster, plan, clock) == "The client update has an outcome."
    assert cluster.deployment.image == PINNED


def test_new_client_that_crashes_while_proving_is_switched_back(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    record = kubernetes_request(cluster, records, clock)
    new = new_pod_runs(cluster, records, clock)
    # It polls and waits out its proving time; it crashes before it confirms.
    assert new.awaits_proof(record.message)
    pod(cluster, records, clock, "pod-2").settle()
    assert cluster.guards
    assert cluster.marker().state == "starting"
    clock.hooks.append(lambda: rollout(cluster, "pod-3"))
    with pytest.raises(GoneError):
        pod(cluster, records, clock, "pod-2").settle()
    assert cluster.deployment.image == ROLLBACK
    assert cluster.marker().state == "failed"


def test_kubernetes_patch_is_refused_when_the_deployment_changed_since_read(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    old = pod(cluster, records, clock, "pod-1")
    record = old.prepare(Path("probe"), uuid4(), TARGET)
    assert record
    # The strategy changed while the probe pod ran.
    cluster.edit(recreate=False)
    with pytest.raises(ValueError, match="Recreate strategy"):
        old.begin(record)
    cluster.edit(recreate=True)
    record = old.prepare(Path("probe"), uuid4(), TARGET)
    assert record
    # Another change lands between the read and the switch.
    cluster.before_change.append(lambda: cluster.edit(recreate=False))
    with pytest.raises(ValueError, match="changed on the cluster while the update"):
        old.begin(record)
    assert cluster.deployment.image == PREVIOUS
    assert not cluster.guards
    saved = records.load()
    assert saved
    assert saved.state == "failed"


def test_kubernetes_refuses_while_the_deployment_carries_another_update(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    other = Marker(
        message=uuid4(),
        state="starting",
        image=PINNED,
        previous=PREVIOUS,
        deadline=clock.now + LIMIT,
    )
    cluster.edit(outcome=other.model_dump_json())
    old = pod(cluster, records, clock, "pod-1")
    record = old.prepare(Path("probe"), uuid4(), TARGET)
    assert record
    with pytest.raises(ValueError, match="Another client update is in progress"):
        old.begin(record)
    # Long after its deadline, a marker left behind no longer blocks.
    clock.now += LIMIT + GUARD_MARGIN_SECONDS
    old.begin(record)
    assert cluster.marker().message == record.message


def test_kubernetes_time_limit_retries_the_switch_back(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    kubernetes_request(cluster, records, clock)
    new = new_pod_runs(cluster, records, clock)
    cluster.failing_reads = 3
    new.expire(new.watched[0])
    assert cluster.deployment.image == ROLLBACK


def test_previous_pod_switches_back_when_the_guard_is_gone(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    kubernetes_request(cluster, records, clock)
    cluster.guards.clear()
    # The previous pod is not replaced, and restarts while it waits.
    clock.budget = 20
    with pytest.raises(StuckError):
        pod(cluster, records, clock, "pod-1").settle()
    clock.budget = 200
    pod(cluster, records, clock, "pod-1").settle()
    assert cluster.deployment.image == ROLLBACK
    assert cluster.marker().reason == "The new client did not start within 60 seconds."
    assert clock.now <= LIMIT + GUARD_MARGIN_SECONDS + POLL_SECONDS


def test_new_client_fails_its_update_itself_when_nothing_stands_by(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old_id, new_id = handed_over(engine, records, clock)
    # docker kill <name>-previous: Docker does not restart it.
    engine.containers[old_id] = replace(engine.containers[old_id], running=False)
    new = client(engine, records, clock, new_id)
    new.settle()
    [watched] = new.watched
    assert watched.standby_since is not None
    # At its own time limit it starts the previous container and steps back.
    with pytest.raises(GoneError):
        new.expire(watched)
    assert clock.now == watched.standby_since + LIMIT + WATCHDOG_MARGIN_SECONDS
    assert engine.containers[old_id].running
    saved = records.load()
    assert saved
    assert (saved.state, saved.reason) == (
        "failed",
        "The new client did not confirm the update within 60 seconds.",
    )
    client(engine, records, clock, old_id).settle()
    assert only_client(engine).id == old_id


def test_new_clients_own_time_limit_leaves_a_confirmed_update(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old_id, new_id = handed_over(engine, records, clock)
    new = client(engine, records, clock, new_id)
    new.settle()
    record = records.load()
    assert record
    assert new.awaits_proof(record.message)
    assert not client(engine, records, clock, old_id).awaits_proof(record.message)
    assert new.redelivered(record.message)
    assert not new.awaits_proof(record.message)
    new.expire(new.watched[0])
    assert only_client(engine).id == new_id
    saved = records.load()
    assert saved
    assert saved.state == "confirmed"


def test_new_client_that_crashes_while_proving_rolls_back(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old_id = engine.run(SLOT)
    record = requested(client(engine, records, clock, old_id))

    def new_client_pairs_then_crashes() -> None:
        new = new_container(engine, old_id)
        if new is None or new.restarts:
            return
        # Paired and polling, it waits out its proving time; then it crashes,
        # and Docker restarts it, twice.
        assert client(engine, records, clock, new.id).awaits_proof(record.message)
        engine.containers[new.id] = replace(new, running=False, restarts=2)

    clock.hooks.append(new_client_pairs_then_crashes)
    client(engine, records, clock, old_id).settle()
    assert only_client(engine).id == old_id
    saved = records.load()
    assert saved
    assert (saved.state, saved.reason) == ("failed", "The new client kept exiting.")


def test_new_client_never_started_says_so(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old_id = engine.run(SLOT)
    old = client(engine, records, clock, old_id)
    record = requested(old)
    # The previous client stood aside and created the new container, then was
    # down until after the time limit.
    records.change(record, standby_since=clock.now)
    old.api.rename(old_id, ASIDE)
    created = old.api.clone(old_id, SLOT, TARGET, {})
    records.change(record, new=created, standby_since=clock.now)
    clock.now += LIMIT + 1
    client(engine, records, clock, old_id).settle()
    assert only_client(engine).id == old_id
    saved = records.load()
    assert saved
    assert saved.reason == (
        "The new client never started: the previous client, which starts it, was "
        "not running until the time limit of 60 seconds passed."
    )


def test_an_image_that_is_not_a_client_is_named(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old = client(engine, records, clock, engine.run(SLOT))
    engine.not_clients.add(NEW_IMAGE)
    with pytest.raises(
        ValueError,
        match=f"^{re.escape(f'The image {TARGET} is not a Prisma client image.')}$",
    ):
        old.prepare(Path("probe"), uuid4(), TARGET)


def test_reason_shows_repeated_output_lines_once() -> None:
    output = "Starting\n" + "Platform unavailable. Retrying.\n" * 16 + "Stopped\n"
    assert with_output("Failed.", output) == (
        "Failed. Last output:\nStarting\n"
        "Platform unavailable. Retrying. (repeated 16 times)\nStopped"
    )
    long = "".join(f"line {n}\n" for n in range(400))
    shown = with_output("Failed.", long).split("\n")
    # Whole lines only, the last ones.
    assert shown[1].startswith("line ")
    assert shown[-1] == "line 399"


def test_standby_of_a_failed_update_takes_the_name_back_soon(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old_id, new_id = handed_over(engine, records, clock)
    saved = records.load()
    assert saved
    # The new client's own time limit failed the update; it is removing itself.
    records.fail(saved, "The new client did not confirm the update within 60 seconds.")
    engine.removing.add(new_id)
    clock.hooks.append(lambda: engine.containers.pop(new_id, None))
    start = clock.now
    client(engine, records, clock, old_id).settle()
    assert only_client(engine).id == old_id
    assert clock.now - start == POLL_SECONDS


def test_reason_leaves_out_the_logged_docker_api_calls() -> None:
    calls = "".join(
        f"HTTP Request: GET http://localhost/v1.45/containers/{n}/json "
        '"HTTP/1.1 200 OK"\n'
        for n in range(30)
    )
    output = "Paired with the platform\n" + calls + "Traceback: boom\n" + calls
    assert with_output("Failed.", output) == (
        "Failed. Last output:\nPaired with the platform\nTraceback: boom"
    )


def test_reason_leaves_out_terminal_colour_codes() -> None:
    output = "\x1b[1;34musage: \x1b[0m\x1b[1;35mclient\x1b[0m [\x1b[32m-h\x1b[0m]\n"
    assert with_output("Failed.", output) == "Failed. Last output:\nusage: client [-h]"


@pytest.mark.parametrize("damage", ["removed", "garbage"])
def test_new_pod_confirms_from_its_record_when_the_marker_is_gone(
    cluster: Cluster, records: Records, clock: Clock, damage: str
) -> None:
    record = kubernetes_request(cluster, records, clock)
    plan = started_guard(cluster)
    new = new_pod_runs(cluster, records, clock)
    cluster.edit(outcome=None if damage == "removed" else "{garbage")
    assert new.awaits_proof(record.message)
    assert new.redelivered(record.message)
    marker = cluster.marker()
    assert (marker.message, marker.state, marker.image) == (
        record.message,
        "confirmed",
        PINNED,
    )
    saved = records.load()
    assert saved
    assert (saved.state, saved.settled) == ("confirmed", True)
    assert not cluster.guards
    assert cluster.deployment.image == PINNED
    # The next request is not blocked.
    assert not new.redelivered(uuid4())
    cluster.pods[plan.job] = PodImage(PREVIOUS, None, None)
    clock.now = plan.deadline
    assert run_guard(cluster, plan, clock) == "The client update has an outcome."


def test_new_pod_fails_its_update_when_another_marker_replaced_its_own(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    record = kubernetes_request(cluster, records, clock)
    new = new_pod_runs(cluster, records, clock)
    foreign = cluster.marker().model_copy(update={"message": uuid4()})
    cluster.edit(outcome=foreign.model_dump_json())
    with pytest.raises(ValueError, match=f"^{re.escape(CHANGED)}$"):
        new.redelivered(record.message)
    saved = records.load()
    assert saved
    assert (saved.state, saved.reason) == ("failed", CHANGED)
    assert cluster.marker() == foreign
    with pytest.raises(ValueError, match=f"^{re.escape(CHANGED)}$"):
        new.redelivered(record.message)


def test_new_pod_fails_its_update_when_its_image_changed_while_proving(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    record = kubernetes_request(cluster, records, clock)
    new = new_pod_runs(cluster, records, clock)
    cluster.edit(image="registry.example.com/other:3")
    with pytest.raises(ValueError, match="changed on the cluster"):
        new.redelivered(record.message)
    saved = records.load()
    assert saved
    assert (saved.state, saved.reason) == ("failed", CHANGED)
    assert cluster.deployment.image == "registry.example.com/other:3"


def test_rollout_undo_during_the_update_says_the_deployment_changed(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    record = kubernetes_request(cluster, records, clock)
    # kubectl rollout undo: the previous ReplicaSet's annotations, without a marker.
    cluster.edit(image=PREVIOUS, annotation=None, outcome=None)
    rollout(cluster, "pod-3")
    previous = pod(cluster, records, clock, "pod-3")
    previous.settle()
    saved = records.load()
    assert saved
    assert (saved.state, saved.reason) == ("failed", CHANGED)
    with pytest.raises(ValueError, match="changed on the cluster"):
        previous.redelivered(record.message)


def test_rollout_undo_after_a_failed_update_leaves_the_operators_image(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    record = kubernetes_request(cluster, records, clock)
    starting = cluster.deployment
    new = new_pod_runs(cluster, records, clock)
    new.expire(new.watched[0])
    rollout(cluster, "pod-3")
    pod(cluster, records, clock, "pod-3").settle()
    failed = cluster.marker()
    saved = records.load()
    assert saved
    assert (saved.state, saved.settled) == ("failed", True)
    # kubectl rollout undo: back to the new image, with its starting marker.
    cluster.edit(
        image=starting.image, annotation=starting.annotation, outcome=starting.outcome
    )
    patches = list(cluster.patches)
    rollout(cluster, "pod-4")
    undone = pod(cluster, records, clock, "pod-4")
    clock.budget = 5
    undone.settle()
    assert cluster.patches == patches
    assert cluster.deployment.image == PINNED
    assert cluster.marker() == failed
    assert not undone.watched
    again = records.load()
    assert again
    assert (again.state, again.starts) == ("failed", saved.starts)
    with pytest.raises(ValueError, match="did not confirm"):
        undone.redelivered(record.message)


@pytest.mark.parametrize("watchdog", [False, True])
def test_rollback_keeps_the_client_until_previous_container_starts(
    engine: Engine,
    records: Records,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
    watchdog: bool,
) -> None:
    old_id, new_id = handed_over(engine, records, clock)
    engine.containers[old_id] = replace(engine.containers[old_id], running=False)
    new = client(engine, records, clock, new_id)
    new.settle()
    start = new.api.start
    attempts = 0

    def flaky_start(container: str) -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OSError("Temporary engine outage")
        if attempts == 2:
            return
        start(container)

    monkeypatch.setattr(new.api, "start", flaky_start)
    if watchdog:
        with pytest.raises(GoneError):
            new.expire(new.watched[0])
    else:
        records.fail(new.watched[0], "Failed check")
        with pytest.raises(GoneError):
            new.settle()
    assert engine.containers[old_id].running
    client(engine, records, clock, old_id).settle()
    assert only_client(engine).id == old_id


def test_lost_patch_response_and_read_outage_keep_the_guard(
    cluster: Cluster,
    records: Records,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old = pod(cluster, records, clock, "pod-1")
    record = old.prepare(Path("probe"), uuid4(), TARGET)
    assert record
    patch = old.api.patch

    def disconnect(
        container: str,
        image: str,
        annotation: str | None,
        *,
        outcome: str | None = None,
        version: str | None = None,
    ) -> None:
        patch(container, image, annotation, outcome=outcome, version=version)
        cluster.failing_reads = 6
        raise OSError("Lost PATCH response")

    monkeypatch.setattr(old.api, "patch", disconnect)
    old.begin(record)
    assert cluster.deployment.image == PINNED
    plan = started_guard(cluster)
    clock.now = plan.deadline
    run_guard(cluster, plan, clock)
    assert cluster.deployment.image == ROLLBACK
    assert cluster.marker().state == "failed"


def test_guard_deadline_during_creation_prevents_deployment_switch(
    cluster: Cluster,
    records: Records,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    old = pod(cluster, records, clock, "pod-1")
    record = old.prepare(Path("probe"), uuid4(), TARGET)
    assert record

    def slow_guard(plan: GuardPlan, image: str, seconds: int) -> None:
        clock.now = plan.deadline

    monkeypatch.setattr(old.api, "start_guard", slow_guard)
    with pytest.raises(ValueError, match="guard"):
        old.begin(record)
    assert not cluster.patches
    saved = records.load()
    assert saved
    assert saved.state == "failed"


@pytest.mark.parametrize("with_marker", [False, True])
@pytest.mark.parametrize("error", [OSError, ValueError])
def test_confirmation_survives_lost_kubernetes_response(
    with_marker: bool,
    error: type[OSError | ValueError],
    cluster: Cluster,
    records: Records,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = kubernetes_request(cluster, records, clock)
    new = new_pod_runs(cluster, records, clock)
    if not with_marker:
        cluster.edit(outcome=None)
    mark = new.api.mark

    def disconnect(outcome: str, version: str) -> None:
        mark(outcome, version)
        raise error("Lost confirmation response")

    monkeypatch.setattr(new.api, "mark", disconnect)
    assert new.redelivered(record.message)
    assert cluster.marker().state == "confirmed"
    assert not cluster.guards


@pytest.mark.parametrize("old_tag", [PREVIOUS, TARGET])
def test_rollback_restores_the_running_digest(
    cluster: Cluster, records: Records, clock: Clock, old_tag: str
) -> None:
    cluster.edit(image=old_tag)
    original = replace(cluster.pods["pod-1"], image=old_tag)
    cluster.pods["pod-1"] = original
    kubernetes_request(cluster, records, clock)
    plan = started_guard(cluster)
    clock.now = plan.deadline
    run_guard(cluster, plan, clock)
    previous = f"registry.example.com/prisma/luml-client@{original.digest}"
    assert cluster.deployment.image == previous
    assert cluster.deployment.annotation == annotation(old_tag, previous)


def test_repeated_docker_crashes_without_standby_restart_the_previous_client(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old_id, new_id = handed_over(engine, records, clock)
    engine.containers[old_id] = replace(engine.containers[old_id], running=False)
    for _ in range(2):
        client(engine, records, clock, new_id).settle()
    with pytest.raises(GoneError):
        client(engine, records, clock, new_id).settle()
    assert engine.containers[old_id].running
    client(engine, records, clock, old_id).settle()
    assert only_client(engine).id == old_id
    saved = records.load()
    assert saved
    assert saved.state == "failed"


def test_guard_waits_past_a_stale_marker_for_its_switch(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    stale = Marker(
        message=uuid4(), state="starting", image=PINNED, previous=PREVIOUS, deadline=1
    )
    clock.now = 1 + GUARD_MARGIN_SECONDS
    cluster.edit(outcome=stale.model_dump_json())
    kubernetes_request(cluster, records, clock)
    plan = started_guard(cluster)
    switched = cluster.deployment
    cluster.deployment = replace(
        switched, image=PREVIOUS, outcome=stale.model_dump_json()
    )

    def switch() -> None:
        clock.hooks.remove(switch)
        cluster.deployment = switched

    clock.hooks.append(switch)
    run_guard(cluster, plan, clock)
    assert cluster.marker().message == plan.message
    assert cluster.marker().state == "failed"
    assert cluster.deployment.image == ROLLBACK


def test_guard_job_outlives_the_longest_allowed_update(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    old = pod(cluster, records, clock, "pod-1")
    old.limit = 86400
    record = old.prepare(Path("probe"), uuid4(), TARGET)
    assert record
    old.begin(record)
    [(plan, _, lifetime)] = cluster.guards.values()
    assert lifetime >= plan.limit + GUARD_MARGIN_SECONDS


def test_refresh_without_a_rollback_digest_keeps_the_current_client(
    cluster: Cluster, records: Records, clock: Clock
) -> None:
    cluster.edit(image=TARGET)
    cluster.pods["pod-1"] = replace(cluster.pods["pod-1"], image=TARGET)
    old = pod(cluster, records, clock, "pod-1")
    record = old.prepare(Path("probe"), uuid4(), TARGET)
    assert record
    cluster.pods["pod-1"] = PodImage(TARGET, None, None)
    with pytest.raises(ValueError, match="digest"):
        old.begin(record)
    assert not cluster.patches
    assert not cluster.guards


def test_stored_marker_survives_a_failed_local_switch_write(
    cluster: Cluster, records: Records, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = pod(cluster, records, clock, "pod-1")
    record = old.prepare(Path("probe"), uuid4(), TARGET)
    assert record
    save = records.save

    def fail_after_switch(value: Record) -> None:
        if value.switched:
            raise OSError("Temporary storage outage")
        save(value)

    with monkeypatch.context() as patch:
        patch.setattr(records, "save", fail_after_switch)
        old.begin(record)
    assert cluster.guards
    new = new_pod_runs(cluster, records, clock)
    assert new.redelivered(record.message)
    assert cluster.marker().state == "confirmed"
    assert not cluster.guards


def test_replacement_retains_crash_output_when_it_detects_repeated_exits_first(
    engine: Engine, records: Records, clock: Clock
) -> None:
    old = client(engine, records, clock, engine.run(SLOT))
    requested(old)
    clock.budget = 1
    with pytest.raises(StuckError):
        old.settle()
    new_id = slot_holder(engine).id
    engine.logs[new_id] = "crashed while proving"
    new = client(engine, records, clock, new_id)
    assert new.step()
    assert new.step()
    assert not new.step()
    saved = records.load()
    assert saved
    assert saved.state == "failed"
    assert saved.reason
    assert "crashed while proving" in saved.reason
