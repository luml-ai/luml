import asyncio
import math
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from contextlib import nullcontext
from dataclasses import dataclass
from functools import partial
from importlib.metadata import entry_points
from typing import Self
from uuid import UUID

import httpx2

from luml_prisma._launch import diagnostic
from luml_prisma.harness import MockHarness
from luml_prisma.memory import transfer_memory
from luml_prisma.skills import SkillStore, listed_secrets, listed_skills
from luml_prisma.updates import update_client

OFFLINE_AFTER_SECONDS = 120
MIN_REQUESTED_WAIT = 1.0


@dataclass(frozen=True)
class Message:
    """A delivery to a package handler. Its ID is stable across redeliveries."""

    id: UUID
    type: str
    key: str | None
    content: dict[str, object]

    @classmethod
    def from_json(cls, row: object) -> Self:
        if not isinstance(row, dict):
            raise httpx2.RemoteProtocolError("Expected a message object")
        raw_id, kind = row.get("id"), row.get("type")
        key, content = row.get("key"), row.get("content")
        if (
            not isinstance(raw_id, str)
            or not isinstance(kind, str)
            or not kind.strip()
            or (key is not None and not isinstance(key, str))
            or not isinstance(content, dict)
        ):
            raise httpx2.RemoteProtocolError("Invalid message fields")
        try:
            message_id = UUID(raw_id)
        except ValueError as exc:
            raise httpx2.RemoteProtocolError("Invalid message ID") from exc
        return cls(message_id, kind, key, content)


type MessageHandler = Callable[[MockHarness, Message], Awaitable[None]]
# A poll handler may return the seconds after which the next poll is due at the latest.
type PollHandler = Callable[[MockHarness, list[Message]], Awaitable[float | None]]


class PlatformRefusedError(ValueError):
    pass


class _UpdateWithdrawnError(Exception):
    pass


def _refuses_key(response: httpx2.Response) -> bool:
    if response.status_code != 401:
        return False
    try:
        return response.json() == {"detail": "Not authenticated"}
    except (ValueError, RecursionError):
        return False


def check_response(response: httpx2.Response) -> None:
    # Only the platform's refusal of a revoked or unknown key is final; an ingress
    # can answer with other 3xx or 4xx codes for a while, for example during a deploy.
    if _refuses_key(response):
        raise PlatformRefusedError("Platform refused the agent request (HTTP 401)")
    response.raise_for_status()


def json_payload(response: httpx2.Response) -> object:
    try:
        return response.json()
    except (ValueError, RecursionError) as exc:
        raise httpx2.RemoteProtocolError("Platform returned malformed JSON") from exc


async def retry[T](operation: Callable[[], Awaitable[T]], interval: float) -> T:
    while True:
        try:
            return await operation()
        except (httpx2.HTTPStatusError, httpx2.TransportError):
            await asyncio.sleep(interval)


