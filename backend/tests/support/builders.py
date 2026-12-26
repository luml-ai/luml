from datetime import datetime
from uuid import UUID, uuid4

from luml.models import OrganizationInviteOrm, OrganizationOrm, UserOrm
from luml.repositories.artifacts import ArtifactRepository
from luml.repositories.collections import CollectionRepository
from luml.repositories.orbits import OrbitRepository
from luml.repositories.users import UserRepository
from luml.schemas.artifacts import (
    Artifact,
    ArtifactCreate,
    ArtifactStatus,
    ArtifactType,
)
from luml.schemas.collections import Collection, CollectionCreate, CollectionType
from luml.schemas.orbit import OrbitCreateIn, OrbitDetails
from luml.schemas.organization import OrganizationCreateIn
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from tests.support.seeds import TEST_ORGANIZATION_LIMITS


async def lift_organization_limits(engine: AsyncEngine, organization_id: UUID) -> None:
    async with AsyncSession(engine) as session:
        await session.execute(
            update(OrganizationOrm)
            .where(OrganizationOrm.id == organization_id)
            .values(**TEST_ORGANIZATION_LIMITS)
        )
        await session.commit()


async def set_invite_sent_at(
    engine: AsyncEngine, invite_id: UUID, sent_at: datetime
) -> None:
    async with AsyncSession(engine) as session, session.begin():
        await session.execute(
            update(OrganizationInviteOrm)
            .where(OrganizationInviteOrm.id == invite_id)
            .values(created_at=sent_at)
        )


async def set_signed_up_at(
    engine: AsyncEngine, user_id: UUID, signed_up_at: datetime
) -> None:
    async with AsyncSession(engine) as session, session.begin():
        await session.execute(
            update(UserOrm).where(UserOrm.id == user_id).values(created_at=signed_up_at)
        )


async def create_artifact(
    engine: AsyncEngine,
    template: ArtifactCreate,
    collection_id: UUID,
    *,
    name: str | None,
    status: ArtifactStatus = ArtifactStatus.UPLOADED,
    artifact_type: ArtifactType = ArtifactType.MODEL,
    extra_values: dict[str, object] | None = None,
    description: str | None = None,
    unique_identifier: str | None = None,
) -> Artifact:
    data = template.model_copy()
    data.collection_id = collection_id
    data.name = name
    data.status = status
    data.type = artifact_type
    data.description = description
    data.unique_identifier = (
        unique_identifier if unique_identifier is not None else str(uuid4())
    )
    data.bucket_location = f"objects/{uuid4()}"
    if extra_values is not None:
        data.extra_values = extra_values
    return await ArtifactRepository(engine).create_artifact(data)


async def create_sibling_orbit(
    engine: AsyncEngine, organization_id: UUID, bucket_secret_id: UUID
) -> OrbitDetails:
    orbit = await OrbitRepository(engine).create_orbit(
        organization_id,
        OrbitCreateIn(name="sibling orbit", bucket_secret_id=bucket_secret_id),
    )
    assert orbit is not None
    return orbit


async def create_sibling_organization(
    engine: AsyncEngine, user_id: UUID
) -> OrganizationOrm:
    return await UserRepository(engine).create_organization(
        user_id, OrganizationCreateIn(name="sibling org")
    )


async def create_collection(
    engine: AsyncEngine,
    orbit_id: UUID,
    name: str,
    type: CollectionType = CollectionType.MODEL,  # noqa: A002
) -> Collection:
    return await CollectionRepository(engine).create_collection(
        CollectionCreate(
            orbit_id=orbit_id, name=name, description=name, type=type, tags=[]
        )
    )
