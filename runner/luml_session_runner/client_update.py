"""Replace this client with another client image, from the agent's profile.

Each start of a client decides from the state of the update before it does anything
else, so a crash or reboot at any step is finished, resumed or rolled back:

    starting --(the new client confirms the message)--> confirmed
    starting --(time limit, exits, start count, replaced)--> failed

Only the confirm transition of the client that the update created answers "done";
a client that cannot tell whether it is that client answers "failed".

Docker: only the container named like the client (the slot) runs the client. The
previous container steps aside under another name and stands by until the new one
confirms (it is then removed) or fails (it removes the new one and runs again). The
new container's label names the update and the previous container, so that it knows
what it is also without the update record.
Kubernetes: the Deployment carries the update in an annotation (the marker), written
in the same change as the new image; every client and the guard read it first, and
the record on the data volume only counts starts. The client starts a guard Job, then
switches its own Deployment; the new pod switches back at its third unconfirmed start
or after the time limit, and the guard switches back a new client that never
confirms, also one that never starts.
"""

import fcntl
import hashlib
import json
import logging
import os
import re
import threading
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Never, Protocol
from uuid import UUID

from pydantic import ConfigDict, ValidationError

from luml_runner_protocol import ImageReference, Payload
from luml_session_runner import claude, codex, opencode
from luml_session_runner.files import publish
from luml_session_runner.redaction import Redactor

RECORD = "client-update.json"
CAPABILITY = "client_image"
UPDATE_LABEL = "ai.luml.prisma.client-update"
UNCONFIRMED_STARTS = 3
POLL_SECONDS = 2.0
IDLE_SECONDS = 30.0
STOPPED_POLLS = 3
REASON_LIMIT = 1000
# httpx logs each Docker API call of the client; such lines hide the ones that matter.
REQUEST_LOG = re.compile(r"(INFO:httpx:)?HTTP Request: [A-Z]+ ")
# The check runs with a terminal, so its output can carry colour codes.
COLOUR_CODE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
PROVING_SECONDS = 30.0
# Calls that can fail for a moment (the Docker or Kubernetes API) are tried this often.
CALL_TRIES = 5
RESTORE_TRIES = 30
# The guard's time limit, when the guard or the previous pod switches back.
GUARD_MARGIN_SECONDS = 120
# The guard Job itself: a guard pod that cannot run yet (cordoned or full nodes)
# must still switch back once it can. The guard ends once the update has an outcome.
GUARD_JOB_SECONDS = 24 * 3600 + GUARD_MARGIN_SECONDS
GUARD_POLL_SECONDS = 5.0
# The new Docker client fails the update itself this long after the standby would.
WATCHDOG_MARGIN_SECONDS = 10.0
SECRET_NAMES = (
    *claude.LOGINS,
    *codex.LOGINS,
    *opencode.LOGINS,
    "LUML_PRISMA_PAIRING_KEY",
)
REPLACED = "The client was replaced on its machine during the update."
NOT_SWITCHED = "The client restarted before it switched to the new image."
LOST = "The client update record was lost during the update."
CHANGED = "The Deployment was changed on the cluster during the update."
FAILED = "The client update failed."
FINISHED = ("confirmed", "failed")
logger = logging.getLogger(__name__)
record_locks: dict[Path, threading.Lock] = {}
record_locks_guard = threading.Lock()


class NotClientError(ValueError):
    """The image cannot start as a client at all."""


class ChangedError(ValueError):
    """The Deployment changed since it was read: the change was not made."""


class Record(Payload):
    # A newer client may add fields and states; the older one must still read it.
    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)

    message: UUID
    target: ImageReference
    # Docker: the image ID; Kubernetes: the target pinned to the checked digest.
    image: str
    # starting, confirmed or failed; a state of a newer client counts as starting.
    state: str = "starting"
    reason: str | None = None
    starts: int = 0
    # Docker: the containers of the previous and of the new client.
    old: str | None = None
    new: str | None = None
    # Kubernetes: the pod that switched the Deployment, and the values it replaced.
    pod: str | None = None
    previous: str | None = None
    previous_reference: str | None = None
    # Kubernetes: the record took the outcome of the Deployment's marker.
    settled: bool = False
    # Kubernetes: the Deployment was switched to the new image.
    switched: bool = False
    # When the previous client began to stand by (wall clock), across its restarts.
    standby_since: float | None = None

    @property
    def finished(self) -> bool:
        return self.state in FINISHED


def hide_secrets(text: str) -> str:
    secrets = {name: os.environ[name] for name in SECRET_NAMES if os.getenv(name)}
    text = Redactor(secrets).text(text)
    return re.sub(r"pair_[A-Za-z0-9_-]+", "[REDACTED]", text)


def collapsed(lines: list[str]) -> list[str]:
    """Repeated lines once, with their count."""
    counted: list[tuple[str, int]] = []
    for line in lines:
        if counted and counted[-1][0] == line:
            counted[-1] = (line, counted[-1][1] + 1)
        else:
            counted.append((line, 1))
    return [line if n == 1 else f"{line} (repeated {n} times)" for line, n in counted]


def with_output(reason: str, output: str) -> str:
    """Add the last lines of a client's output to a reason for people."""
    # Hidden before the cut, so that no part of a secret is left at the edge.
    lines = [
        line.strip()
        for line in COLOUR_CODE.sub("", hide_secrets(output))
        .replace("\r", "\n")
        .split("\n")
    ]
    shown: list[str] = []
    room = REASON_LIMIT // 2
    kept = [line for line in lines if line and not REQUEST_LOG.match(line)]
    for line in reversed(collapsed(kept)):
        if len(line) >= room:
            if not shown:
                shown.append(line[-room:])
            break
        shown.insert(0, line)
        room -= len(line) + 1
    if not shown:
        return reason
    return (f"{reason} Last output:\n" + "\n".join(shown))[:REASON_LIMIT]


