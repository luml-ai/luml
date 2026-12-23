from collections import defaultdict
from collections.abc import AsyncGenerator, Collection, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import UUID

from fastapi import status
from sqlalchemy import ColumnElement, and_, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from luml.infra import agent_transports
from luml.infra.agent_transports import PRISMA_CLIENT, AgentTarget
from luml.infra.exceptions import (
    ApplicationError,
    BucketSecretNotFoundError,
    InvalidStatusTransitionError,
    NotFoundError,
)
from luml.models import (
    AgentOrm,
    AgentSkillOrm,
    ArtifactOrm,
    BucketSecretOrm,
    OrganizationOrm,
    TrackArtifactOrm,
    TrackOrm,
    TrackStageOrm,
)
from luml.repositories.agent_messages import stage_message
from luml.repositories.base import RepositoryBase, violates
from luml.repositories.limits import OrganizationResource, reserve_organization_slot
from luml.repositories.tracks import TrackStageRepository, stage_sync_error
from luml.schemas.artifacts import Artifact, ArtifactCreate, ArtifactStatus
from luml.schemas.skills import (
    AgentSkill,
    Skill,
    SkillAgent,
    SkillAgentIn,
    SkillChoice,
    SkillFileDeletion,
    SkillUpdateIn,
    SkillVersion,
    SkillVersionUpdateIn,
)
from luml.schemas.tracks import Stage

DEFAULT_STAGES = ("Production", "Staging")
DEFAULT_FOLLOWED_STAGE = "Production"

type Wake = list[AgentTarget]


@dataclass(frozen=True)
class SkillDelivery:
    """A skill an agent gets; `location` is None while its version cannot be
    downloaded, so the agent keeps the copy it has."""

    skill_id: UUID
    name: str
    version: int
    bucket_secret_id: UUID | None
    location: str | None
    size: int | None


@dataclass(frozen=True)
class SkillScope:
    """The skills of the organization, or with `agent_id` the own skills of that
    agent of the organization."""

    organization_id: UUID
    agent_id: UUID | None = None

    @property
    def tracks(self) -> ColumnElement[bool]:
        if self.agent_id is None:
            return TrackOrm.organization_id == self.organization_id
        return TrackOrm.agent_id == self.agent_id


async def wake(agents: Wake) -> None:
    for target in agents:
        await agent_transports.wake(target)


async def setup_changed(session: AsyncSession, agent_ids: Collection[UUID]) -> Wake:
    """Tell each active agent that what it gets changed; a Prisma client only
    once paired."""
    if not agent_ids:
        return []
    agents = await session.scalars(
        select(AgentOrm)
        .where(
            AgentOrm.id.in_(agent_ids),
            AgentOrm.retired_at.is_(None),
            or_(
                AgentOrm.transport != PRISMA_CLIENT,
                and_(
                    AgentOrm.paired_at.is_not(None),
                    AgentOrm.api_key_hash.is_not(None),
                ),
            ),
        )
        .order_by(AgentOrm.id)
        .with_for_update()
    )
    woken: Wake = []
    for agent in agents:
        await stage_message(session, agent.id, "setup changed", {})
        woken.append(AgentTarget.of(agent))
    return woken


async def _lock_skills(
    session: AsyncSession, scope: SkillScope, skill_ids: Iterable[UUID]
) -> dict[UUID, TrackOrm]:
    wanted = set(skill_ids)
    locked = set(
        await session.scalars(
            select(TrackOrm.id)
            .where(TrackOrm.id.in_(wanted), scope.tracks)
            .order_by(TrackOrm.id)
            .with_for_update()
        )
    )
    if locked != wanted:
        raise NotFoundError("Skill not found")
    tracks = await session.scalars(select(TrackOrm).where(TrackOrm.id.in_(wanted)))
    return {track.id: track for track in tracks}


async def _lock_skill(
    session: AsyncSession, scope: SkillScope, skill_id: UUID
) -> TrackOrm:
    return (await _lock_skills(session, scope, [skill_id]))[skill_id]


async def _lock_agents(
    session: AsyncSession, organization_id: UUID, agent_ids: Collection[UUID]
) -> dict[UUID, AgentOrm]:
    agents = (
        await session.scalars(
            select(AgentOrm)
            .where(
                AgentOrm.organization_id == organization_id,
                AgentOrm.id.in_(agent_ids),
            )
            .order_by(AgentOrm.id)
            .with_for_update()
        )
    ).all()
    if len(agents) != len(set(agent_ids)):
        raise NotFoundError("Agent not found")
    return {agent.id: agent for agent in agents}


