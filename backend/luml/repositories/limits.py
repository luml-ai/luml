import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from functools import cache
from importlib.metadata import entry_points
from uuid import UUID

from sqlalchemy import Select, SQLColumnExpression, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from luml.infra.exceptions import (
    ApplicationError,
    NotFoundError,
    OrganizationLimitReachedError,
)
from luml.models import (
    AgentOrm,
    ArtifactOrm,
    BeltOrm,
    ChartedChunkOrm,
    CollectionOrm,
    LiveSessionOrm,
    OrbitOrm,
    OrganizationInviteOrm,
    OrganizationMemberOrm,
    OrganizationOrm,
    RelayOrm,
    SatelliteOrm,
    TrackArtifactOrm,
    TrackOrm,
    UserOrm,
)
from luml.models.live_session import live_session_unended
from luml.schemas.organization import OrganizationLimitUsage

logger = logging.getLogger(__name__)


class OrganizationResource(StrEnum):
    ARTIFACTS = "artifacts"
    ORBITS = "orbits"
    SATELLITES = "satellites"
    MEMBERS = "members"
    MANAGED_RELAY_SESSIONS = "managed_relay_sessions"
    OWN_RELAY_SESSIONS = "own_relay_sessions"


BELTS_LIMIT = "belts"
# Ten times the default artifacts limit: a belt is a building block, not a file.
BELTS_LIMIT_DEFAULT = 500

type UsageCounter = Callable[[AsyncSession, UUID], Awaitable[int]]


@dataclass(frozen=True)
class RegisteredLimit:
    label: str
    default: int
    count_used: UsageCounter

    def __post_init__(self) -> None:
        if not self.label.strip() or type(self.default) is not int or self.default < 0:
            raise ValueError("A limit requires a label and nonnegative integer default")

    async def usage(
        self,
        name: str,
        session: AsyncSession,
        organization_id: UUID,
        overrides: dict[str, int],
    ) -> OrganizationLimitUsage:
        try:
            async with session.begin_nested():
                used = await self.count_used(session, organization_id)
            if type(used) is not int or used < 0:
                raise TypeError(f"Usage must be a nonnegative integer, not {used!r}")
        except Exception:
            logger.exception("Could not count usage of organization limit %r", name)
            used = None
        return OrganizationLimitUsage(
            name=name,
            label=self.label,
            used=used,
            limit=overrides.get(name, self.default),
        )


@cache
def registered_limits() -> Mapping[str, RegisteredLimit]:
    """Load RegisteredLimit objects from the luml.organization_limits entry points."""
    definitions = {
        "agents": RegisteredLimit("agents limit per organization", 1, _count_agents),
        BELTS_LIMIT: RegisteredLimit(
            "belts limit per organization", BELTS_LIMIT_DEFAULT, _count_belts
        ),
    }
    for entry in entry_points(group="luml.organization_limits"):
        try:
            if (
                not entry.name.strip()
                or entry.name in definitions
                or entry.name in OrganizationResource
            ):
                raise ValueError("invalid or duplicate name")
            definition = entry.load()
            if not isinstance(definition, RegisteredLimit):
                raise TypeError("not a RegisteredLimit")
        except Exception:
            logger.exception("Skipped organization limit %r", entry.name)
            continue
        definitions[entry.name] = definition
    return definitions


async def registered_limit_usage(
    session: AsyncSession, organization: OrganizationOrm
) -> list[OrganizationLimitUsage]:
    return [
        await definition.usage(
            name, session, organization.id, organization.registered_limit_overrides
        )
        for name, definition in registered_limits().items()
    ]


