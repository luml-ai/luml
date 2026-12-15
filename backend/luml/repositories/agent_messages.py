import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cache
from importlib.metadata import entry_points
from uuid import UUID, uuid7

from fastapi import status
from sqlalchemy import ColumnElement, delete, func, or_, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from luml.infra import agent_transports
from luml.infra.agent_transports import AgentTarget
from luml.infra.exceptions import ApplicationError, AuthError, NotFoundError
from luml.models import (
    AgentCheckpointOrm,
    AgentMessageOrm,
    AgentMessageOutcomeOrm,
    AgentOrm,
)
from luml.models.auth import AuthAgent
from luml.repositories.agent_access import agent_for_key, require_prisma_client
from luml.repositories.base import RepositoryBase
from luml.repositories.checkpoint_storage import revoke_restore
from luml.schemas.agent_message import (
    AgentMessage,
    MessageConfirmation,
    MessageContent,
    MessageOutcome,
)

logger = logging.getLogger(__name__)
CONFIRMATION_RETENTION = timedelta(days=3)
OUTCOME_TIMEOUT_SECONDS = 5
STOPPED_RESPONDING = "The agent stopped responding."
ONLINE_EXPIRY_TYPES = ("setup changed", "update", "memory backup", "memory restore")
OPERATION_LIFETIME = timedelta(days=1)
BUCKET_RETRY_DELAY = timedelta(minutes=15)


@dataclass(frozen=True)
class TransactionalOutcome:
    """Apply a database change in the queue's outcome-delivery transaction."""

    apply: Callable[[AsyncSession, MessageOutcome], Awaitable[None]]


@dataclass(frozen=True)
class MessageType:
    """Outcome callbacks may be retried. Deduplicate using the message ID."""

    package: str
    lifetime: timedelta
    replace: bool
    on_outcome: Callable[[MessageOutcome], Awaitable[None]] | TransactionalOutcome
    retain_until_confirmed: bool = False
    on_reconnect: Callable[[AgentMessage, AgentOrm], AgentMessage] | None = None

    def __post_init__(self) -> None:
        if not self.package.strip() or self.lifetime <= timedelta(0):
            raise ValueError("A message type needs a package and positive lifetime")

    async def notify(self, session: AsyncSession, outcome: MessageOutcome) -> None:
        if isinstance(self.on_outcome, TransactionalOutcome):
            await self.on_outcome.apply(session, outcome)
        else:
            await self.on_outcome(outcome)


async def _setup_changed_outcome(outcome: MessageOutcome) -> None:
    logger.info(
        "Agent %s setup change %s: %s", outcome.agent_id, outcome.id, outcome.status
    )


async def _client_update_outcome(
    session: AsyncSession, outcome: MessageOutcome
) -> None:
    agent = await session.scalar(
        select(AgentOrm)
        .where(
            AgentOrm.id == outcome.agent_id, AgentOrm.update_message_id == outcome.id
        )
        .with_for_update()
    )
    if agent is None:
        return
    if outcome.status == "done":
        if agent.installed_update:
            agent.clear_client_update()
        else:
            agent.update_failure = (
                "The client confirmed the update without declaring the new version."
            )
    elif outcome.status == "not delivered":
        agent.update_failure = "The update request was not delivered."
    else:
        agent.update_failure = (
            outcome.reason or "The client does not support this update."
        )


async def _memory_outcome(session: AsyncSession, outcome: MessageOutcome) -> None:
    agent = await session.scalar(
        select(AgentOrm)
        .where(
            AgentOrm.id == outcome.agent_id, AgentOrm.memory_message_id == outcome.id
        )
        .with_for_update()
    )
    if agent is None:
        return
    if outcome.content.get("restore_granted"):
        await revoke_restore(session, agent, outcome.id)
    agent.memory_message_id = None
    agent.memory_error = None
    if outcome.type == "memory backup":
        failed = await session.get(AgentCheckpointOrm, outcome.id) is None
    else:
        failed = outcome.status != "done"
    if failed:
        if outcome.reason == "Bucket unavailable":
            agent.memory_error = "bucket_unavailable"
        else:
            agent.memory_error = (
                "backup_failed" if outcome.type == "memory backup" else "restore_failed"
            )
    now = datetime.now(UTC)
    agent.memory_error_at = now if agent.memory_error else None
    if (
        outcome.type == "memory backup"
        and agent.memory_error == "bucket_unavailable"
        and agent.next_backup_at is not None
    ):
        agent.next_backup_at = min(agent.next_backup_at, now + BUCKET_RETRY_DELAY)