def _require_active(agent: AgentOrm) -> None:
    if agent.retired_at is not None:
        raise ApplicationError(
            f"{agent.name} is retired; its skills are read only",
            status.HTTP_409_CONFLICT,
        )


def _require_receiver(agent: AgentOrm) -> None:
    _require_active(agent)
    if not agent.supports_skills:
        raise ApplicationError(
            f"{agent.name} did not declare skills", status.HTTP_409_CONFLICT
        )


async def _uploaded_entries(
    session: AsyncSession, track_id: UUID
) -> list[TrackArtifactOrm]:
    return list(
        await session.scalars(
            select(TrackArtifactOrm)
            .join(ArtifactOrm, ArtifactOrm.id == TrackArtifactOrm.artifact_id)
            .where(
                TrackArtifactOrm.track_id == track_id,
                ArtifactOrm.status == ArtifactStatus.UPLOADED,
            )
            .order_by(TrackArtifactOrm.version.desc())
        )
    )


async def _choose(
    session: AsyncSession,
    track: TrackOrm,
    choice: SkillChoice,
    current: AgentSkillOrm | None,
) -> tuple[UUID | None, TrackArtifactOrm | None]:
    """The stage to follow and the version to get; no version keeps the current one."""
    if choice.version_id is not None:
        pinned = next(
            (
                entry
                for entry in await _uploaded_entries(session, track.id)
                if entry.id == choice.version_id
            ),
            None,
        )
        if pinned is None:
            raise ApplicationError(
                f"Pin an uploaded version of {track.name}",
                status.HTTP_422_UNPROCESSABLE_CONTENT,
            )
        return None, pinned
    if choice.stage_id is not None:
        stage = await session.scalar(
            select(TrackStageOrm).where(
                TrackStageOrm.id == choice.stage_id,
                TrackStageOrm.track_id == track.id,
            )
        )
        if stage is None:
            raise ApplicationError(
                f"The stage is not a stage of {track.name}",
                status.HTTP_422_UNPROCESSABLE_CONTENT,
            )
        holder = await session.scalar(
            select(TrackArtifactOrm)
            .join(ArtifactOrm, ArtifactOrm.id == TrackArtifactOrm.artifact_id)
            .where(
                TrackArtifactOrm.track_id == track.id,
                TrackArtifactOrm.stage_id == stage.id,
                ArtifactOrm.status == ArtifactStatus.UPLOADED,
            )
        )
        if holder is None and current is None:
            raise ApplicationError(
                f"No version of {track.name} is in {stage.name}",
                status.HTTP_409_CONFLICT,
            )
        return stage.id, holder
    if current is not None:
        return current.stage_id, None
    uploaded = await _uploaded_entries(session, track.id)
    for entry in uploaded:
        if entry.stage is not None and entry.stage.name == DEFAULT_FOLLOWED_STAGE:
            return entry.stage.id, entry
    if not uploaded:
        raise ApplicationError(
            f"{track.name} has no version yet", status.HTTP_409_CONFLICT
        )
    return None, uploaded[0]


def _apply(
    assignment: AgentSkillOrm,
    stage_id: UUID | None,
    entry: TrackArtifactOrm | None,
) -> bool:
    before = (assignment.stage_id, assignment.entry_id)
    assignment.stage_id = stage_id
    if entry is not None:
        assignment.entry_id = entry.id
        assignment.version = entry.version
    return before != (assignment.stage_id, assignment.entry_id)


async def _sync_followers(session: AsyncSession, track_id: UUID) -> set[UUID]:
    """Move the followers of each stage to the version that holds it now."""
    await session.flush()
    rows = await session.execute(
        select(AgentSkillOrm, TrackArtifactOrm)
        .join(
            TrackArtifactOrm,
            and_(
                TrackArtifactOrm.track_id == AgentSkillOrm.track_id,
                TrackArtifactOrm.stage_id == AgentSkillOrm.stage_id,
            ),
        )
        .where(
            AgentSkillOrm.track_id == track_id,
            AgentSkillOrm.entry_id.is_distinct_from(TrackArtifactOrm.id),
        )
    )
    moved: set[UUID] = set()
    for assignment, entry in rows.tuples():
        assignment.entry_id = entry.id
        assignment.version = entry.version
        moved.add(assignment.agent_id)
    return moved


