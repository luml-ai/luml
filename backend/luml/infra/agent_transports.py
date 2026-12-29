"""How the platform reaches an agent: its transport.

The agent message queue holds what the platform sends to an agent. A transport
takes those entries to the agent and brings its reports back. Packages register
more transports with the ``luml.agent_transports`` entry point group; an agent
whose transport is not installed counts as offline and is never woken.
"""

import logging
from abc import ABC, abstractmethod
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cache
from importlib.metadata import entry_points
from typing import TYPE_CHECKING, Literal, Self
from uuid import UUID

from luml.infra import agent_gateway

if TYPE_CHECKING:
    from luml.models import AgentOrm

logger = logging.getLogger(__name__)

PRISMA_CLIENT = "prisma_client"
ONLINE_WINDOW = timedelta(minutes=15)

type TransportStatus = Literal["not_paired", "online", "offline"]


@dataclass(frozen=True)
class AgentTarget:
    """What a transport needs to reach an agent after the reading transaction."""

    id: UUID
    transport: str
    key_hash: str | None = None
    paired: bool = False

    @classmethod
    def of(cls, agent: AgentOrm) -> Self:
        return cls(
            agent.id, agent.transport, agent.api_key_hash, agent.paired_at is not None
        )


class AgentTransport(ABC):
    @abstractmethod
    def status(self, agent: AgentOrm) -> TransportStatus:
        """Status of an active agent from its stored state, without I/O."""

    @abstractmethod
    async def present(self, agent_ids: list[UUID]) -> set[UUID]:
        """The agents among `agent_ids` reachable right now."""

    @abstractmethod
    async def wake(self, target: AgentTarget) -> None:
        """Called after commit when the agent's queue has entries."""

    @abstractmethod
    async def release(self, target: AgentTarget) -> None:
        """Drop connections after retire, delete or re-pair.

        A target without `key_hash` releases every connection of the agent.
        """


class PrismaClientTransport(AgentTransport):
    """The Prisma client polls over HTTP and keeps a gateway WebSocket for wakes."""

    def status(self, agent: AgentOrm) -> TransportStatus:
        if agent.paired_at is None:
            return "not_paired"
        last_seen = agent.last_seen_at
        if last_seen and datetime.now(UTC) - last_seen < ONLINE_WINDOW:
            return "online"
        return "offline"

    async def present(self, agent_ids: list[UUID] | dict[UUID, str]) -> set[UUID]:
        return await agent_gateway.connected_agents(agent_ids)

    async def wake(self, target: AgentTarget) -> None:
        if target.paired and target.key_hash is not None:
            await agent_gateway.wake_agent(target.id, target.key_hash)

    async def release(self, target: AgentTarget) -> None:
        await agent_gateway.disconnect_agent(target.id, target.key_hash)


@cache
def registered_transports() -> Mapping[str, AgentTransport]:
    """Load AgentTransport objects from the luml.agent_transports entry points."""
    transports: dict[str, AgentTransport] = {PRISMA_CLIENT: PrismaClientTransport()}
    for entry in entry_points(group="luml.agent_transports"):
        try:
            if not entry.name.strip() or entry.name in transports:
                raise ValueError("invalid or duplicate name")
            transport = entry.load()
            if not isinstance(transport, AgentTransport):
                raise TypeError("not an AgentTransport")
        except Exception:
            logger.exception("Skipped agent transport %r", entry.name)
            continue
        transports[entry.name] = transport
    return transports


def transport_for(name: str) -> AgentTransport | None:
    return registered_transports().get(name)


def agent_status(agent: AgentOrm) -> TransportStatus:
    transport = transport_for(agent.transport)
    return transport.status(agent) if transport else "offline"


def available(agent: AgentOrm) -> bool:
    return agent.retired_at is None and agent_status(agent) == "online"


async def present(
    agents: Iterable[tuple[UUID, str]],
    *,
    pairings: Mapping[UUID, str | None] | None = None,
) -> set[UUID]:
    by_transport: defaultdict[str, list[UUID]] = defaultdict(list)
    for agent_id, name in agents:
        by_transport[name].append(agent_id)
    found: set[UUID] = set()
    for name, agent_ids in by_transport.items():
        if transport := transport_for(name):
            try:
                if (
                    isinstance(transport, PrismaClientTransport)
                    and pairings is not None
                ):
                    paired = {i: p for i in agent_ids if (p := pairings.get(i))}
                    found |= await transport.present(paired) & set(paired)
                else:
                    found |= await transport.present(agent_ids) & set(agent_ids)
            except Exception:
                logger.exception("Agent transport %r failed to report presence", name)
    return found


async def reachable(agent: AgentOrm) -> bool:
    if agent.retired_at is not None:
        return False
    return available(agent) or bool(
        await present(
            [(agent.id, agent.transport)], pairings={agent.id: agent.gateway_pairing}
        )
    )


async def wake(target: AgentTarget) -> None:
    if transport := transport_for(target.transport):
        try:
            await transport.wake(target)
        except Exception:
            logger.exception("Agent transport %r failed to wake", target.transport)


async def release(target: AgentTarget) -> None:
    if transport := transport_for(target.transport):
        try:
            await transport.release(target)
        except Exception:
            logger.exception("Agent transport %r failed to release", target.transport)