@cache
def registered_message_types() -> Mapping[str, MessageType]:
    """Load MessageType definitions from the luml.agent_message_types entry points."""
    types = {
        "setup changed": MessageType(
            "luml", timedelta(days=1), True, _setup_changed_outcome
        ),
        "update": MessageType(
            "luml",
            OPERATION_LIFETIME,
            False,
            TransactionalOutcome(_client_update_outcome),
        ),
    }
    for kind in ("memory backup", "memory restore"):
        types[kind] = MessageType(
            "luml", OPERATION_LIFETIME, False, TransactionalOutcome(_memory_outcome)
        )
    for entry in entry_points(group="luml.agent_message_types"):
        try:
            if not entry.name.strip() or entry.name in types:
                raise ValueError("invalid or duplicate name")
            definition = entry.load()
            if not isinstance(definition, MessageType):
                raise TypeError("not a MessageType")
        except Exception:
            logger.exception("Skipped agent message type %r", entry.name)
            continue
        types[entry.name] = definition
    return types


async def _paired_agent(session: AsyncSession, auth: AuthAgent) -> AgentOrm:
    agent = await agent_for_key(session, auth.key_hash)
    if agent.id != auth.id:
        raise AuthError()
    require_prisma_client(agent)
    return agent


async def _lock_active_agent(session: AsyncSession, agent_id: UUID) -> AgentOrm:
    agent = await session.scalar(
        select(AgentOrm)
        .where(AgentOrm.id == agent_id, AgentOrm.retired_at.is_(None))
        .with_for_update()
    )
    if agent is None:
        raise NotFoundError("Active agent not found")
    return agent


async def stage_message(
    session: AsyncSession,
    agent_id: UUID,
    message_type: str,
    content: MessageContent,
    key: str | None = None,
) -> tuple[AgentMessage, list[UUID]]:
    """Queue a message in a transaction that holds the agent row lock."""
    definition = registered_message_types()[message_type]
    message = AgentMessage(id=uuid7(), type=message_type, content=content, key=key)
    replaced: list[UUID] = []
    if definition.replace:
        replaced = list(
            await session.scalars(
                delete(AgentMessageOrm)
                .where(
                    AgentMessageOrm.agent_id == agent_id,
                    AgentMessageOrm.type == message_type,
                    AgentMessageOrm.package == definition.package,
                    AgentMessageOrm.key == key,
                    AgentMessageOrm.handed_out_at.is_(None),
                )
                .returning(AgentMessageOrm.id)
            )
        )
    session.add(
        AgentMessageOrm(
            **message.model_dump(),
            agent_id=agent_id,
            package=definition.package,
            expires_at=datetime.now(UTC) + definition.lifetime,
        )
    )
    return message, replaced


async def stage_memory_operation(
    session: AsyncSession, agent: AgentOrm, checkpoint_id: UUID | None = None
) -> None:
    if agent.memory_message_id is not None:
        raise ApplicationError("A memory operation is already pending", 409)
    content: MessageContent = (
        {"checkpoint_id": str(checkpoint_id)} if checkpoint_id else {}
    )
    kind = "memory restore" if checkpoint_id else "memory backup"
    message, _ = await stage_message(session, agent.id, kind, content, key="memory")
    agent.memory_message_id = message.id
    # A bucket outage stays visible until an operation reaches the bucket again.
    if agent.memory_error != "bucket_unavailable":
        agent.memory_error = None
        agent.memory_error_at = None


async def cancel_memory_operation(session: AsyncSession, agent: AgentOrm) -> None:
    if agent.memory_message_id is not None:
        pending = await session.get(AgentMessageOrm, agent.memory_message_id)
        if pending is None:
            pending = await session.get(AgentMessageOutcomeOrm, agent.memory_message_id)
        if pending is not None and pending.content.get("restore_granted"):
            await revoke_restore(session, agent, pending.id)
        await session.execute(
            delete(AgentMessageOrm).where(AgentMessageOrm.id == agent.memory_message_id)
        )
        agent.memory_message_id = None


async def mark_agent_seen(
    session: AsyncSession, agent: AgentOrm, now: datetime
) -> None:
    last_seen = agent.last_seen_at or agent.paired_at
    if last_seen is not None:
        offline_at = agent.offline_since or last_seen + agent_transports.ONLINE_WINDOW
        if offline_at < now:
            # Work queued during the outage starts with at most its full lifetime.
            await session.execute(
                update(AgentMessageOrm)
                .where(
                    AgentMessageOrm.agent_id == agent.id,
                    AgentMessageOrm.package == "luml",
                    AgentMessageOrm.type.in_(ONLINE_EXPIRY_TYPES),
                    AgentMessageOrm.handed_out_at.is_(None),
                    AgentMessageOrm.confirmed_at.is_(None),
                )
                .values(
                    expires_at=func.least(
                        AgentMessageOrm.expires_at + (now - offline_at),
                        now + OPERATION_LIFETIME,
                    )
                )
            )
    agent.mark_seen(now)