async def _skill_agents(
    session: AsyncSession, track_ids: Collection[UUID]
) -> dict[UUID, list[SkillAgent]]:
    rows = await session.execute(
        select(AgentSkillOrm, AgentOrm, TrackStageOrm.name)
        .join(AgentOrm, AgentOrm.id == AgentSkillOrm.agent_id)
        .outerjoin(TrackStageOrm, TrackStageOrm.id == AgentSkillOrm.stage_id)
        .where(
            AgentSkillOrm.track_id.in_(track_ids),
            AgentOrm.retired_at.is_(None),
        )
        .order_by(AgentOrm.name, AgentOrm.id)
        .execution_options(populate_existing=True)
    )
    agents: dict[UUID, list[SkillAgent]] = defaultdict(list)
    for assignment, agent, stage_name in rows.tuples():
        agents[assignment.track_id].append(
            SkillAgent(
                agent_id=agent.id,
                name=agent.name,
                character=agent.character,  # ty: ignore[invalid-argument-type]
                color=agent.color,  # ty: ignore[invalid-argument-type]
                stage_id=assignment.stage_id,
                stage_name=stage_name,
                version_id=assignment.entry_id,
                version=assignment.version,
                created_at=assignment.created_at,
            )
        )
    return agents


async def _skills(
    session: AsyncSession, scope: SkillScope, skill_ids: list[UUID] | None = None
) -> list[Skill]:
    query = select(TrackOrm).where(scope.tracks)
    if skill_ids is not None:
        query = query.where(TrackOrm.id.in_(skill_ids))
    tracks = list(
        await session.scalars(
            query.order_by(TrackOrm.name).execution_options(populate_existing=True)
        )
    )
    ids = [track.id for track in tracks]
    newest = dict(
        (
            await session.execute(
                select(TrackArtifactOrm.track_id, func.max(TrackArtifactOrm.created_at))
                .where(TrackArtifactOrm.track_id.in_(ids))
                .group_by(TrackArtifactOrm.track_id)
            )
        )
        .tuples()
        .all()
    )
    latest = {
        track_id: (version, manifest)
        for track_id, version, manifest in (
            await session.execute(
                select(
                    TrackArtifactOrm.track_id,
                    TrackArtifactOrm.version,
                    ArtifactOrm.manifest,
                )
                .join(ArtifactOrm, ArtifactOrm.id == TrackArtifactOrm.artifact_id)
                .where(
                    TrackArtifactOrm.track_id.in_(ids),
                    ArtifactOrm.status == ArtifactStatus.UPLOADED,
                )
                .order_by(TrackArtifactOrm.track_id, TrackArtifactOrm.version.desc())
                .distinct(TrackArtifactOrm.track_id)
            )
        ).tuples()
    }
    agents = await _skill_agents(session, ids)
    skills = []
    for track in tracks:
        latest_version, manifest = latest.get(track.id, (None, {}))
        skills.append(
            Skill(
                id=track.id,
                name=track.name,
                description=manifest.get("description") or track.description,
                created_at=track.created_at,
                updated_at=newest.get(track.id, track.created_at),
                total_versions=track.total_entries,
                latest_version=latest_version,
                stages=[Stage.model_validate(stage) for stage in track.stages],
                agents=agents.get(track.id, []),
            )
        )
    return skills


async def _versions(
    session: AsyncSession, track_id: UUID, entry_ids: list[UUID] | None = None
) -> list[SkillVersion]:
    query = select(TrackArtifactOrm).where(TrackArtifactOrm.track_id == track_id)
    if entry_ids is not None:
        query = query.where(TrackArtifactOrm.id.in_(entry_ids))
    entries = await session.scalars(
        query.order_by(TrackArtifactOrm.version.desc()).execution_options(
            populate_existing=True
        )
    )
    used_by: dict[UUID | None, list[SkillAgent]] = defaultdict(list)
    for agent in (await _skill_agents(session, [track_id])).get(track_id, []):
        used_by[agent.version_id].append(agent)
    return [
        SkillVersion(
            id=entry.id,
            skill_id=entry.track_id,
            version=entry.version,
            stage_id=entry.stage_id,
            stage_name=entry.stage.name if entry.stage else None,
            added_by=entry.added_by,
            created_at=entry.created_at,
            artifact=Artifact.model_validate(entry.artifact),
            used_by=used_by.get(entry.id, []),
        )
        for entry in entries
    ]


async def _version(
    session: AsyncSession, track_id: UUID, entry_id: UUID
) -> SkillVersion:
    found = await _versions(session, track_id, [entry_id])
    if not found:
        raise NotFoundError("Version not found")
    return found[0]