async def reserve_registered_organization_slot(
    session: AsyncSession, organization_id: UUID, name: str, *, count: int = 1
) -> None:
    """Reserve the whole batch under the organization lock until commit."""
    if type(count) is not int or count < 1:
        raise ValueError("Reserve a positive number of slots")
    definition = registered_limits()[name]
    overrides = await session.scalar(
        select(OrganizationOrm.registered_limit_overrides)
        .where(OrganizationOrm.id == organization_id)
        .with_for_update()
    )
    if overrides is None:
        raise NotFoundError("Organization not found")
    usage = await definition.usage(name, session, organization_id, overrides)
    if usage.used is None:
        raise ApplicationError(f"Could not check the limit: {usage.label}", 503)
    if usage.used + count > usage.limit:
        raise OrganizationLimitReachedError(
            f"Organization limit reached: {usage.label}"
        )


async def _count_agents(session: AsyncSession, organization_id: UUID) -> int:
    result = await session.execute(
        select(func.count(AgentOrm.id)).where(
            AgentOrm.organization_id == organization_id, AgentOrm.retired_at.is_(None)
        )
    )
    return result.scalar_one()


async def _count_belts(session: AsyncSession, organization_id: UUID) -> int:
    result = await session.execute(
        select(func.count(BeltOrm.id.distinct()) + func.count(ChartedChunkOrm.name))
        .select_from(BeltOrm)
        .join(OrbitOrm, BeltOrm.orbit_id == OrbitOrm.id)
        .outerjoin(ChartedChunkOrm, ChartedChunkOrm.belt_id == BeltOrm.id)
        .where(OrbitOrm.organization_id == organization_id)
    )
    return result.scalar_one()


MEMBERSHIP_LIMIT_MESSAGE = (
    "You’ve reached the limit of organizations you can join or create"
)

INVITE_LIMIT_MESSAGE = (
    "The organization has no free member slots. "
    "Cancel pending invites or upgrade to invite more people."
)

_LIMIT_MESSAGES = {
    OrganizationResource.ARTIFACTS: "Organization reached maximum number of artifacts",
    OrganizationResource.ORBITS: "Organization reached maximum number of orbits",
    OrganizationResource.SATELLITES: (
        "Organization reached maximum number of satellites"
    ),
    OrganizationResource.MEMBERS: "Organization reached maximum number of users",
    OrganizationResource.MANAGED_RELAY_SESSIONS: (
        "Organization reached maximum number of sessions on managed relays"
    ),
    OrganizationResource.OWN_RELAY_SESSIONS: (
        "Organization reached maximum number of sessions on its own relays"
    ),
}


def _relay_sessions_usage_query(
    organization_id: UUID | SQLColumnExpression[UUID],
    managed: bool,
    excluded_session_id: str | None,
) -> Select[tuple[int]]:
    relay_owner = RelayOrm.organization_id
    query = (
        select(func.count(LiveSessionOrm.id))
        .join(OrbitOrm, LiveSessionOrm.orbit_id == OrbitOrm.id)
        .join(RelayOrm, LiveSessionOrm.relay_id == RelayOrm.id)
        .where(
            OrbitOrm.organization_id == organization_id,
            relay_owner.is_(None) if managed else relay_owner.is_not(None),
            live_session_unended(datetime.now(UTC)),
        )
    )
    if excluded_session_id is not None:
        query = query.where(LiveSessionOrm.id != excluded_session_id)
    return query