class MessageQueue:
    def __init__(
        self, client: httpx2.AsyncClient, harness: MockHarness, interval: float
    ) -> None:
        self.client = client
        self.harness = harness
        self.interval = interval
        self.planned_wait = interval
        self.replaced = False
        self.last_contact: float = time.time()
        self.setup_lock = asyncio.Lock()
        self.skills = SkillStore(harness.memory.parent / "skills")
        self.skills_pending = False
        self.handlers: dict[str, MessageHandler] = {"setup changed": self.setup_changed}
        if harness.capabilities.get("update", {}).get("version") == 1:
            self.handlers["update"] = self.update
        if harness.capabilities.get("memory", {}).get("version") == 1:
            self.handlers["memory backup"] = self.memory_operation
            self.handlers["memory restore"] = self.memory_operation
        for entry in entry_points(group="luml_prisma.message_handlers"):
            if entry.name in self.handlers or entry.name in {
                "update",
                "memory backup",
                "memory restore",
            }:
                raise ValueError(f"Duplicate Prisma message handler: {entry.name}")
            self.handlers[entry.name] = entry.load()
        self.poll_handlers: list[PollHandler] = [
            entry.load()() for entry in entry_points(group="luml_prisma.poll_handlers")
        ]
        self.processing: set[UUID] = set()
        self.by_key: dict[str | UUID, OrderedDict[UUID, Message]] = {}

    async def memory_operation(self, harness: MockHarness, message: Message) -> None:
        await retry(
            partial(
                transfer_memory,
                self.client,
                harness.memory,
                message.id,
                harness.work.memory,
                restore=message.type == "memory restore",
            ),
            self.interval,
        )

    async def fetch_setup(self) -> None:
        async with self.setup_lock:
            requested_at = time.time()
            response = await self.client.get("setup")
            check_response(response)
            setup = json_payload(response)
            if not isinstance(setup, dict):
                raise httpx2.RemoteProtocolError("Expected a setup object")
            try:
                skills = listed_skills(setup.pop("skills", []))
                secrets = listed_secrets(setup.pop("secrets", []))
            except ValueError as exc:
                raise httpx2.RemoteProtocolError(str(exc)) from None
            folders, self.skills_pending = await self.skills.sync(skills)
            self.harness.setup = setup
            self.harness.skills = folders
            self.harness.secrets = secrets
            self.last_contact = requested_at

    async def setup_changed(self, harness: MockHarness, message: Message) -> None:
        await retry(self.fetch_setup, self.interval)

    async def update(self, harness: MockHarness, message: Message) -> None:
        async def check() -> None:
            if self.replaced:
                raise _UpdateWithdrawnError
            messages = await self.fetch_messages()
            if self.replaced or message not in messages:
                raise _UpdateWithdrawnError

        async def require_pending() -> None:
            await retry(check, self.interval)

        async with harness.work.updating():
            await require_pending()
            await update_client(
                harness.memory.parent, message.id, message.content, require_pending
            )

    async def fetch_messages(self) -> list[Message]:
        response = await self.client.post("poll")
        check_response(response)
        # Wall time includes machine suspension even when the monotonic clock pauses.
        now = time.time()
        gap = now - self.last_contact
        # A skill that could not be downloaded is fetched again with a new URL.
        if (
            self.skills_pending
            or not 0 <= gap < self.planned_wait + OFFLINE_AFTER_SECONDS
        ):
            await self.fetch_setup()
        else:
            self.last_contact = now
        rows = [] if response.status_code == 204 else json_payload(response)
        if not isinstance(rows, list):
            raise httpx2.RemoteProtocolError("Expected a list of messages")
        return [Message.from_json(row) for row in rows]

    async def poll(self, tasks: asyncio.TaskGroup) -> float:
        """Dispatch new messages; return when poll handlers need the next poll."""
        if self.replaced:
            return math.inf
        # A concurrent confirmation can finish while this snapshot is in transit.
        already_processing = self.processing.copy()
        messages = await self.fetch_messages()
        if self.replaced:
            return math.inf
        requests = [math.inf]
        for on_poll in self.poll_handlers:
            seconds = await on_poll(self.harness, messages)
            if self.replaced:
                return math.inf
            if isinstance(seconds, int | float) and 0 < seconds < math.inf:
                requests.append(max(seconds, MIN_REQUESTED_WAIT))
        self._dispatch(tasks, messages, already_processing)
        return min(requests)

    def _dispatch(
        self,
        tasks: asyncio.TaskGroup,
        messages: list[Message],
        already_processing: set[UUID],
    ) -> None:
        waiting = {message.id for message in messages}
        for pending in self.by_key.values():
            for withdrawn in pending.keys() - waiting:
                del pending[withdrawn]
                self.processing.remove(withdrawn)
        for message in messages:
            if message.id in already_processing or message.id in self.processing:
                continue
            self.processing.add(message.id)
            key = message.id if message.key is None else message.key
            if key in self.by_key:
                self.by_key[key][message.id] = message
            else:
                self.by_key[key] = OrderedDict([(message.id, message)])
                tasks.create_task(self.deliver_key(key))

    async def deliver_key(self, key: str | UUID) -> None:
        pending = self.by_key[key]
        while pending:
            message = next(iter(pending.values()))
            admission = (
                nullcontext()
                if message.type == "update"
                else self.harness.work.running(
                    uses_memory=message.type not in {"memory backup", "memory restore"}
                    and message.type not in self.harness.manages_memory
                )
            )
            async with admission:
                if self.replaced:
                    return
                if pending.pop(message.id, None) is not None:
                    await self.handle_and_confirm(message)
        del self.by_key[key]

    async def handle_and_confirm(self, message: Message) -> None:
        handler = self.handlers.get(message.type)
        outcome = {"status": "not supported"}
        if handler is not None:
            try:
                await handler(self.harness, message)
                outcome = {"status": "done"}
            except _UpdateWithdrawnError:
                self.processing.remove(message.id)
                return
            except Exception as exc:
                reason = str(exc).replace("\x00", "").strip()
                if message.type == "update":
                    reason = diagnostic(reason, limit=2048)
                outcome = {
                    "status": "failed",
                    "reason": (reason or type(exc).__name__)[:2048],
                }
        await retry(partial(self.confirm, message.id, outcome), self.interval)
        self.processing.remove(message.id)

    async def confirm(self, message_id: UUID, outcome: dict[str, str]) -> None:
        response = await self.client.post(
            f"messages/{message_id}/confirm", json=outcome
        )
        # The sender can withdraw a message or its lifetime can end during handling.
        if response.status_code == 204:
            return
        if response.status_code in {404, 410} and json_payload(response) == {
            "detail": "Agent message not found"
        }:
            return
        check_response(response)
        raise httpx2.RemoteProtocolError("Missing message confirmation")