def check_output(output: str) -> None:
    lines = [line for line in output.replace("\r", "\n").split("\n") if line.strip()]
    try:
        report = json.loads(lines[-1])
        if report[CAPABILITY] == 1 and report["client"] and report["runner"]:
            return
    except IndexError, ValueError, KeyError, TypeError:
        pass
    raise ValueError(
        with_output("The image cannot update this client: its check failed.", output)
    )


def not_client(target: str) -> str:
    return f"The image {target} is not a Prisma client image."


def record_lock(path: Path) -> threading.Lock:
    # flock on NFS is per process: threads of one process need their own lock.
    with record_locks_guard:
        return record_locks.setdefault(path.absolute(), threading.Lock())


class Records:
    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / RECORD
        self.guard = record_lock(self.path)

    @contextmanager
    def locked(self) -> Generator[None]:
        # Both clients of a Docker handover change the record on one volume.
        with self.guard, open(self.path.with_suffix(".lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def load(self) -> Record | None:
        """The record; None without one. Other read errors are raised: retry."""
        try:
            content = self.path.read_bytes()
        except FileNotFoundError:
            return None
        try:
            return Record.model_validate_json(content)
        except ValidationError:
            # Kept for a person; the start rules then decide without it.
            logger.warning("Ignoring an unreadable client update record")
            self.set_aside()
            return None

    def set_aside(self) -> None:
        with suppress(OSError):
            self.path.replace(self.path.with_suffix(".corrupt"))

    def save(self, record: Record) -> None:
        publish(self.path, record.model_dump_json(), durable=True)

    def begin(self, record: Record) -> None:
        with self.locked():
            current = self.load()
            if current and not current.finished:
                raise ValueError("Another client update is in progress")
            self.save(record)

    def recover(self, record: Record, reason: str) -> None:
        """Write a lost record back as failed, so that the update rolls back."""
        with self.locked():
            if self.load() is None:
                logger.warning("Client update to %s failed: %s", record.target, reason)
                self.save(
                    record.model_copy(update={"state": "failed", "reason": reason})
                )

    def restore(self, record: Record) -> Record:
        """Write the record of an update unless one for it exists; return that one."""
        with self.locked():
            current = self.load()
            if current is not None and current.message == record.message:
                return current
            self.save(record)
            return record

    def change(self, record: Record, **changes: object) -> Record | None:
        """Apply the changes unless the record moved on; then return None."""
        with self.locked():
            current = self.load()
            if (
                current is None
                or current.message != record.message
                or current.state != record.state
            ):
                return None
            changed = current.model_copy(update=changes)
            self.save(changed)
            return changed

    def standing_by(self, record: Record, now: float) -> Record | None:
        """The record while its update goes on, with when the standby began.

        A lost record fails the update, so that the previous client runs again.
        """
        current = self.load()
        if current is None:
            self.recover(record, LOST)
            return None
        if current.message != record.message or current.finished:
            return None
        if current.standby_since is not None:
            return current
        # Kept in the record, so that a restart does not extend the time limit.
        return self.change(current, standby_since=now) or self.standing_by(record, now)

    def fail(self, record: Record, reason: str) -> Record | None:
        logger.warning("Client update to %s failed: %s", record.target, reason)
        return self.change(record, state="failed", reason=reason)


def retried[T](
    call: Callable[[], T],
    sleep: Callable[[float], None],
    tries: int = CALL_TRIES,
) -> T:
    attempt = 1
    while True:
        try:
            return call()
        except ChangedError:
            # Trying the same change again cannot succeed: the caller reads again.
            raise
        except (OSError, ValueError) as error:
            if attempt >= tries:
                raise
            logger.warning("Retrying after an error: %s", error)
            attempt += 1
            sleep(POLL_SECONDS)


def update_limit() -> float:
    value = os.getenv("LUML_RUNNER_CLIENT_UPDATE_SECONDS", "300")
    try:
        limit = float(value)
    except ValueError:
        limit = 0
    if not 10 <= limit <= 86400:
        logger.warning("LUML_RUNNER_CLIENT_UPDATE_SECONDS must be 10 to 86400")
        return 300
    return limit


def proving_time(limit: float) -> float:
    """How long a new client runs and polls before it confirms its update."""
    value = os.getenv("LUML_RUNNER_CLIENT_PROVING_SECONDS", str(PROVING_SECONDS))
    try:
        seconds = float(value)
    except ValueError:
        seconds = -1
    if 0 <= seconds < limit:
        return seconds
    fallback = min(PROVING_SECONDS, limit / 2)
    logger.warning(
        "LUML_RUNNER_CLIENT_PROVING_SECONDS must be 0 or more and less than "
        "LUML_RUNNER_CLIENT_UPDATE_SECONDS (%s); using %s",
        round(limit),
        fallback,
    )
    return fallback


@dataclass(frozen=True)
class ClientContainer:
    id: str
    name: str
    image: str
    reference: str
    running: bool
    created: bool
    restarts: int
    labels: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class UpdateLabel:
    message: UUID
    # The container of the previous client.
    previous: str | None


def update_label(message: UUID, previous: str) -> str:
    return json.dumps({"message": str(message), "previous": previous})


def label_of(container: ClientContainer | None) -> UpdateLabel | None:
    value = container.labels.get(UPDATE_LABEL) if container else None
    if value is None:
        return None
    try:
        data = json.loads(value)
        if isinstance(data, dict):
            previous = data.get("previous")
            return UpdateLabel(
                UUID(str(data["message"])),
                previous if isinstance(previous, str) else None,
            )
    except ValueError, KeyError, TypeError:
        pass
    # An earlier release labelled the message alone.
    try:
        return UpdateLabel(UUID(value), None)
    except ValueError:
        return None


class DockerApi(Protocol):
    def find(self, name: str) -> ClientContainer | None: ...
    def rename(self, container: str, name: str) -> None: ...
    def clone(
        self, source: str, name: str, reference: str, labels: dict[str, str]
    ) -> str: ...
    def start(self, container: str) -> None: ...
    def remove(self, container: str) -> None: ...
    def output(self, container: str) -> str: ...
    def resolve(self, reference: str) -> str: ...
    def check(self, probe: Path, image: str) -> str: ...


class ReplacedError(Exception):
    pass


type Role = Literal["old", "new", "other"]


class DockerHandover:
    def __init__(
        self,
        records: Records,
        api: DockerApi,
        me: str,
        slot: str,
        *,
        limit: float,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.records = records
        self.api = api
        self.me = me
        self.slot = slot
        self.limit = limit
        self.clock = clock
        self.sleep = sleep

    @property
    def aside(self) -> str:
        return f"{self.slot}-previous"

    def problem(self) -> str | None:
        """Why this client cannot update itself; None when it can."""
        try:
            mine = self.api.find(self.me)
        except (OSError, ValueError, KeyError, TypeError) as error:
            return f"This client cannot update itself: {error}"
        if mine is None:
            return "This client cannot update itself: it cannot find its container."
        if mine.name != self.slot:
            return (
                f"This client cannot update itself: its container is named "
                f"{mine.name}, not {self.slot} as LUML_RUNNER_CONTAINER says."
            )
        return None

    def capable(self) -> bool:
        return self.problem() is None

    def own_image(self) -> tuple[str, str]:
        mine = self.api.find(self.me)
        if mine is None:
            raise ValueError("Could not find the client container")
        return mine.reference, mine.image

    @staticmethod
    def is_new(container: ClientContainer | None, record: Record) -> bool:
        # The label also finds a container created just before a crash.
        if container is None:
            return False
        label = label_of(container)
        return container.id == record.new or (
            label is not None and label.message == record.message
        )

    def role(self, record: Record) -> Role:
        if self.me == record.old:
            return "old"
        return "new" if self.is_new(self.api.find(self.me), record) else "other"

    def settle(self) -> None:
        """Return once this container may run the client; until then, wait."""
        while not self.step():
            pass

    def step(self) -> bool:
        """Take one start decision; True when this container runs the client."""
        record = self.records.load()
        mine = self.api.find(self.me)
        if mine is None or mine.name not in (self.slot, self.aside):
            return self.outsider(record)
        holder = self.api.find(self.slot)
        if record is None:
            return self.unrecorded(mine, holder)
        role = self.role(record)
        if record.finished:
            if (record.state, role) == ("confirmed", "old"):
                self.leave()
                return False
            if (record.state, role) == ("failed", "new"):
                return self.step_back(record, holder)
            return self.clean_up(record, role, holder)
        if role == "old":
            self.standby(record)
        elif role == "new":
            return self.start_new(record, mine)
        elif holder is not None and holder.id == self.me:
            self.records.fail(record, REPLACED)
        else:
            self.wait("A client update is in progress")
        return False

    def start_new(self, record: Record, mine: ClientContainer) -> bool:
        changed = self.records.change(record, starts=record.starts + 1)
        if changed is None:
            return False
        if changed.starts >= UNCONFIRMED_STARTS:
            self.records.fail(
                changed, with_output("The new client kept exiting.", self.tail(mine))
            )
            return False
        self.watch(changed)
        return True

    def unrecorded(self, mine: ClientContainer, holder: ClientContainer | None) -> bool:
        if self.lost_update(mine):
            return False
        if self.claim(holder):
            return True
        if mine.name != self.aside or not self.recover(holder):
            self.wait("Another container runs this client")
        return False

    def outsider(self, record: Record | None) -> bool:
        # Not a container of this client: it never takes part in a handover.
        if record is not None and not record.finished:
            self.wait("A client update is in progress")
            return False
        return True

    def lost_update(self, mine: ClientContainer) -> bool:
        """This container was made by an update whose record is lost: fail it.

        Only while the previous container exists: it then runs the client again.
        """
        label = label_of(mine)
        if label is None or label.previous in (None, self.me):
            return False
        assert label.previous
        if self.api.find(label.previous) is None:
            return False
        return self.recover_record(mine, label)

    def recover_record(self, mine: ClientContainer, label: UpdateLabel) -> bool:
        try:
            record = Record(
                message=label.message,
                target=mine.reference,
                image=mine.image,
                old=label.previous,
                new=self.me,
            )
        except ValueError:
            return False
        self.records.recover(record, LOST)
        return True

    def recover(self, holder: ClientContainer | None) -> bool:
        """The record is lost while this container stands aside: fail the update.

        The container under the name carries the update's message in its label.
        """
        label = label_of(holder)
        if holder is None or label is None:
            return False
        try:
            record = Record(
                message=label.message,
                target=holder.reference,
                image=holder.image,
                old=self.me,
                new=holder.id,
            )
        except ValueError:
            return False
        self.records.recover(record, LOST)
        return True

    def step_back(self, record: Record, holder: ClientContainer | None) -> bool:
        """The update failed: start the previous container and remove this one.

        Without a previous container, this one is the only client left: it runs.
        """
        previous = self.api.find(record.old) if record.old else None
        if previous is None:
            if holder is not None and holder.id == self.me:
                logger.warning(
                    "The client update failed and the previous client container is "
                    "gone: this container runs the client."
                )
                return True
            self.wait("Another container runs this client")
            return False
        if not previous.running:
            # The previous container then removes this one and takes its name back.
            logger.info("Starting the previous client container")
            with suppress(OSError, ValueError):
                self.api.start(previous.id)
            restarted = self.api.find(previous.id)
            if restarted is None or not restarted.running:
                self.wait("Waiting for the previous client to start", POLL_SECONDS)
                return False
        self.leave()
        return False

    def clean_up(
        self, record: Record, role: Role, holder: ClientContainer | None
    ) -> bool:
        losers = {record.old} if record.state == "confirmed" else {record.new}
        if role == "other":
            losers = {record.old, record.new}
        if self.is_new(holder, record) and record.state != "confirmed":
            assert holder
            losers.add(holder.id)
        for loser in losers - {None, self.me}:
            assert loser
            self.api.remove(loser)
        if holder is not None and holder.id in losers:
            holder = None
        if self.claim(holder):
            return True
        if role == "old":
            current = self.api.find(self.slot)
            # Someone else runs a client under the name: that one stays. A loser
            # still being removed, or a failed rename, is tried again.
            if current is not None and current.running and current.id not in losers:
                self.leave()
                return False
        # The standby of a failed update takes the name back once the new client
        # is removed: soon, not after the idle wait.
        self.wait(
            "Another container runs this client",
            POLL_SECONDS if role == "old" else IDLE_SECONDS,
        )
        return False

    def claim(self, holder: ClientContainer | None) -> bool:
        if holder is not None:
            return holder.id == self.me
        try:
            self.api.rename(self.me, self.slot)
        except ValueError:
            return False
        logger.info("Took back the container name %s", self.slot)
        return True

    def wait(self, why: str, seconds: float = IDLE_SECONDS) -> None:
        logger.info("%s. Not starting the client here.", why)
        self.sleep(seconds)

    def leave(self) -> None:
        logger.info("Removing this container: the client runs in another one")
        with suppress(OSError, ValueError):
            self.api.remove(self.me)
        self.sleep(IDLE_SECONDS)

    def watch(self, record: Record) -> None:
        threading.Thread(target=self.expire, args=(record,), daemon=True).start()

    def expire(self, record: Record) -> None:
        """The new client's own time limit, for when nothing else stands by."""
        start = record.standby_since
        if start is None:
            start = self.clock()
        deadline = start + self.limit + WATCHDOG_MARGIN_SECONDS
        self.sleep(max(0.0, deadline - self.clock()))
        reason = (
            f"The new client did not confirm the update within "
            f"{round(self.limit)} seconds."
        )
        try:
            # Fails only a record still starting: a confirmed one stays confirmed.
            failed = retried(lambda: self.records.fail(record, reason), self.sleep)
            if failed is not None:
                retried(self.settle, self.sleep, RESTORE_TRIES)
        except (OSError, ValueError) as error:
            logger.warning("Could not end the client update: %s", error)

    def standby(self, record: Record) -> None:
        """Do no platform work; hand over and watch until the update ends."""
        logger.info("Handing over to the client image %s", record.target)
        stopped = 0
        while True:
            current = self.records.standing_by(record, self.clock())
            if current is None:
                return
            record = current
            deadline = (record.standby_since or 0) + self.limit
            try:
                new = self.hand_over(record, deadline)
            except ReplacedError:
                self.records.fail(record, REPLACED)
                return
            except ValueError as error:
                self.records.fail(record, f"Could not start the new client: {error}")
                return
            except OSError as error:
                if self.clock() >= deadline:
                    self.records.fail(record, f"Docker was unavailable: {error}")
                    return
                logger.warning("Docker unavailable during the update: %s", error)
                self.sleep(POLL_SECONDS)
                continue
            if new is None:
                if self.records.load() == record:
                    self.records.fail(record, "The new client container disappeared.")
                return
            stopped = 0 if new.running else stopped + 1
            if reason := self.verdict(new, stopped, deadline):
                self.records.fail(record, with_output(reason, self.tail(new)))
                return
            self.sleep(POLL_SECONDS)

    def verdict(self, new: ClientContainer, stopped: int, deadline: float) -> str:
        late = self.clock() >= deadline
        if new.created and late:
            return (
                f"The new client never started: the previous client, which starts "
                f"it, was not running until the time limit of {round(self.limit)} "
                f"seconds passed."
            )
        if new.restarts >= UNCONFIRMED_STARTS - 1 or stopped >= STOPPED_POLLS:
            return "The new client kept exiting."
        if late:
            return (
                f"The new client did not confirm the update within "
                f"{round(self.limit)} seconds."
            )
        return ""

    def tail(self, container: ClientContainer) -> str:
        try:
            return self.api.output(container.id)
        except OSError, ValueError:
            return ""

    def hand_over(self, record: Record, deadline: float) -> ClientContainer | None:
        mine = self.api.find(self.me)
        if mine is not None and mine.name == self.slot:
            stale = self.api.find(self.aside)
            if stale is not None and stale.id != self.me:
                self.api.remove(stale.id)
            self.api.rename(self.me, self.aside)
        new_id = record.new
        if new_id is None:
            holder = self.api.find(self.slot)
            if holder is None:
                labels = {UPDATE_LABEL: update_label(record.message, self.me)}
                new_id = self.api.clone(self.me, self.slot, record.target, labels)
            elif self.is_new(holder, record):
                new_id = holder.id
            else:
                raise ReplacedError
            if self.records.change(record, new=new_id) is None:
                return None
        new = self.api.find(new_id)
        if new is not None and new.image != record.image:
            raise ValueError("the image changed on the machine during the update")
        # Too late to start it: the update fails as it is.
        if new is not None and new.created and self.clock() < deadline:
            self.api.start(new_id)
            new = self.api.find(new_id)
        return new

    def prepare(self, probe: Path, message: UUID, target: str) -> Record | None:
        """Check the target image; None when this client already runs it."""
        image = self.api.resolve(target)
        if image == self.own_image()[1]:
            return None
        try:
            output = self.api.check(probe, image)
        except NotClientError:
            raise ValueError(not_client(target)) from None
        check_output(output)
        return Record(message=message, target=target, image=image, old=self.me)

    def begin(self, record: Record) -> None:
        self.records.begin(record)

    def awaits_proof(self, message: UUID) -> bool:
        """This client is the unconfirmed product of the update: it proves first."""
        record = retried(self.records.load, self.sleep)
        return (
            record is not None
            and record.message == message
            and not record.finished
            and retried(lambda: self.role(record), self.sleep) == "new"
        )

    def redelivered(self, message: UUID) -> bool:
        """Answer a message this client already acted on; False for a new one."""
        try:
            return self.answer(message)
        except OSError, ValueError:
            if confirmed(self.records, message):
                return True
            raise

    def answer(self, message: UUID) -> bool:
        record = self.records.load()
        if record is None or record.message != message:
            mine = retried(lambda: self.api.find(self.me), self.sleep)
            label = label_of(mine)
            if mine is not None and label is not None and label.message == message:
                # Made by this update, but its record is gone: never "done".
                if record is None:
                    self.recover_record(mine, label)
                raise ValueError(LOST)
            if record is not None and not record.finished:
                raise ValueError("Another client update is in progress")
            return False
        if not record.finished:
            if retried(lambda: self.role(record), self.sleep) != "new":
                raise ValueError("The client update is in progress")
            record = self.records.change(record, state="confirmed") or record
            record = self.records.load() or record
        if record.state != "confirmed":
            raise ValueError(record.reason or FAILED)
        logger.info("Client update to %s confirmed", record.target)
        if record.old and record.old != self.me:
            # Otherwise the previous container removes itself once it sees this.
            with suppress(OSError, ValueError):
                self.api.remove(record.old)
        return True


def confirmed(records: Records, message: UUID) -> bool:
    try:
        record = records.load()
    except OSError:
        return False
    return (
        record is not None
        and record.message == message
        and (record.state == "confirmed")
    )


@dataclass(frozen=True)
class PodImage:
    image: str
    # The reference requested on the profile, when this pod runs its pinned image.
    reference: str | None
    digest: str | None


@dataclass(frozen=True)
class Deployment:
    image: str
    container: str
    recreate: bool
    annotation: str | None
    # Its resourceVersion, for changes that must not cross another one.
    version: str = ""
    # The marker annotation on the Deployment itself (not on its pod template).
    outcome: str | None = None


class Marker(Payload):
    """The update as the Deployment carries it; its outcome is final."""

    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)

    message: UUID
    state: str
    reason: str | None = None
    # The new image pinned to its digest, and what the profile asked for.
    image: str | None = None
    target: str | None = None
    # The image and the image annotation of the template before the switch.
    previous: str | None = None
    previous_reference: str | None = None
    # Wall clock: when the guard switches back.
    deadline: float | None = None

    @property
    def finished(self) -> bool:
        return self.state in FINISHED

    def active(self, now: float) -> bool:
        return not self.finished and now < (self.deadline or 0) + GUARD_MARGIN_SECONDS

    def ended(self, state: str, reason: str | None = None) -> str:
        return self.model_copy(
            update={"state": state, "reason": reason}
        ).model_dump_json()


def marker_of(deployment: Deployment) -> Marker | None:
    try:
        marker = Marker.model_validate_json(deployment.outcome or "")
    except ValidationError:
        return None
    if not marker.finished and (marker.image is None or marker.previous is None):
        return None
    return marker


class GuardPlan(Payload):
    """What a guard Job watches: it runs the previous client image."""

    deployment: str = ""
    job: str
    message: UUID
    image: str
    # Wall clock: the guard runs on any node, and a replaced guard pod goes on.
    deadline: float
    limit: float


class KubernetesApi(Protocol):
    def own(self) -> PodImage: ...
    def deployment(self) -> Deployment: ...
    def patch(
        self,
        container: str,
        image: str,
        annotation: str | None,
        *,
        outcome: str | None = None,
        version: str | None = None,
    ) -> None: ...
    def mark(self, outcome: str, version: str) -> None: ...
    def check(self, probe: Path, target: str) -> tuple[str, str]: ...
    def start_guard(self, plan: GuardPlan, image: str, seconds: int) -> None: ...
    def remove_guards(self) -> None: ...
    def client_seen(self, image: str) -> bool: ...


ANNOTATION = "ai.luml.prisma/client-image"
OUTCOME = "ai.luml.prisma/client-update"
GUARD_LABEL = "ai.luml.prisma/client-guard"


def annotation(reference: str, image: str) -> str:
    return json.dumps({"reference": reference, "image": image})


def annotated_reference(value: str | None, image: str) -> str | None:
    try:
        data = json.loads(value or "")
        if data["image"] == image and isinstance(data["reference"], str):
            return data["reference"]
    except ValueError, KeyError, TypeError:
        pass
    return None


def digest_of(image: str) -> str | None:
    match = re.search(r"@(sha256:[0-9a-f]{64})$", image)
    return match[1] if match else None


def pinned(image: str, digest: str | None) -> str:
    if digest is None or "@sha256:" in image:
        return image
    name, _, tag = image.rpartition(":")
    # A colon before the last slash belongs to a registry port, not a tag.
    return f"{name if name and '/' not in tag else image}@{digest}"


def guard_job(message: UUID) -> str:
    return f"luml-guard-{message.hex}"


def guard_label(deployment: str) -> str:
    return hashlib.sha256(deployment.encode()).hexdigest()[:32]


def expiry_reason(seen: bool, limit: float) -> str:
    if seen:
        return (
            f"The pod of the new client ran, but the client did not confirm the "
            f"update within {round(limit)} seconds."
        )
    return f"The new client did not start within {round(limit)} seconds."


def switch_back(api: KubernetesApi, message: UUID, reason: str) -> Marker | None:
    """Switch the Deployment back unless the update has an outcome; the marker after.

    Each change is made only against the resourceVersion it read: of a confirmation
    and switches back made together, exactly one holds.
    """
    for _ in range(RESTORE_TRIES):
        deployment = api.deployment()
        marker = marker_of(deployment)
        if marker is None or marker.message != message or marker.finished:
            return marker
        assert marker.previous
        try:
            if deployment.image != marker.image:
                # Someone else changed the image: it stays, the update failed.
                api.mark(marker.ended("failed", CHANGED), deployment.version)
            else:
                logger.info("Switching the Deployment back to %s", marker.previous)
                api.patch(
                    deployment.container,
                    marker.previous,
                    marker.previous_reference,
                    outcome=marker.ended("failed", reason),
                    version=deployment.version,
                )
        except ChangedError:
            continue
    raise ValueError("The Deployment kept changing")


def guard(
    api: KubernetesApi,
    plan: GuardPlan,
    *,
    clock: Callable[[], float] = time.time,
    sleep: Callable[[float], None] = time.sleep,
) -> str:
    """Switch the Deployment back at the deadline unless the update has an outcome.

    Reads only the Deployment and the time: a replaced guard pod goes on where the
    lost one stopped. Returns what it did, for its log.
    """
    seen = False
    while True:
        try:
            deployment = api.deployment()
            marker = marker_of(deployment)
            if marker is not None and marker.message == plan.message:
                if marker.finished:
                    return "The client update has an outcome."
                if deployment.image != marker.image:
                    switch_back(api, plan.message, CHANGED)
                    return CHANGED
                with suppress(OSError, ValueError, KeyError, TypeError):
                    seen = seen or api.client_seen(plan.image)
                if clock() >= plan.deadline:
                    switch_back(api, plan.message, expiry_reason(seen, plan.limit))
                    return "Switched the Deployment back to the previous image."
            elif marker is not None and marker.active(clock()):
                return "Another client update replaced this one."
            elif clock() >= plan.deadline + GUARD_MARGIN_SECONDS:
                return "The Deployment never switched to the new image."
        except (OSError, ValueError, KeyError, TypeError) as error:
            logger.warning("Guard of the client update, retrying: %s", error)
        sleep(GUARD_POLL_SECONDS)


class KubernetesHandover:
    def __init__(
        self,
        records: Records,
        api: KubernetesApi,
        pod: str,
        *,
        limit: float,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.records = records
        self.api = api
        self.pod = pod
        self.limit = limit
        self.clock = clock
        self.sleep = sleep

    def problem(self) -> str | None:
        """Why this client cannot update itself; None when it can."""
        try:
            self.api.own()
            self.api.deployment()
        except (OSError, ValueError, KeyError, TypeError) as error:
            return f"This client cannot update itself: {error}"
        return None

    def capable(self) -> bool:
        return self.problem() is None

    def own_image(self) -> tuple[str, str | None]:
        own = self.api.own()
        return own.reference or own.image, own.digest

    def settle(self) -> None:
        """Return once this pod may run the client; until then, wait."""
        while not self.step():
            pass

    def step(self) -> bool:
        """Take one start decision; True when this pod runs the client."""
        try:
            deployment = self.api.deployment()
        except OSError, ValueError, KeyError, TypeError:
            # Without the marker only a finished record, or none, lets it run.
            record = self.readable()
            if record is None or record.finished:
                return True
            raise
        marker = marker_of(deployment)
        record = self.readable()
        if marker is not None and not marker.finished:
            return self.during(deployment, marker, record)
        if (
            record is not None
            and not record.finished
            and (marker is None or marker.message != record.message)
        ):
            # The marker comes with the new image: without it, nothing was switched,
            # or the switch was undone (rollout undo also takes back the marker).
            with suppress(OSError):
                self.records.fail(record, CHANGED if record.switched else NOT_SWITCHED)
            return True
        if marker is None:
            return True
        self.note(marker, record)
        if (
            marker.state == "failed"
            and deployment.image != marker.image
            and self.api.own().image == marker.image
        ):
            logger.info("Waiting for the previous client image to replace this pod")
            self.sleep(IDLE_SECONDS)
            return False
        self.forget_guards()
        return True

    def readable(self) -> Record | None:
        """The record, or None when it cannot be read: the marker decides then."""
        try:
            return self.records.load()
        except OSError as error:
            logger.warning("Could not read the client update record: %s", error)
            self.records.set_aside()
            return None

    def note(self, marker: Marker, record: Record | None) -> None:
        """Keep the record of a finished update in step with the marker."""
        if record is None or record.message != marker.message:
            return
        if record.state == marker.state and record.settled:
            return
        with suppress(OSError):
            self.records.change(
                record, state=marker.state, reason=marker.reason, settled=True
            )

    def during(
        self, deployment: Deployment, marker: Marker, record: Record | None
    ) -> bool:
        if (
            record is not None
            and record.message == marker.message
            and record.finished
            and record.settled
        ):
            # A rollout undo brought back the marker of an update that has ended.
            with suppress(ChangedError):
                self.api.mark(
                    marker.ended(record.state, record.reason), deployment.version
                )
            return False
        if deployment.image != marker.image:
            switch_back(self.api, marker.message, CHANGED)
            return False
        if self.api.own().image != marker.image:
            # The previous pod: Recreate ends it. Should the guard be gone, this pod
            # switches back once the guard would have.
            if self.clock() >= (marker.deadline or 0) + GUARD_MARGIN_SECONDS:
                seen = False
                with suppress(OSError, ValueError, KeyError, TypeError):
                    seen = self.api.client_seen(marker.image)
                switch_back(self.api, marker.message, expiry_reason(seen, self.limit))
                return False
            logger.info("Waiting for the Deployment to replace this pod")
            self.sleep(POLL_SECONDS)
            return False
        counted = self.count(marker, record)
        if counted.state == "failed":
            switch_back(self.api, marker.message, counted.reason or FAILED)
            return False
        if counted.starts >= UNCONFIRMED_STARTS:
            reason = (
                f"The new client did not confirm the update in "
                f"{UNCONFIRMED_STARTS} starts."
            )
            switch_back(self.api, marker.message, reason)
            with suppress(OSError):
                self.records.fail(counted, reason)
            return False
        self.watch(counted)
        return True

    def count(self, marker: Marker, record: Record | None) -> Record:
        """Count this start of the new client in the record; rebuilt if lost."""
        assert marker.image
        if record is None or record.message != marker.message:
            record = Record(
                message=marker.message,
                target=marker.target or marker.image,
                image=marker.image,
                previous=marker.previous,
                previous_reference=marker.previous_reference,
                switched=True,
            )
        counted = record.model_copy(update={"starts": record.starts + 1})
        try:
            current = self.records.restore(record)
            return self.records.change(current, starts=current.starts + 1) or counted
        except OSError as error:
            # The guard and this start's time limit still switch back.
            logger.warning("Could not count the start in the record: %s", error)
            return counted

    def forget_guards(self) -> None:
        """Remove a guard Job left behind; it would end by itself anyway."""
        try:
            self.api.remove_guards()
        except (OSError, ValueError, KeyError, TypeError) as error:
            logger.info("Could not remove the guard Jobs: %s", error)

    def watch(self, record: Record) -> None:
        threading.Thread(target=self.expire, args=(record,), daemon=True).start()

    def expire(self, record: Record) -> None:
        self.sleep(self.limit)
        reason = (
            f"The new client did not confirm the update within "
            f"{round(self.limit)} seconds."
        )
        try:
            # Switches back only an update still starting: a confirmed one stays.
            marker = retried(
                lambda: switch_back(self.api, record.message, reason),
                self.sleep,
                RESTORE_TRIES,
            )
        except (OSError, ValueError) as error:
            # The guard or the next start of this pod switches back instead.
            logger.warning("Could not switch the Deployment back: %s", error)
            return
        if marker is not None:
            self.note(marker, self.readable())

    def prepare(self, probe: Path, message: UUID, target: str) -> Record | None:
        """Check the Deployment and the target image; None when already running."""
        deployment = self.api.deployment()
        if not deployment.recreate:
            raise ValueError(RECREATE)
        own = self.api.own()
        try:
            pinned_target, output = self.api.check(probe, target)
        except NotClientError:
            raise ValueError(not_client(target)) from None
        check_output(output)
        if digest_of(pinned_target) in (own.digest, digest_of(own.image)):
            return None
        return Record(
            message=message,
            target=target,
            image=pinned_target,
            pod=self.pod,
            previous=deployment.image,
            previous_reference=deployment.annotation,
        )

    def checked_deployment(self, record: Record) -> tuple[Deployment, PodImage]:
        # Read again: the strategy or the image may have changed during the checks.
        deployment = self.api.deployment()
        if not deployment.recreate:
            raise ValueError(RECREATE)
        if (deployment.image, deployment.annotation) != (
            record.previous,
            record.previous_reference,
        ):
            raise ValueError(CHANGED_BEFORE)
        current = marker_of(deployment)
        # A marker still starting long after its deadline was left behind.
        if current is not None and current.active(self.clock()):
            raise ValueError("Another client update is in progress")
        own = self.api.own()
        if own.image != deployment.image:
            raise ValueError(CHANGED_BEFORE)
        if not (digest_of(own.image) or own.digest):
            raise ValueError("Cannot roll back without the running image digest")
        return deployment, own

    def begin(self, record: Record) -> None:
        deployment, own = self.checked_deployment(record)
        self.records.begin(record)
        deadline = self.clock() + self.limit
        try:
            plan = GuardPlan(
                job=guard_job(record.message),
                message=record.message,
                image=record.image,
                deadline=deadline,
                limit=self.limit,
            )
            # Started first: it also switches back a new pod that never starts.
            self.api.start_guard(
                plan,
                pinned(own.image, own.digest),
                GUARD_JOB_SECONDS,
            )
        except (OSError, ValueError) as error:
            self.abandon(record, f"Could not start the guard of the update: {error}")
        if self.clock() >= deadline:
            self.abandon(record, "The update guard expired before the switch.")
        previous = pinned(own.image, own.digest)
        reference = record.previous_reference
        if previous != own.image:
            reference = annotation(own.image, previous)
        marker = Marker(
            message=record.message,
            state="starting",
            image=record.image,
            target=record.target,
            previous=previous,
            previous_reference=reference,
            deadline=deadline,
        )
        try:
            # The image and the marker change together, only on the Deployment read.
            self.api.patch(
                deployment.container,
                record.image,
                annotation(record.target, record.image),
                outcome=marker.model_dump_json(),
                version=deployment.version,
            )
        except ChangedError:
            self.abandon(record, CHANGED_BEFORE)
        except (OSError, ValueError) as error:
            switched = self.switched(record.message)
            if switched is None:
                # The wrapper reconciles the marker on restart. Keep the guard alive.
                return
            if not switched:
                self.abandon(
                    record, f"Could not switch the Deployment to the new image: {error}"
                )
        try:
            self.records.change(record, switched=True)
        except OSError as error:
            # The Deployment marker is authoritative after the switch.
            logger.warning("Could not save the local switch record: %s", error)

    def abandon(self, record: Record, reason: str) -> Never:
        self.records.fail(record, reason)
        self.forget_guards()
        raise ValueError(reason)

    def switched(self, message: UUID) -> bool | None:
        """Whether a patch whose answer was lost was made."""
        try:
            marker = marker_of(retried(self.api.deployment, self.sleep))
        except (OSError, ValueError) as error:
            logger.warning("Could not verify the Deployment switch: %s", error)
            return None
        return marker is not None and marker.message == message

    def awaits_proof(self, message: UUID) -> bool:
        """This pod is the unconfirmed product of the update: it proves first."""
        deployment = retried(self.api.deployment, self.sleep)
        marker = marker_of(deployment)
        if marker is None:
            record = self.stand_in(message)
            return record is not None and self.runs(record.image, deployment)
        if marker.message != message or marker.finished:
            return False
        return self.runs(marker.image, deployment)

    def runs(self, image: str | None, deployment: Deployment) -> bool:
        """Whether this pod and the Deployment run the image of the update."""
        own = retried(self.api.own, self.sleep)
        return own.image == image == deployment.image

    def stand_in(self, message: UUID) -> Record | None:
        """The switched, unfinished record of the message: it stands in for a marker."""
        record = self.readable()
        if (
            record is None
            or record.message != message
            or record.finished
            or not record.switched
        ):
            return None
        return record

    def redelivered(self, message: UUID) -> bool:
        """Answer a message this client already acted on; False for a new one."""
        deployment = retried(self.api.deployment, self.sleep)
        marker = marker_of(deployment)
        if marker is not None and marker.message == message:
            return self.answer(deployment, marker)
        record = self.readable()
        if record is not None and record.message == message:
            if record.state == "confirmed":
                return True
            if record.state == "failed":
                raise ValueError(record.reason or FAILED)
            if not record.switched:
                raise ValueError("The client update is in progress")
            # The marker was removed, made unreadable or replaced on the cluster.
            if marker is None and self.runs(record.image, deployment):
                return self.confirm_record(record, deployment)
            raise self.refused(message, CHANGED)
        if marker is not None and not marker.finished:
            raise ValueError("Another client update is in progress")
        if record is not None and not record.finished:
            raise ValueError("Another client update is in progress")
        return False

    def answer(self, deployment: Deployment, marker: Marker) -> bool:
        if not marker.finished:
            own = retried(self.api.own, self.sleep)
            # The previous pod before the Deployment replaces it.
            if own.image != marker.image and deployment.image == marker.image:
                raise ValueError("The client update is in progress")
            marker = self.confirm(marker.message)
        self.note(marker, self.readable())
        if marker.state != "confirmed":
            raise ValueError(marker.reason or FAILED)
        logger.info("Client update to %s confirmed", marker.target)
        self.forget_guards()
        return True

    def confirm(self, message: UUID) -> Marker:
        """Mark the update confirmed, while the Deployment runs the new image."""
        for _ in range(RESTORE_TRIES):
            deployment = retried(self.api.deployment, self.sleep)
            marker = marker_of(deployment)
            if marker is None or marker.message != message:
                raise self.refused(message, CHANGED)
            if marker.finished:
                return marker
            if deployment.image != marker.image:
                return switch_back(self.api, message, CHANGED) or marker
            try:
                self.api.mark(marker.ended("confirmed"), deployment.version)
            except ChangedError:
                continue
            except OSError:
                self.sleep(POLL_SECONDS)
                continue
            except ValueError:
                found = marker_of(retried(self.api.deployment, self.sleep))
                if found is not None and found.message == message and found.finished:
                    return found
                raise
            return marker.model_copy(update={"state": "confirmed"})
        raise self.refused(
            message, "Could not confirm the update: the Deployment kept changing."
        )

    def confirm_record(self, record: Record, deployment: Deployment) -> bool:
        """Confirm from the record, with a marker built from it."""
        marker = Marker(
            message=record.message,
            state="confirmed",
            image=record.image,
            target=record.target,
            previous=record.previous,
            previous_reference=record.previous_reference,
        )
        for _ in range(RESTORE_TRIES):
            try:
                self.api.mark(marker.model_dump_json(), deployment.version)
            except (OSError, ValueError) as error:
                deployment = retried(self.api.deployment, self.sleep)
                found = marker_of(deployment)
                if found is not None and found.message == record.message:
                    return self.answer(deployment, found)
                if found is not None or not self.runs(record.image, deployment):
                    raise self.refused(record.message, CHANGED) from None
                if not isinstance(error, (ChangedError, OSError)):
                    raise
                continue
            return self.answer(deployment, marker)
        raise self.refused(
            record.message,
            "Could not confirm the update: the Deployment kept changing.",
        )

    def refused(self, message: UUID, reason: str) -> ValueError:
        """A final failed answer: the record of the message ends with it."""
        record = self.readable()
        if record is not None and record.message == message and not record.finished:
            with suppress(OSError):
                self.records.fail(record, reason)
        return ValueError(reason)


RECREATE = (
    "The client's Deployment must use the Recreate strategy, so that two clients "
    "never run together."
)
CHANGED_BEFORE = (
    "The client's Deployment was changed on the cluster while the update started; "
    "nothing was switched."
)

type Handover = DockerHandover | KubernetesHandover