def organization_usage_query(
    resource: OrganizationResource,
    organization_id: UUID | SQLColumnExpression[UUID],
    excluded_session_id: str | None = None,
    include_pending_invites: bool = False,
) -> Select[tuple[int]]:
    if resource is OrganizationResource.ARTIFACTS:
        in_orbits = (
            select(func.count(ArtifactOrm.id))
            .join(CollectionOrm, ArtifactOrm.collection_id == CollectionOrm.id)
            .join(OrbitOrm, CollectionOrm.orbit_id == OrbitOrm.id)
            .where(OrbitOrm.organization_id == organization_id)
            .correlate(OrganizationOrm)
        )
        in_skills = (
            select(func.count(TrackArtifactOrm.id))
            .join(TrackOrm, TrackArtifactOrm.track_id == TrackOrm.id)
            .where(TrackOrm.organization_id == organization_id)
            .correlate(OrganizationOrm)
        )
        in_own_skills = (
            select(func.count(TrackArtifactOrm.id))
            .join(TrackOrm, TrackArtifactOrm.track_id == TrackOrm.id)
            .join(AgentOrm, TrackOrm.agent_id == AgentOrm.id)
            .where(AgentOrm.organization_id == organization_id)
            .correlate(OrganizationOrm)
        )
        return select(
            in_orbits.correlate(OrganizationOrm).scalar_subquery()
            + in_skills.correlate(OrganizationOrm).scalar_subquery()
            + in_own_skills.correlate(OrganizationOrm).scalar_subquery()
        )
    if resource is OrganizationResource.ORBITS:
        return select(func.count(OrbitOrm.id)).where(
            OrbitOrm.organization_id == organization_id
        )
    if resource is OrganizationResource.MANAGED_RELAY_SESSIONS:
        return _relay_sessions_usage_query(
            organization_id, managed=True, excluded_session_id=excluded_session_id
        )
    if resource is OrganizationResource.OWN_RELAY_SESSIONS:
        return _relay_sessions_usage_query(
            organization_id, managed=False, excluded_session_id=excluded_session_id
        )
    if resource is OrganizationResource.SATELLITES:
        return (
            select(func.count(SatelliteOrm.id))
            .join(OrbitOrm, SatelliteOrm.orbit_id == OrbitOrm.id)
            .where(OrbitOrm.organization_id == organization_id)
        )
    members = select(func.count(OrganizationMemberOrm.id)).where(
        OrganizationMemberOrm.organization_id == organization_id
    )
    if include_pending_invites:
        invites = select(func.count(OrganizationInviteOrm.id)).where(
            OrganizationInviteOrm.organization_id == organization_id,
            ~OrganizationInviteOrm.expired(datetime.now(UTC)),
        )
        return select(members.scalar_subquery() + invites.scalar_subquery())
    return members


async def reserve_organization_slot(
    session: AsyncSession,
    organization_id: UUID,
    resource: OrganizationResource,
    lock: bool = True,
    excluded_session_id: str | None = None,
    include_pending_invites: bool = False,
) -> None:
    """Refuse when the organization has used up its limit for the resource.

    With `lock`, the organization row stays locked until the caller's
    transaction ends, so concurrent inserts are counted one after another.
    `excluded_session_id` names a live session counted as free because the
    new one replaces it.
    """
    limit_column = getattr(OrganizationOrm, f"{resource.value}_limit")
    query = select(limit_column).where(OrganizationOrm.id == organization_id)
    limit = await session.scalar(query.with_for_update() if lock else query)
    if limit is None:
        raise NotFoundError("Organization not found")
    usage = organization_usage_query(
        resource, organization_id, excluded_session_id, include_pending_invites
    )
    used = await session.scalar(usage) or 0
    if used >= limit:
        raise OrganizationLimitReachedError(
            INVITE_LIMIT_MESSAGE
            if include_pending_invites
            else _LIMIT_MESSAGES[resource]
        )


async def reserve_user_membership_slot(
    session: AsyncSession, user_id: UUID, limit: int | None = None
) -> None:
    user_limit = await session.scalar(
        select(UserOrm.organizations_limit)
        .where(UserOrm.id == user_id)
        .with_for_update()
    )
    if user_limit is None:
        raise NotFoundError("User not found")
    if limit is None:
        limit = user_limit
    used = (
        await session.scalar(
            select(func.count(OrganizationMemberOrm.id)).where(
                OrganizationMemberOrm.user_id == user_id
            )
        )
        or 0
    )
    if used >= limit:
        raise OrganizationLimitReachedError(MEMBERSHIP_LIMIT_MESSAGE)