async def _agent_skills(
    session: AsyncSession,
    scope: SkillScope,
    agent_id: UUID,
    skill_ids: Collection[UUID] | None = None,
) -> list[AgentSkill]:
    query = (
        select(AgentSkillOrm, TrackOrm, TrackStageOrm.name)
        .join(TrackOrm, TrackOrm.id == AgentSkillOrm.track_id)
        .outerjoin(TrackStageOrm, TrackStageOrm.id == AgentSkillOrm.stage_id)
        .where(
            AgentSkillOrm.agent_id == agent_id,
            scope.tracks,
        )
    )
    if skill_ids is not None:
        query = query.where(TrackOrm.id.in_(skill_ids))
    rows = (
        (
            await session.execute(
                query.order_by(TrackOrm.name).execution_options(populate_existing=True)
            )
        )
        .tuples()
        .all()
    )
    descriptions = {
        skill.id: skill.description
        for skill in await _skills(session, scope, [track.id for _, track, _ in rows])
    }
    return [
        AgentSkill(
            skill_id=track.id,
            name=track.name,
            description=descriptions.get(track.id),
            stage_id=assignment.stage_id,
            stage_name=stage_name,
            version_id=assignment.entry_id,
            version=assignment.version,
            created_at=assignment.created_at,
        )
        for assignment, track, stage_name in rows
    ]


async def _bucket(session: AsyncSession, scope: SkillScope) -> UUID | None:
    if scope.agent_id is None:
        return await session.scalar(
            select(OrganizationOrm.skills_bucket_secret_id).where(
                OrganizationOrm.id == scope.organization_id
            )
        )
    return await session.scalar(
        select(AgentOrm.bucket_secret_id).where(AgentOrm.id == scope.agent_id)
    )


async def _lock_owner(session: AsyncSession, scope: SkillScope) -> AgentOrm | None:
    """Lock the agent of own skills before its skill, and refuse a retired one."""
    if scope.agent_id is None:
        return None
    agent = (await _lock_agents(session, scope.organization_id, [scope.agent_id]))[
        scope.agent_id
    ]
    _require_active(agent)
    return agent


async def _refuse_given_name(
    session: AsyncSession, agent: AgentOrm, name: str | None
) -> None:
    given = await session.scalar(
        select(TrackOrm.id)
        .join(AgentSkillOrm, AgentSkillOrm.track_id == TrackOrm.id)
        .where(
            AgentSkillOrm.agent_id == agent.id,
            TrackOrm.organization_id.is_not(None),
            TrackOrm.name == name,
        )
    )
    if given is not None:
        raise ApplicationError(
            f"The organization gave {agent.name} a skill named {name}",
            status.HTTP_409_CONFLICT,
        )


async def _own_entries(session: AsyncSession, agent_id: UUID) -> list[TrackArtifactOrm]:
    return list(
        await session.scalars(
            select(TrackArtifactOrm)
            .join(TrackOrm, TrackOrm.id == TrackArtifactOrm.track_id)
            .where(TrackOrm.agent_id == agent_id)
        )
    )


async def _delete_entries(
    session: AsyncSession,
    entries: list[TrackArtifactOrm],
    deletion: SkillFileDeletion,
    *,
    partial: bool = False,
) -> None:
    artifact_ids = {entry.artifact_id for entry in entries}
    if (
        deletion.deleted & deletion.failed
        or deletion.deleted | deletion.failed != artifact_ids
        or any(
            entry.artifact.status != ArtifactStatus.PENDING_DELETION
            for entry in entries
        )
    ):
        raise ApplicationError(
            "Request delete URLs for the current skill files first",
            status.HTTP_409_CONFLICT,
        )
    for entry in entries:
        if entry.artifact_id in deletion.failed:
            entry.artifact.status = ArtifactStatus.DELETION_FAILED
    # Retain all assignments until a whole skill or agent can be removed.
    if not deletion.deleted or (deletion.failed and not partial):
        return
    deleted_entries = [
        entry.id for entry in entries if entry.artifact_id in deletion.deleted
    ]
    await session.execute(
        delete(TrackArtifactOrm).where(TrackArtifactOrm.id.in_(deleted_entries))
    )
    await session.execute(
        delete(ArtifactOrm).where(
            ArtifactOrm.id.in_(deletion.deleted),
            ArtifactOrm.collection_id.is_(None),
        )
    )


async def delete_own_skills(
    session: AsyncSession, agent: AgentOrm, deletion: SkillFileDeletion
) -> None:
    await _delete_entries(session, await _own_entries(session, agent.id), deletion)


