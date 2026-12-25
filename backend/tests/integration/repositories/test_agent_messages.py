import asyncio
import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta, tzinfo

import pytest
from luml.infra import agent_transports
from luml.infra.agent_transports import ONLINE_WINDOW, AgentTarget
from luml.infra.exceptions import ApplicationError, AuthError, NotFoundError
from luml.models import (
    AgentMessageOrm,
    AgentMessageOutcomeOrm,
    AgentOrm,
    OrganizationOrm,
)
from luml.models.auth import AuthAgent
from luml.repositories import agent_messages
from luml.repositories.agent_messages import (
    STOPPED_RESPONDING,
    AgentMessageQueue,
    MessageType,
    TransactionalOutcome,
)
from luml.repositories.agents import AgentRepository
from luml.schemas.agent import AgentDeclaration
from luml.schemas.agent_message import AgentMessage, MessageConfirmation, MessageOutcome
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession


@pytest.fixture
async def agents(engine: AsyncEngine) -> tuple[AuthAgent, AuthAgent]:
    async with AsyncSession(engine) as session, session.begin():
        organization = OrganizationOrm(name="Queue scenario tests")
        session.add(organization)
        await session.flush()
        paired = datetime.now(UTC)
        first = AgentOrm(
            organization_id=organization.id, api_key_hash="first", paired_at=paired
        )
        second = AgentOrm(
            organization_id=organization.id, api_key_hash="second", paired_at=paired
        )
        session.add_all([first, second])
        await session.flush()
        return AuthAgent(first.id, "first"), AuthAgent(second.id, "second")


@pytest.fixture
def outcomes(monkeypatch: pytest.MonkeyPatch) -> list[MessageOutcome]:
    received: list[MessageOutcome] = []

    async def record(outcome: MessageOutcome) -> None:
        received.append(outcome)

    definitions = dict(agent_messages.registered_message_types())
    for name in ("test", "replaceable", "other"):
        package = "other" if name == "other" else "test"
        definitions[name] = MessageType(
            package, timedelta(days=7), name == "replaceable", record
        )
    monkeypatch.setattr(agent_messages, "registered_message_types", lambda: definitions)
    return received


async def test_poll_returns_all_keys_and_independent_retryable_confirmations(
    engine: AsyncEngine,
    agents: tuple[AuthAgent, AuthAgent],
    outcomes: list[MessageOutcome],
) -> None:
    auth, other = agents
    queue = AgentMessageQueue(engine)
    one = await queue.enqueue(auth.id, "test", {"step": 1}, "A")
    two = await queue.enqueue(auth.id, "test", {"step": 2}, "A")
    three = await queue.enqueue(auth.id, "test", {"step": 3}, "B")
    assert await queue.poll(auth) == [one, two, three]
    assert await queue.poll(auth) == [one, two, three]
    assert await queue.poll(other) == []

    unsupported = MessageConfirmation(status="not supported")
    with pytest.raises(NotFoundError):
        await queue.confirm(other, three.id, unsupported)
    await asyncio.gather(
        queue.confirm(auth, three.id, unsupported),
        queue.confirm(auth, three.id, unsupported),
    )
    assert await queue.poll(auth) == [one, two]
    [outcome] = outcomes
    assert outcome == MessageOutcome(
        **three.model_dump(), agent_id=auth.id, status="not supported", reason=None
    )
    with pytest.raises(ApplicationError, match="already confirmed"):
        await queue.confirm(auth, three.id, MessageConfirmation(status="done"))
    await queue.confirm(auth, one.id, MessageConfirmation(status="done"))
    await queue.confirm(
        auth, two.id, MessageConfirmation(status="failed", reason="disk full")
    )
    assert [o.status for o in outcomes] == ["not supported", "done", "failed"]
    assert outcomes[-1].reason == "disk full"
    assert await queue.poll(auth) == []


