import logging
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from importlib.metadata import EntryPoint
from unittest.mock import AsyncMock
from uuid import UUID, uuid7

import pytest
from luml.infra import agent_gateway, agent_transports
from luml.infra.agent_transports import (
    ONLINE_WINDOW,
    PRISMA_CLIENT,
    AgentTarget,
    AgentTransport,
    PrismaClientTransport,
    TransportStatus,
)
from luml.models import AgentOrm


class SandboxTransport(AgentTransport):
    def __init__(self) -> None:
        self.woken: list[AgentTarget] = []
        self.released: list[AgentTarget] = []

    def status(self, agent: AgentOrm) -> TransportStatus:
        return "online"

    async def present(self, agent_ids: list[UUID]) -> set[UUID]:
        return set(agent_ids)

    async def wake(self, target: AgentTarget) -> None:
        self.woken.append(target)

    async def release(self, target: AgentTarget) -> None:
        self.released.append(target)


sandbox = SandboxTransport()


def _load(
    monkeypatch: pytest.MonkeyPatch, exports: list[tuple[str, str]]
) -> Mapping[str, AgentTransport]:
    def entries(group: str) -> list[EntryPoint]:
        assert group == "luml.agent_transports"
        return [EntryPoint(name=n, value=v, group=group) for n, v in exports]

    monkeypatch.setattr(agent_transports, "entry_points", entries)
    return agent_transports.registered_transports.__wrapped__()


@pytest.fixture
def installed(monkeypatch: pytest.MonkeyPatch) -> SandboxTransport:
    transports = _load(monkeypatch, [("sandbox", f"{__name__}:sandbox")])
    monkeypatch.setattr(agent_transports, "registered_transports", lambda: transports)
    sandbox.woken.clear()
    sandbox.released.clear()
    return sandbox


def _agent(transport: str = PRISMA_CLIENT, /, **values: object) -> AgentOrm:
    return AgentOrm(id=uuid7(), transport=transport, **values)


def test_prisma_client_is_built_in_and_packages_register_more(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    transports = _load(monkeypatch, [("sandbox", f"{__name__}:sandbox")])
    assert isinstance(transports[PRISMA_CLIENT], PrismaClientTransport)
    assert transports["sandbox"] is sandbox


def test_offline_observations_on_another_transport_accumulate_once() -> None:
    start = datetime(2026, 12, 1, tzinfo=UTC)
    agent = _agent("sandbox", offline_time=timedelta())
    agent.observe_availability(start, online=False)
    agent.observe_availability(start + timedelta(hours=8), online=False)
    assert agent.offline_time_at(start + timedelta(days=1)) == timedelta(days=1)
    returned = start + timedelta(days=2)
    agent.observe_availability(returned, online=True)
    agent.observe_availability(returned + timedelta(minutes=10), online=True)
    assert agent.reconnected_at == returned
    assert agent.offline_time == timedelta(days=2)


def test_broken_transports_are_skipped(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    exports = [
        (PRISMA_CLIENT, f"{__name__}:sandbox"),
        ("invalid", f"{__name__}:SandboxTransport"),
        ("missing", "tests.missing_package:transport"),
        ("sandbox", f"{__name__}:sandbox"),
    ]
    with caplog.at_level(logging.ERROR, logger=agent_transports.__name__):
        transports = _load(monkeypatch, exports)
    assert transports.keys() == {PRISMA_CLIENT, "sandbox"}
    assert isinstance(transports[PRISMA_CLIENT], PrismaClientTransport)
    skipped = [record.args for record in caplog.records]
    assert skipped == [(PRISMA_CLIENT,), ("invalid",), ("missing",)]


@pytest.mark.parametrize(
    ("ages", "expected"),
    [
        ({}, "not_paired"),
        ({"paired_at": timedelta()}, "offline"),
        ({"paired_at": timedelta(), "last_seen_at": timedelta()}, "online"),
        (
            {
                "paired_at": ONLINE_WINDOW + timedelta(minutes=3),
                "last_seen_at": ONLINE_WINDOW + timedelta(minutes=1),
            },
            "offline",
        ),
        ({"retired_at": timedelta()}, "retired"),
    ],
)
def test_prisma_client_status_keeps_the_last_seen_rule(
    ages: dict[str, timedelta], expected: str
) -> None:
    now = datetime.now(UTC)
    values = {name: now - age for name, age in ages.items()}
    assert _agent(PRISMA_CLIENT, **values).status == expected


async def test_unknown_transport_is_unavailable_and_never_reached(
    monkeypatch: pytest.MonkeyPatch, installed: SandboxTransport
) -> None:
    gateway = AsyncMock()
    for name in ("wake_agent", "disconnect_agent", "connected_agents"):
        monkeypatch.setattr(agent_gateway, name, gateway)
    agent = _agent("uninstalled", paired_at=datetime.now(UTC), api_key_hash="key")
    assert agent.status == "offline"
    assert not agent_transports.available(agent)
    assert not await agent_transports.reachable(agent)
    await agent_transports.wake(AgentTarget.of(agent))
    await agent_transports.release(AgentTarget.of(agent))
    gateway.assert_not_awaited()
    assert not installed.woken
    assert not installed.released


async def test_calls_route_to_the_agent_transport(
    monkeypatch: pytest.MonkeyPatch, installed: SandboxTransport
) -> None:
    connected = AsyncMock(return_value=set())
    monkeypatch.setattr(agent_gateway, "connected_agents", connected)
    agent = _agent("sandbox")
    prisma = _agent(paired_at=datetime.now(UTC))
    assert agent.status == "online"
    assert agent_transports.available(agent)
    target = AgentTarget.of(agent)
    await agent_transports.wake(target)
    await agent_transports.release(target)
    assert installed.woken == installed.released == [target]
    found = await agent_transports.present(
        [(agent.id, "sandbox"), (prisma.id, PRISMA_CLIENT), (uuid7(), "other")]
    )
    assert found == {agent.id}
    connected.assert_awaited_once_with([prisma.id])


async def test_failing_transport_is_logged_not_raised(
    monkeypatch: pytest.MonkeyPatch,
    installed: SandboxTransport,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(installed, "wake", AsyncMock(side_effect=RuntimeError))
    monkeypatch.setattr(installed, "present", AsyncMock(side_effect=RuntimeError))
    with caplog.at_level(logging.ERROR, logger=agent_transports.__name__):
        await agent_transports.wake(AgentTarget(uuid7(), "sandbox"))
        assert await agent_transports.present([(uuid7(), "sandbox")]) == set()
    assert len(caplog.records) == 2


@pytest.mark.parametrize(
    ("paired", "key_hash"), [(True, "key"), (False, "key"), (True, None)]
)
async def test_prisma_client_wakes_only_a_paired_agent_with_a_key(
    monkeypatch: pytest.MonkeyPatch, paired: bool, key_hash: str | None
) -> None:
    wake = AsyncMock()
    monkeypatch.setattr(agent_gateway, "wake_agent", wake)
    target = AgentTarget(uuid7(), PRISMA_CLIENT, key_hash, paired)
    await agent_transports.wake(target)
    if paired and key_hash:
        wake.assert_awaited_once_with(target.id, key_hash)
    else:
        wake.assert_not_awaited()