def expired_messages(now: datetime) -> ColumnElement[bool]:
    retained = [
        (kind, definition.package)
        for kind, definition in registered_message_types().items()
        if definition.retain_until_confirmed
    ]
    offline_before_expiry = (
        select(AgentOrm.id)
        .where(
            AgentOrm.id == AgentMessageOrm.agent_id,
            AgentOrm.transport == agent_transports.PRISMA_CLIENT,
            func.coalesce(
                AgentOrm.offline_since,
                func.coalesce(AgentOrm.last_seen_at, AgentOrm.paired_at)
                + agent_transports.ONLINE_WINDOW,
            )
            < AgentMessageOrm.expires_at,
        )
        .exists()
    )
    paused = (
        (AgentMessageOrm.package == "luml")
        & AgentMessageOrm.type.in_(ONLINE_EXPIRY_TYPES)
        & AgentMessageOrm.handed_out_at.is_(None)
        & AgentMessageOrm.confirmed_at.is_(None)
        & offline_before_expiry
    )
    return (
        (AgentMessageOrm.expires_at <= now)
        & ~paused
        & tuple_(AgentMessageOrm.type, AgentMessageOrm.package).not_in(retained)
    )


async def mark_abandoned(
    session: AsyncSession, now: datetime, *conditions: ColumnElement[bool]
) -> None:
    """Make the deletion trigger report a failure instead of "not delivered".

    A handed-out message expires only when the agent stopped polling for a
    whole lifetime, because every hand-out moves its expiry forward.
    """
    await session.execute(
        update(AgentMessageOrm)
        .where(
            *conditions,
            expired_messages(now),
            AgentMessageOrm.handed_out_at.is_not(None),
            AgentMessageOrm.confirmed_at.is_(None),
        )
        .values(status="failed", reason=STOPPED_RESPONDING)
    )


async def claim_messages(
    session: AsyncSession,
    agent_id: UUID,
    limit: int | None = None,
    *,
    reconnected_at: datetime | None = None,
) -> tuple[list[AgentMessage], list[UUID]]:
    """Hand out the agent's unconfirmed messages in a transaction that holds its
    row lock. Also returns the expired messages to notify after commit."""
    now = datetime.now(UTC)
    await mark_abandoned(session, now, AgentMessageOrm.agent_id == agent_id)
    expired = list(
        await session.scalars(
            delete(AgentMessageOrm)
            .where(
                AgentMessageOrm.agent_id == agent_id,
                expired_messages(now),
            )
            .returning(AgentMessageOrm.id)
        )
    )
    rows = await session.scalars(
        select(AgentMessageOrm)
        .where(
            AgentMessageOrm.agent_id == agent_id,
            AgentMessageOrm.confirmed_at.is_(None),
        )
        .order_by(AgentMessageOrm.position)
        .limit(limit)
        .with_for_update()
    )
    definitions = registered_message_types()
    messages = []
    for row in rows:
        message = AgentMessage.model_validate(row)
        definition = definitions.get(row.type)
        if definition and definition.package == row.package:
            if (
                definition.on_reconnect
                and reconnected_at
                and row.handed_out_at
                and row.handed_out_at < reconnected_at
            ):
                agent = await session.get(AgentOrm, agent_id)
                assert agent is not None
                message = definition.on_reconnect(message, agent)
            row.expires_at = now + definition.lifetime
        row.handed_out_at = row.handed_out_at or now
        messages.append(message)
    return messages, expired


async def settle_message(
    session: AsyncSession, agent_id: UUID, message_id: UUID, body: MessageConfirmation
) -> None:
    """Record the outcome in a transaction that holds the agent row lock.

    Settling again with the same outcome does nothing; a different one conflicts.
    """
    row = await session.scalar(
        select(AgentMessageOrm)
        .where(
            AgentMessageOrm.id == message_id,
            AgentMessageOrm.agent_id == agent_id,
            AgentMessageOrm.handed_out_at.is_not(None)
            | ~expired_messages(datetime.now(UTC)),
        )
        .with_for_update()
    )
    now = datetime.now(UTC)
    if row is None:
        raise NotFoundError("Agent message not found")
    if row.confirmed_at is None:
        row.confirmed_at = now
        row.status = body.status
        row.reason = body.reason
        session.add(
            AgentMessageOutcomeOrm(
                **AgentMessage.model_validate(row).model_dump(),
                agent_id=agent_id,
                package=row.package,
                **body.model_dump(),
            )
        )
    elif row.status != body.status or row.reason != body.reason:
        raise ApplicationError("Message already confirmed", status.HTTP_409_CONFLICT)