async def test_replace_offline_and_withdraw_only_for_own_package_agent_and_key(
    engine: AsyncEngine,
    agents: tuple[AuthAgent, AuthAgent],
    outcomes: list[MessageOutcome],
) -> None:
    auth, other = agents
    queue = AgentMessageQueue(engine)
    for _ in range(3):
        await queue.enqueue(auth.id, "setup changed", {})
    [setup] = await queue.poll(auth)
    assert setup.type == "setup changed"
    a = await queue.enqueue(auth.id, "test", {}, "A")
    b = await queue.enqueue(auth.id, "test", {}, "B")
    other_package = await queue.enqueue(auth.id, "other", {}, "A")
    other_agent = await queue.enqueue(other.id, "test", {}, "A")
    updates = await asyncio.gather(
        *(queue.enqueue(auth.id, "replaceable", {}, "A") for _ in range(3))
    )
    pending = await queue.poll(auth)
    assert pending[:4] == [setup, a, b, other_package]
    [latest] = pending[4:]
    assert latest in updates
    assert {o.id for o in outcomes} == {u.id for u in updates if u != latest}
    await queue.withdraw(auth.id, "test", "A")
    assert await queue.poll(auth) == [setup, b, other_package]
    assert await queue.poll(other) == [other_agent]
    assert {o.id for o in outcomes} == {u.id for u in updates} | {a.id}
    assert {o.status for o in outcomes} == {"not delivered"}


async def test_offline_expiry_and_confirmation_retention(
    engine: AsyncEngine,
    agents: tuple[AuthAgent, AuthAgent],
    outcomes: list[MessageOutcome],
) -> None:
    auth, _ = agents
    queue = AgentMessageQueue(engine)
    expired = await queue.enqueue(auth.id, "test", {"offline": True})
    confirmed = await queue.enqueue(auth.id, "test", {})
    done = MessageConfirmation(status="done")
    await queue.confirm(auth, confirmed.id, done)
    async with AsyncSession(engine) as session, session.begin():
        await session.execute(
            update(AgentMessageOrm)
            .where(AgentMessageOrm.id == expired.id)
            .values(expires_at=datetime.now(UTC) - timedelta(days=1))
        )
    with pytest.raises(NotFoundError):
        await queue.confirm(auth, expired.id, done)
    await queue.maintain()
    assert [(o.id, o.status) for o in outcomes] == [
        (confirmed.id, "done"),
        (expired.id, "not delivered"),
    ]
    async with AsyncSession(engine) as session, session.begin():
        assert await session.get(AgentMessageOrm, expired.id) is None
        row = await session.get(AgentMessageOrm, confirmed.id)
        assert row is not None
        row.confirmed_at = datetime.now(UTC) - timedelta(days=4)
    await queue.maintain()
    async with AsyncSession(engine) as session:
        assert await session.get(AgentMessageOrm, confirmed.id) is None
    assert len(outcomes) == 2


async def test_rotated_keys_and_unpaired_agents_cannot_poll_or_confirm(
    engine: AsyncEngine,
    agents: tuple[AuthAgent, AuthAgent],
    outcomes: list[MessageOutcome],
) -> None:
    auth, other = agents
    queue = AgentMessageQueue(engine)
    message = await queue.enqueue(auth.id, "test", {})
    async with AsyncSession(engine) as session, session.begin():
        await session.execute(
            update(AgentOrm)
            .where(AgentOrm.id == auth.id)
            .values(api_key_hash="rotated", paired_at=None)
        )
    for stale in (auth, AuthAgent(auth.id, other.key_hash)):
        with pytest.raises(AuthError):
            await queue.poll(stale)
        with pytest.raises(AuthError):
            await queue.confirm(stale, message.id, MessageConfirmation(status="done"))
    new = AuthAgent(auth.id, "rotated")
    with pytest.raises(ApplicationError, match="Pair"):
        await queue.poll(new)
    with pytest.raises(ApplicationError, match="Pair"):
        await queue.confirm(new, message.id, MessageConfirmation(status="done"))
    assert not outcomes