async def _deliveries(session: AsyncSession, agent: AgentOrm) -> list[SkillDelivery]:
    rows = await session.execute(
        select(
            TrackOrm.id,
            TrackOrm.name,
            TrackOrm.agent_id,
            AgentSkillOrm.version,
            ArtifactOrm.bucket_location,
            ArtifactOrm.size,
        )
        .join(TrackOrm, TrackOrm.id == AgentSkillOrm.track_id)
        .outerjoin(TrackArtifactOrm, TrackArtifactOrm.id == AgentSkillOrm.entry_id)
        .outerjoin(
            ArtifactOrm,
            and_(
                ArtifactOrm.id == TrackArtifactOrm.artifact_id,
                ArtifactOrm.status == ArtifactStatus.UPLOADED,
            ),
        )
        .where(AgentSkillOrm.agent_id == agent.id, AgentSkillOrm.version.is_not(None))
        .order_by(TrackOrm.name, TrackOrm.agent_id.nulls_first())
    )
    organization_bucket = await _bucket(session, SkillScope(agent.organization_id))
    deliveries: dict[str, SkillDelivery] = {}
    for skill_id, name, owner_id, version, location, size in rows.tuples():
        # The organization's skill comes first and wins over an own one of its name.
        if name in deliveries or version is None:
            continue
        deliveries[name] = SkillDelivery(
            skill_id=skill_id,
            name=name,
            version=version,
            bucket_secret_id=organization_bucket
            if owner_id is None
            else agent.bucket_secret_id,
            location=location,
            size=size,
        )
    return list(deliveries.values())