class AgentMessageQueue(RepositoryBase):
    async def enqueue(
        self,
        agent_id: UUID,
        message_type: str,
        content: MessageContent,
        key: str | None = None,
    ) -> AgentMessage:
        async with self._get_session() as session, session.begin():
            agent = await _lock_active_agent(session, agent_id)
            message, replaced = await stage_message(
                session, agent_id, message_type, content, key
            )
            target = AgentTarget.of(agent)
        await agent_transports.wake(target)
        await self._notify(replaced)
        return message

    async def claim(
        self, agent_id: UUID, limit: int | None = None
    ) -> list[AgentMessage]:
        async with self._get_session() as session, session.begin():
            agent = await _lock_active_agent(session, agent_id)
            messages, expired = await claim_messages(
                session, agent_id, limit, reconnected_at=agent.last_connection_at
            )
        await self._notify(expired)
        return messages

    async def settle(
        self, agent_id: UUID, message_id: UUID, body: MessageConfirmation
    ) -> None:
        async with self._get_session() as session, session.begin():
            await _lock_active_agent(session, agent_id)
            await settle_message(session, agent_id, message_id, body)
        await self._notify([message_id])

    async def poll(self, auth: AuthAgent) -> list[AgentMessage]:
        async with self._get_session() as session, session.begin():
            agent = await _paired_agent(session, auth)
            now = datetime.now(UTC)
            await mark_agent_seen(session, agent, now)
            if agent.supports_memory and agent.backup_schedule:
                if agent.next_backup_at is None:
                    agent.advance_backup_schedule(now)
                elif agent.next_backup_at <= now and agent.memory_message_id is None:
                    await stage_memory_operation(session, agent)
                    agent.advance_backup_schedule(now)
            messages, expired = await claim_messages(
                session, agent.id, reconnected_at=agent.last_connection_at
            )
        await self._notify(expired)
        return messages

    async def confirm(
        self, auth: AuthAgent, message_id: UUID, body: MessageConfirmation
    ) -> None:
        async with self._get_session() as session, session.begin():
            agent = await _paired_agent(session, auth)
            await settle_message(session, agent.id, message_id, body)
        await self._notify([message_id])

    async def withdraw(self, agent_id: UUID, package: str, key: str | None) -> None:
        async with self._get_session() as session, session.begin():
            await session.scalar(
                select(AgentOrm.id).where(AgentOrm.id == agent_id).with_for_update()
            )
            removed = list(
                await session.scalars(
                    delete(AgentMessageOrm)
                    .where(
                        AgentMessageOrm.agent_id == agent_id,
                        AgentMessageOrm.package == package,
                        AgentMessageOrm.key == key,
                    )
                    .returning(AgentMessageOrm.id)
                )
            )
        await self._notify(removed)

    async def maintain(self) -> None:
        """Expire messages and retry pending package notifications."""
        now = datetime.now(UTC)
        async with self._get_session() as session, session.begin():
            await mark_abandoned(session, now)
            await session.execute(
                delete(AgentMessageOrm).where(
                    or_(
                        expired_messages(now),
                        AgentMessageOrm.confirmed_at <= now - CONFIRMATION_RETENTION,
                    )
                )
            )
            pending = list(await session.scalars(select(AgentMessageOutcomeOrm.id)))
        await self._notify(pending)

    async def _notify(self, message_ids: Iterable[UUID]) -> None:
        for message_id in message_ids:
            try:
                async with self._get_session() as session, session.begin():
                    outcome = await session.scalar(
                        select(AgentMessageOutcomeOrm)
                        .where(AgentMessageOutcomeOrm.id == message_id)
                        .with_for_update(skip_locked=True)
                    )
                    if outcome is None:
                        continue
                    definition = registered_message_types().get(outcome.type)
                    if definition is None or definition.package != outcome.package:
                        logger.warning(
                            "Dropped outcome of agent message %s: package %s no "
                            "longer registers type %r",
                            message_id,
                            outcome.package,
                            outcome.type,
                        )
                        await session.delete(outcome)
                        continue
                    async with asyncio.timeout(OUTCOME_TIMEOUT_SECONDS):
                        await definition.notify(
                            session, MessageOutcome.model_validate(outcome)
                        )
                    await session.delete(outcome)
            except Exception:
                logger.exception(
                    "Could not notify package for agent message %s", message_id
                )