@pytest.mark.parametrize("lifecycle", ["retire", "delete_agent", "delete_org"])
async def test_lifecycle_removes_queue_and_reports_only_unconfirmed_messages(
    lifecycle: str,
    engine: AsyncEngine,
    agents: tuple[AuthAgent, AuthAgent],
    outcomes: list[MessageOutcome],
) -> None:
    auth, _ = agents
    queue = AgentMessageQueue(engine)
    pending = await queue.enqueue(auth.id, "test", {})
    done = await queue.enqueue(auth.id, "test", {})
    await queue.confirm(auth, done.id, MessageConfirmation(status="done"))
    async with AsyncSession(engine) as session, session.begin():
        if lifecycle == "retire":
            await session.execute(
                update(AgentOrm)
                .where(AgentOrm.id == auth.id)
                .values(retired_at=datetime.now(UTC))
            )
        elif lifecycle == "delete_agent":
            await session.execute(delete(AgentOrm).where(AgentOrm.id == auth.id))
        else:
            await session.execute(delete(OrganizationOrm))
    async with AsyncSession(engine) as session:
        assert list(await session.scalars(select(AgentMessageOrm.id))) == []
    with pytest.raises(NotFoundError):
        await queue.enqueue(auth.id, "test", {})
    with pytest.raises(AuthError):
        await queue.poll(auth)
    await asyncio.gather(queue.maintain(), queue.maintain())
    assert [(o.id, o.status) for o in outcomes] == [
        (done.id, "done"),
        (pending.id, "not delivered"),
    ]