class SkillRepository(RepositoryBase):
    async def deliveries(self, agent_id: UUID) -> list[SkillDelivery]:
        async with self._get_session() as session:
            agent = await session.get(AgentOrm, agent_id)
            if agent is None or not agent.supports_skills:
                return []
            return await _deliveries(session, agent)

    async def skills_bucket(self, organization_id: UUID) -> UUID | None:
        return await self.bucket(SkillScope(organization_id))

    async def bucket(self, scope: SkillScope) -> UUID | None:
        async with self._get_session() as session:
            return await _bucket(session, scope)

    async def choose_bucket(
        self, organization_id: UUID, bucket_secret_id: UUID
    ) -> None:
        async with self._get_session() as session, session.begin():
            organization = await session.scalar(
                select(OrganizationOrm)
                .where(OrganizationOrm.id == organization_id)
                .with_for_update()
            )
            if organization is None:
                raise NotFoundError("Organization not found")
            if organization.skills_bucket_secret_id is not None:
                raise ApplicationError(
                    "The bucket for skills is already chosen",
                    status.HTTP_409_CONFLICT,
                )
            bucket = await session.scalar(
                select(BucketSecretOrm.id)
                .where(
                    BucketSecretOrm.id == bucket_secret_id,
                    BucketSecretOrm.organization_id == organization_id,
                )
                .with_for_update(key_share=True)
            )
            if bucket is None:
                raise BucketSecretNotFoundError()
            organization.skills_bucket_secret_id = bucket_secret_id

    async def list_skills(self, organization_id: UUID) -> list[Skill]:
        async with self._get_session() as session:
            return await _skills(session, SkillScope(organization_id))

    async def get_skill(self, scope: SkillScope, skill_id: UUID) -> Skill:
        async with self._get_session() as session:
            found = await _skills(session, scope, [skill_id])
            if not found:
                raise NotFoundError("Skill not found")
            return found[0]

    async def create_skill(
        self, scope: SkillScope, artifact: ArtifactCreate, added_by: str
    ) -> tuple[Skill, SkillVersion]:
        async with self._get_session() as session, session.begin():
            agent = await _lock_owner(session, scope)
            await reserve_organization_slot(
                session, scope.organization_id, OrganizationResource.ARTIFACTS
            )
            if agent is None:
                if await _bucket(session, scope) is None:
                    raise ApplicationError(
                        "Choose a bucket for skills first", status.HTTP_409_CONFLICT
                    )
                owner = "The organization"
            else:
                _require_receiver(agent)
                if agent.bucket_secret_id is None:
                    raise ApplicationError(
                        f"{agent.name} has no bucket", status.HTTP_409_CONFLICT
                    )
                await _refuse_given_name(session, agent, artifact.name)
                owner = agent.name
            duplicate = ApplicationError(
                f"{owner} already has a skill named {artifact.name}",
                status.HTTP_409_CONFLICT,
            )
            if await session.scalar(
                select(TrackOrm.id).where(scope.tracks, TrackOrm.name == artifact.name)
            ):
                raise duplicate
            db_artifact = ArtifactOrm(**artifact.model_dump())
            track = TrackOrm(
                organization_id=None if agent else scope.organization_id,
                agent_id=scope.agent_id,
                name=artifact.name,
                artifact_type=artifact.type,
                description=artifact.manifest.description,
                tags=[],
                next_version=2,
            )
            session.add_all([db_artifact, track])
            try:
                await session.flush()
            except IntegrityError as error:
                if violates(error, "uq_tracks_organization_id_name") or violates(
                    error, "uq_tracks_agent_id_name"
                ):
                    raise duplicate from error
                raise
            session.add_all(
                TrackStageOrm(track_id=track.id, name=name) for name in DEFAULT_STAGES
            )
            entry = TrackArtifactOrm(
                track_id=track.id,
                artifact_id=db_artifact.id,
                version=1,
                added_by=added_by,
            )
            session.add(entry)
            await session.flush()
            if agent is not None:
                # The agent has its own skill from the start, on the only version.
                assignment = AgentSkillOrm(agent_id=agent.id, track_id=track.id)
                _apply(assignment, None, entry)
                session.add(assignment)
                await session.flush()
            [skill] = await _skills(session, scope, [track.id])
            return skill, await _version(session, track.id, entry.id)

    async def add_version(
        self,
        scope: SkillScope,
        skill_id: UUID,
        artifact: ArtifactCreate,
        added_by: str,
    ) -> SkillVersion:
        async with self._get_session() as session, session.begin():
            await _lock_owner(session, scope)
            await reserve_organization_slot(
                session, scope.organization_id, OrganizationResource.ARTIFACTS
            )
            track = await _lock_skill(session, scope, skill_id)
            if artifact.name != track.name:
                raise ApplicationError(
                    f"The artifact is named {artifact.name}, not {track.name}",
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                )
            db_artifact = ArtifactOrm(**artifact.model_dump())
            session.add(db_artifact)
            await session.flush()
            entry = TrackArtifactOrm(
                track_id=track.id,
                artifact_id=db_artifact.id,
                version=track.next_version,
                added_by=added_by,
            )
            track.next_version += 1
            session.add(entry)
            await session.flush()
            return await _version(session, track.id, entry.id)

    async def list_versions(
        self, scope: SkillScope, skill_id: UUID
    ) -> list[SkillVersion]:
        async with self._get_session() as session:
            await self._skill_exists(session, scope, skill_id)
            return await _versions(session, skill_id)

    async def get_version(
        self, scope: SkillScope, skill_id: UUID, version_id: UUID
    ) -> SkillVersion:
        async with self._get_session() as session:
            await self._skill_exists(session, scope, skill_id)
            return await _version(session, skill_id, version_id)

    @staticmethod
    async def _skill_exists(
        session: AsyncSession, scope: SkillScope, skill_id: UUID
    ) -> None:
        if not await session.scalar(
            select(TrackOrm.id).where(TrackOrm.id == skill_id, scope.tracks)
        ):
            raise NotFoundError("Skill not found")

    async def update_version(
        self,
        scope: SkillScope,
        skill_id: UUID,
        version_id: UUID,
        data: SkillVersionUpdateIn,
    ) -> SkillVersion:
        async with self._get_session() as session, session.begin():
            await _lock_owner(session, scope)
            await _lock_skill(session, scope, skill_id)
            entry = await session.scalar(
                select(TrackArtifactOrm).where(
                    TrackArtifactOrm.id == version_id,
                    TrackArtifactOrm.track_id == skill_id,
                )
            )
            if entry is None:
                raise NotFoundError("Version not found")
            artifact = entry.artifact
            moved: set[UUID] = set()
            if data.status is not None:
                if artifact.status != ArtifactStatus.PENDING_UPLOAD:
                    raise InvalidStatusTransitionError(
                        f"Invalid status transition from {artifact.status} "
                        f"to {data.status}"
                    )
                artifact.status = data.status
                if data.status == ArtifactStatus.UPLOADED:
                    moved.update(
                        await session.scalars(
                            select(AgentSkillOrm.agent_id).where(
                                AgentSkillOrm.entry_id == entry.id
                            )
                        )
                    )
            if "stage_id" in data.model_fields_set:
                moved |= await self._set_stage(session, entry, data.stage_id)
            woken = await setup_changed(session, moved)
            await session.flush()
            version = await _version(session, skill_id, version_id)
        await wake(woken)
        return version

    @staticmethod
    async def _set_stage(
        session: AsyncSession, entry: TrackArtifactOrm, stage_id: UUID | None
    ) -> set[UUID]:
        if stage_id is None:
            entry.stage_id = None
            return set()
        stage = await session.scalar(
            select(TrackStageOrm).where(
                TrackStageOrm.id == stage_id,
                TrackStageOrm.track_id == entry.track_id,
            )
        )
        if stage is None:
            raise ApplicationError(
                "The stage is not a stage of this skill",
                status.HTTP_422_UNPROCESSABLE_CONTENT,
            )
        if entry.artifact.status != ArtifactStatus.UPLOADED:
            raise ApplicationError(
                "Only an uploaded version can have a stage",
                status.HTTP_422_UNPROCESSABLE_CONTENT,
            )
        await session.execute(
            update(TrackArtifactOrm)
            .where(
                TrackArtifactOrm.track_id == entry.track_id,
                TrackArtifactOrm.stage_id == stage_id,
                TrackArtifactOrm.id != entry.id,
            )
            .values(stage_id=None)
            .execution_options(synchronize_session="fetch")
        )
        entry.stage_id = stage_id
        return await _sync_followers(session, entry.track_id)

    @staticmethod
    async def _deletion_entries(
        session: AsyncSession,
        scope: SkillScope,
        skill_id: UUID,
        version_ids: list[UUID] | None,
    ) -> list[TrackArtifactOrm]:
        await _lock_owner(session, scope)
        await _lock_skill(session, scope, skill_id)
        query = select(TrackArtifactOrm).where(TrackArtifactOrm.track_id == skill_id)
        if version_ids is None:
            return list(await session.scalars(query))
        wanted = set(version_ids)
        entries = list(
            await session.scalars(query.where(TrackArtifactOrm.id.in_(wanted)))
        )
        if len(entries) != len(wanted):
            raise NotFoundError("Version not found")
        pinned = await session.execute(
            select(TrackArtifactOrm.version, AgentOrm.name)
            .join(AgentSkillOrm, AgentSkillOrm.entry_id == TrackArtifactOrm.id)
            .join(AgentOrm, AgentOrm.id == AgentSkillOrm.agent_id)
            .where(
                TrackArtifactOrm.id.in_(wanted),
                AgentSkillOrm.stage_id.is_(None),
                AgentOrm.retired_at.is_(None),
            )
            .order_by(TrackArtifactOrm.version, AgentOrm.name)
        )
        users: dict[int, list[str]] = defaultdict(list)
        for version, name in pinned.tuples():
            users[version].append(name)
        if users:
            in_use = "; ".join(
                f"v{version} is used by {', '.join(names)}"
                for version, names in users.items()
            )
            raise ApplicationError(
                f"{in_use}. Move its agents to another version first.",
                status.HTTP_409_CONFLICT,
            )
        return entries

    @asynccontextmanager
    async def request_deletion(
        self,
        scope: SkillScope,
        skill_id: UUID | None,
        version_ids: list[UUID] | None,
    ) -> AsyncGenerator[list[Artifact]]:
        """Only commit pending deletion if signing every URL succeeds."""
        async with self._get_session() as session, session.begin():
            if skill_id is None:
                assert scope.agent_id is not None
                await _lock_agents(session, scope.organization_id, [scope.agent_id])
                entries = await _own_entries(session, scope.agent_id)
            else:
                entries = await self._deletion_entries(
                    session, scope, skill_id, version_ids
                )
            for entry in entries:
                entry.artifact.status = ArtifactStatus.PENDING_DELETION
            yield [entry.artifact.to_artifact() for entry in entries]

    async def delete_skill(
        self,
        scope: SkillScope,
        skill_id: UUID,
        deletion: SkillFileDeletion,
        version_ids: list[UUID] | None,
    ) -> None:
        async with self._get_session() as session, session.begin():
            entries = await self._deletion_entries(
                session, scope, skill_id, version_ids
            )
            await _delete_entries(
                session, entries, deletion, partial=version_ids is not None
            )
            if version_ids is not None or deletion.failed:
                return
            agent_ids = list(
                await session.scalars(
                    select(AgentSkillOrm.agent_id).where(
                        AgentSkillOrm.track_id == skill_id
                    )
                )
            )
            await session.execute(delete(TrackOrm).where(TrackOrm.id == skill_id))
            woken = await setup_changed(session, agent_ids)
        await wake(woken)

    async def update_skill(
        self, organization_id: UUID, skill_id: UUID, data: SkillUpdateIn
    ) -> Skill:
        scope = SkillScope(organization_id)
        async with self._get_session() as session, session.begin():
            track = await _lock_skill(session, scope, skill_id)
            if data.stages is not None:
                await TrackStageRepository.apply_stage_sync(
                    session, skill_id, data.stages, data.expected_stage_ids
                )
                try:
                    await session.flush()
                except IntegrityError as error:
                    raise stage_sync_error(error) from error
            changed: set[UUID] = set()
            if data.agents is not None:
                changed = await self._replace_agents(
                    session, organization_id, track, data.agents
                )
            woken = await setup_changed(session, changed)
            await session.flush()
            [skill] = await _skills(session, scope, [skill_id])
        await wake(woken)
        return skill

    @staticmethod
    async def _replace_agents(
        session: AsyncSession,
        organization_id: UUID,
        track: TrackOrm,
        wanted: list[SkillAgentIn],
    ) -> set[UUID]:
        current = {
            assignment.agent_id: assignment
            for assignment in await session.scalars(
                select(AgentSkillOrm)
                .where(AgentSkillOrm.track_id == track.id)
                .execution_options(populate_existing=True)
            )
        }
        agents = await _lock_agents(
            session, organization_id, {item.agent_id for item in wanted} | set(current)
        )
        changed: set[UUID] = set()
        for item in wanted:
            agent = agents[item.agent_id]
            assignment = current.get(agent.id)
            if assignment is None:
                _require_receiver(agent)
                assignment = AgentSkillOrm(agent_id=agent.id, track_id=track.id)
                session.add(assignment)
            else:
                _require_active(agent)
            stage_id, entry = await _choose(session, track, item, current.get(agent.id))
            if _apply(assignment, stage_id, entry):
                changed.add(agent.id)
        listed = {item.agent_id for item in wanted}
        for agent_id, assignment in current.items():
            if agent_id not in listed and agents[agent_id].retired_at is None:
                await session.delete(assignment)
                changed.add(agent_id)
        return changed

    async def list_agent_skills(
        self, scope: SkillScope, agent_id: UUID
    ) -> list[AgentSkill]:
        async with self._get_session() as session:
            return await _agent_skills(session, scope, agent_id)

    async def give(
        self,
        organization_id: UUID,
        agent_id: UUID,
        choices: dict[UUID, SkillChoice],
    ) -> list[AgentSkill]:
        async with self._get_session() as session, session.begin():
            scope = SkillScope(organization_id)
            tracks = await _lock_skills(session, scope, choices)
            agent = (await _lock_agents(session, organization_id, [agent_id]))[agent_id]
            _require_receiver(agent)
            held = {
                track_id: tracks[track_id].name
                for track_id in await session.scalars(
                    select(AgentSkillOrm.track_id).where(
                        AgentSkillOrm.agent_id == agent_id,
                        AgentSkillOrm.track_id.in_(choices),
                    )
                )
            }
            if held:
                raise ApplicationError(
                    f"{agent.name} already has {', '.join(sorted(held.values()))}",
                    status.HTTP_409_CONFLICT,
                )
            for skill_id, choice in choices.items():
                stage_id, entry = await _choose(session, tracks[skill_id], choice, None)
                assignment = AgentSkillOrm(agent_id=agent_id, track_id=skill_id)
                _apply(assignment, stage_id, entry)
                session.add(assignment)
            woken = await setup_changed(session, [agent_id])
            await session.flush()
            given = await _agent_skills(session, scope, agent_id)
        await wake(woken)
        return given

    async def change(
        self,
        scope: SkillScope,
        agent_id: UUID,
        skill_id: UUID,
        choice: SkillChoice,
    ) -> AgentSkill:
        async with self._get_session() as session, session.begin():
            await _lock_owner(session, scope)
            track = await _lock_skill(session, scope, skill_id)
            agent, assignment = await self._held(
                session, scope.organization_id, agent_id, skill_id
            )
            _require_active(agent)
            stage_id, entry = await _choose(session, track, choice, assignment)
            woken: Wake = []
            if _apply(assignment, stage_id, entry):
                woken = await setup_changed(session, [agent_id])
            await session.flush()
            [changed] = await _agent_skills(session, scope, agent_id, [skill_id])
        await wake(woken)
        return changed

    async def take(self, organization_id: UUID, agent_id: UUID, skill_id: UUID) -> None:
        async with self._get_session() as session, session.begin():
            await _lock_skill(session, SkillScope(organization_id), skill_id)
            agent, assignment = await self._held(
                session, organization_id, agent_id, skill_id
            )
            _require_active(agent)
            await session.delete(assignment)
            woken = await setup_changed(session, [agent_id])
        await wake(woken)

    @staticmethod
    async def _held(
        session: AsyncSession, organization_id: UUID, agent_id: UUID, skill_id: UUID
    ) -> tuple[AgentOrm, AgentSkillOrm]:
        agent = (await _lock_agents(session, organization_id, [agent_id]))[agent_id]
        assignment = await session.scalar(
            select(AgentSkillOrm).where(
                AgentSkillOrm.agent_id == agent_id, AgentSkillOrm.track_id == skill_id
            )
        )
        if assignment is None:
            raise NotFoundError(f"{agent.name} does not have this skill")
        return agent, assignment