async def test_callback_failure_survives_queue_restart_and_confirmed_record_deletion(
    engine: AsyncEngine,
    agents: tuple[AuthAgent, AuthAgent],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    auth, _ = agents
    attempts: list[MessageOutcome] = []

    async def receive(outcome: MessageOutcome) -> None:
        attempts.append(outcome)
        if len(attempts) == 1:
            raise OSError("Temporary failure")

    definition = MessageType("test", timedelta(days=1), False, receive)
    monkeypatch.setattr(
        agent_messages, "registered_message_types", lambda: {"test": definition}
    )
    queue = AgentMessageQueue(engine)
    message = await queue.enqueue(auth.id, "test", {})
    await queue.confirm(auth, message.id, MessageConfirmation(status="done"))
    async with AsyncSession(engine) as session, session.begin():
        await session.execute(delete(AgentOrm).where(AgentOrm.id == auth.id))
    assert len(attempts) == 1
    await AgentMessageQueue(engine).maintain()
    assert len(attempts) == 2
    assert attempts[0] == attempts[1]
    async with AsyncSession(engine) as session:
        assert await session.get(AgentMessageOutcomeOrm, message.id) is None


async def test_stalled_callback_allows_later_offline_expiry_and_can_retry(
    engine: AsyncEngine,
    agents: tuple[AuthAgent, AuthAgent],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first, other = agents
    stalled = asyncio.Event()
    received: list[MessageOutcome] = []

    async def receive(outcome: MessageOutcome) -> None:
        if outcome.agent_id == first.id:
            await stalled.wait()
        received.append(outcome)

    definition = MessageType("test", timedelta(days=1), False, receive)
    monkeypatch.setattr(
        agent_messages, "registered_message_types", lambda: {"test": definition}
    )
    monkeypatch.setattr(agent_messages, "OUTCOME_TIMEOUT_SECONDS", 0)
    queue = AgentMessageQueue(engine)
    for agent in (first, other):
        message = await queue.enqueue(agent.id, "test", {})
        async with AsyncSession(engine) as session, session.begin():
            await session.execute(
                update(AgentMessageOrm)
                .where(AgentMessageOrm.id == message.id)
                .values(expires_at=datetime.now(UTC) - timedelta(days=1))
            )
        await asyncio.wait_for(queue.maintain(), timeout=2)

    assert [(o.agent_id, o.status) for o in received] == [(other.id, "not delivered")]
    stalled.set()
    await queue.maintain()
    assert [(o.agent_id, o.status) for o in received[1:]] == [
        (first.id, "not delivered")
    ]


async def test_transactional_outcome_rolls_back_partial_changes_before_retry(
    engine: AsyncEngine,
    agents: tuple[AuthAgent, AuthAgent],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agent, _ = agents
    failing = True

    async def receive(session: AsyncSession, outcome: MessageOutcome) -> None:
        await session.execute(
            update(AgentOrm)
            .where(AgentOrm.id == outcome.agent_id)
            .values(name="Updated")
        )
        if failing:
            raise RuntimeError("Interrupted")

    definition = MessageType(
        "test", timedelta(days=1), False, TransactionalOutcome(receive)
    )
    monkeypatch.setattr(
        agent_messages, "registered_message_types", lambda: {"test": definition}
    )
    queue = AgentMessageQueue(engine)
    message = await queue.enqueue(agent.id, "test", {})
    await queue.confirm(agent, message.id, MessageConfirmation(status="done"))
    async with AsyncSession(engine) as session:
        assert (
            await session.scalar(select(AgentOrm.name).where(AgentOrm.id == agent.id))
            == "Agent"
        )
        assert await session.get(AgentMessageOutcomeOrm, message.id) is not None
    failing = False
    await queue.maintain()
    async with AsyncSession(engine) as session:
        assert (
            await session.scalar(select(AgentOrm.name).where(AgentOrm.id == agent.id))
            == "Updated"
        )
        assert await session.get(AgentMessageOutcomeOrm, message.id) is None


class Clock:
    current = datetime.now(UTC)

    @classmethod
    def now(cls, tz: tzinfo | None = None) -> datetime:
        return cls.current

    @classmethod
    def advance(cls, delta: timedelta) -> None:
        cls.current += delta


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> type[Clock]:
    monkeypatch.setattr(Clock, "current", datetime.now(UTC))
    monkeypatch.setattr(agent_messages, "datetime", Clock)
    return Clock


@pytest.mark.parametrize(
    "kind", ["setup changed", "update", "memory backup", "memory restore"]
)
@pytest.mark.parametrize("maintenance", [False, True])
async def test_queued_operation_counts_only_online_time(
    engine: AsyncEngine,
    agents: tuple[AuthAgent, AuthAgent],
    clock: type[Clock],
    kind: str,
    maintenance: bool,
) -> None:
    auth, _ = agents
    queue = AgentMessageQueue(engine)
    await queue.poll(auth)
    early = await queue.enqueue(auth.id, kind, {}, key="early")
    clock.advance(timedelta(days=2))
    late = await queue.enqueue(auth.id, kind, {})
    clock.advance(timedelta(days=2))
    if maintenance:
        await queue.maintain()
    assert await queue.poll(auth) == [early, late]


@pytest.mark.parametrize(
    "kind", ["setup changed", "update", "memory backup", "memory restore"]
)
async def test_operation_uses_remaining_online_time_across_two_outages(
    engine: AsyncEngine,
    agents: tuple[AuthAgent, AuthAgent],
    clock: type[Clock],
    monkeypatch: pytest.MonkeyPatch,
    kind: str,
) -> None:
    auth, _ = agents
    queue = AgentMessageQueue(engine)
    await queue.poll(auth)
    early = await queue.enqueue(auth.id, kind, {}, key="early")
    # The first operation has two online minutes of its day left after the window.
    async with AsyncSession(engine) as session, session.begin():
        await session.execute(
            update(AgentMessageOrm)
            .where(AgentMessageOrm.id == early.id)
            .values(expires_at=clock.now() + ONLINE_WINDOW + timedelta(minutes=2))
        )
    clock.advance(timedelta(days=2))
    late = await queue.enqueue(auth.id, kind, {})
    monkeypatch.setattr("luml.repositories.agents.datetime", clock)
    await AgentRepository(engine).pair(
        auth.key_hash,
        AgentDeclaration(harness="test", llm=None, client_version="1", capabilities={}),
    )
    await queue.maintain()
    async with AsyncSession(engine) as session:
        assert await session.get(AgentMessageOrm, early.id)
    clock.advance(timedelta(days=2))
    await queue.maintain()
    assert await queue.poll(auth) == [late]


async def test_handed_out_message_waits_for_its_confirmation_while_agent_polls(
    engine: AsyncEngine,
    agents: tuple[AuthAgent, AuthAgent],
    outcomes: list[MessageOutcome],
    clock: type[Clock],
) -> None:
    auth, _ = agents
    queue = AgentMessageQueue(engine)
    message = await queue.enqueue(auth.id, "test", {})
    for _ in range(3):
        assert await queue.poll(auth) == [message]
        clock.advance(timedelta(days=6))
        await queue.maintain()
    assert not outcomes
    failure = MessageConfirmation(status="failed", reason="disk full")
    await queue.confirm(auth, message.id, failure)
    assert [(o.id, o.status, o.reason) for o in outcomes] == [
        (message.id, "failed", "disk full")
    ]


async def test_retained_messages_survive_offline_and_probe_only_prior_deliveries(
    engine: AsyncEngine,
    agents: tuple[AuthAgent, AuthAgent],
    outcomes: list[MessageOutcome],
    clock: type[Clock],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def probe(message: AgentMessage, _agent: AgentOrm) -> AgentMessage:
        return message.model_copy(update={"content": {"action": "probe"}})

    definitions = dict(agent_messages.registered_message_types())
    definitions["work"] = replace(
        definitions["test"], retain_until_confirmed=True, on_reconnect=probe
    )
    monkeypatch.setattr(agent_messages, "registered_message_types", lambda: definitions)
    auth, _ = agents
    queue = AgentMessageQueue(engine)
    running = await queue.enqueue(auth.id, "work", {"action": "start"})
    assert await queue.poll(auth) == [running]
    waiting = await queue.enqueue(auth.id, "work", {"action": "start"})
    settled = await queue.enqueue(auth.id, "work", {})
    running_probe = running.model_copy(update={"content": {"action": "probe"}})
    waiting_probe = waiting.model_copy(update={"content": {"action": "probe"}})
    clock.advance(timedelta(days=8))
    await queue.maintain()
    done = MessageConfirmation(status="done")
    await queue.confirm(auth, settled.id, done)
    await queue.maintain()
    await queue.confirm(auth, settled.id, done)
    assert await queue.poll(auth) == [running_probe, waiting]
    clock.advance(timedelta(minutes=1))
    assert await queue.poll(auth) == [running_probe, waiting]
    monkeypatch.setattr("luml.repositories.agents.datetime", clock)
    clock.advance(timedelta(seconds=1))
    await AgentRepository(engine).pair(
        auth.key_hash,
        AgentDeclaration(harness="test", llm=None, client_version="1", capabilities={}),
    )
    assert await queue.poll(auth) == [running_probe, waiting_probe]
    clock.advance(timedelta(days=8))
    assert await queue.poll(auth) == [running_probe, waiting_probe]
    for item in (running, waiting):
        await queue.confirm(auth, item.id, done)
    assert [o.status for o in outcomes] == ["done"] * 3
    assert not await queue.poll(auth)
    clock.advance(timedelta(days=8))
    await queue.maintain()
    async with AsyncSession(engine) as session:
        assert not (await session.scalars(select(AgentMessageOrm.id))).all()


@pytest.mark.parametrize("cleanup", ["maintain", "poll"])
async def test_message_handed_out_to_an_agent_that_stopped_polling_fails(
    cleanup: str,
    engine: AsyncEngine,
    agents: tuple[AuthAgent, AuthAgent],
    outcomes: list[MessageOutcome],
    clock: type[Clock],
) -> None:
    auth, _ = agents
    queue = AgentMessageQueue(engine)
    handed_out = await queue.enqueue(auth.id, "test", {})
    assert await queue.poll(auth) == [handed_out]
    clock.advance(timedelta(days=6))
    waiting = await queue.enqueue(auth.id, "test", {})
    clock.advance(timedelta(days=2))
    if cleanup == "maintain":
        await queue.maintain()
    else:
        assert await queue.poll(auth) == [waiting]
    assert [(o.id, o.status, o.reason) for o in outcomes] == [
        (handed_out.id, "failed", STOPPED_RESPONDING)
    ]
    with pytest.raises(NotFoundError):
        await queue.confirm(auth, handed_out.id, MessageConfirmation(status="done"))


async def test_newer_message_does_not_replace_a_handed_out_one(
    engine: AsyncEngine,
    agents: tuple[AuthAgent, AuthAgent],
    outcomes: list[MessageOutcome],
) -> None:
    auth, _ = agents
    queue = AgentMessageQueue(engine)
    running = await queue.enqueue(auth.id, "replaceable", {"step": 1}, "A")
    assert await queue.poll(auth) == [running]
    replaced = await queue.enqueue(auth.id, "replaceable", {"step": 2}, "A")
    latest = await queue.enqueue(auth.id, "replaceable", {"step": 3}, "A")
    assert await queue.poll(auth) == [running, latest]
    assert [(o.id, o.status) for o in outcomes] == [(replaced.id, "not delivered")]
    await queue.confirm(auth, running.id, MessageConfirmation(status="done"))
    assert [(o.id, o.status) for o in outcomes[1:]] == [(running.id, "done")]


@pytest.mark.parametrize("registered", [None, "renamed"])
async def test_outcome_of_an_unregistered_type_is_dropped_once(
    registered: str | None,
    engine: AsyncEngine,
    agents: tuple[AuthAgent, AuthAgent],
    outcomes: list[MessageOutcome],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    auth, _ = agents
    queue = AgentMessageQueue(engine)
    message = await queue.enqueue(auth.id, "test", {})
    definitions = dict(agent_messages.registered_message_types())
    if registered is None:
        del definitions["test"]
    else:
        definitions["test"] = replace(definitions["test"], package=registered)
    monkeypatch.setattr(agent_messages, "registered_message_types", lambda: definitions)
    with caplog.at_level(logging.WARNING, logger=agent_messages.__name__):
        await queue.confirm(auth, message.id, MessageConfirmation(status="done"))
        await queue.maintain()
        await queue.maintain()
    assert not outcomes
    assert [r.levelno for r in caplog.records] == [logging.WARNING]
    assert caplog.records[0].exc_info is None
    async with AsyncSession(engine) as session:
        assert await session.get(AgentMessageOutcomeOrm, message.id) is None


async def test_claim_and_settle_need_no_key_and_wake_through_the_transport(
    engine: AsyncEngine,
    agents: tuple[AuthAgent, AuthAgent],
    outcomes: list[MessageOutcome],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    auth, _ = agents
    async with AsyncSession(engine) as session, session.begin():
        await session.execute(
            update(AgentOrm)
            .where(AgentOrm.id == auth.id)
            .values(transport="sandbox", api_key_hash=None, paired_at=None)
        )
    woken: list[AgentTarget] = []

    async def wake(target: AgentTarget) -> None:
        woken.append(target)

    monkeypatch.setattr(agent_transports, "wake", wake)
    queue = AgentMessageQueue(engine)
    first = await queue.enqueue(auth.id, "test", {"step": 1})
    second = await queue.enqueue(auth.id, "test", {"step": 2})
    assert woken == [AgentTarget(auth.id, "sandbox")] * 2
    assert await queue.claim(auth.id, limit=1) == [first]
    assert await queue.claim(auth.id) == [first, second]
    done = MessageConfirmation(status="done")
    await queue.settle(auth.id, first.id, done)
    await queue.settle(auth.id, first.id, done)
    with pytest.raises(ApplicationError, match="already confirmed"):
        await queue.settle(
            auth.id, first.id, MessageConfirmation(status="not supported")
        )
    assert [o.id for o in outcomes] == [first.id]
    assert await queue.claim(auth.id) == [second]


async def test_prisma_client_poll_and_confirm_refuse_other_transports(
    engine: AsyncEngine, agents: tuple[AuthAgent, AuthAgent]
) -> None:
    auth, _ = agents
    queue = AgentMessageQueue(engine)
    message = await queue.enqueue(auth.id, "setup changed", {})
    async with AsyncSession(engine) as session, session.begin():
        await session.execute(
            update(AgentOrm).where(AgentOrm.id == auth.id).values(transport="sandbox")
        )
    with pytest.raises(ApplicationError, match="Prisma client"):
        await queue.poll(auth)
    with pytest.raises(ApplicationError, match="Prisma client"):
        await queue.confirm(auth, message.id, MessageConfirmation(status="done"))


async def test_claim_and_settle_refuse_unknown_and_retired_agents(
    engine: AsyncEngine,
    agents: tuple[AuthAgent, AuthAgent],
    outcomes: list[MessageOutcome],
) -> None:
    auth, other = agents
    queue = AgentMessageQueue(engine)
    message = await queue.enqueue(auth.id, "test", {})
    with pytest.raises(NotFoundError):
        await queue.settle(other.id, message.id, MessageConfirmation(status="done"))
    async with AsyncSession(engine) as session, session.begin():
        await session.execute(
            update(AgentOrm)
            .where(AgentOrm.id == auth.id)
            .values(retired_at=datetime.now(UTC))
        )
    with pytest.raises(NotFoundError):
        await queue.claim(auth.id)
    with pytest.raises(NotFoundError):
        await queue.settle(auth.id, message.id, MessageConfirmation(status="done"))
    assert not outcomes
