from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

from luml.schemas.agent import Agent
from luml.schemas.base import BaseOrmConfig
from luml.schemas.user import UserOut


class OrbitRole(StrEnum):
    ADMIN = "admin"
    MEMBER = "member"
    # VIEWER = "viewer"


class OrbitBase(BaseModel, BaseOrmConfig):
    id: UUID
    name: str
    created_at: datetime
    updated_at: datetime | None = None


class Orbit(BaseModel, BaseOrmConfig):
    id: UUID
    name: str
    organization_id: UUID
    bucket_secret_id: UUID
    relay_id: UUID | None = None
    total_members: int | None = None
    total_collections: int | None = None
    total_satellites: int | None = None
    total_artifacts: int | None = None
    role: OrbitRole | None = None
    created_at: datetime
    updated_at: datetime | None = None
    permissions: dict[str, Any] | None = None


class OrbitDetails(Orbit):
    members: list[OrbitMember] | None = None
    agents: list[Agent] = Field(default_factory=list)
    collections_tags: list[str] | None = None


class OrbitUpdate(BaseModel, BaseOrmConfig):
    id: UUID | None = None
    name: str | None = Field(default=None, max_length=100)
    bucket_secret_id: UUID | None = None
    relay_id: UUID | None = None

    @field_validator("name", mode="before")
    @classmethod
    def reject_null_name(cls, value: Any) -> Any:  # noqa: ANN401
        if value is None:
            raise ValueError("name cannot be null; omit it instead")
        return value


class OrbitCreateIn(BaseModel, BaseOrmConfig):
    name: str = Field(max_length=100)
    bucket_secret_id: UUID
    relay_id: UUID | None = None
    members: list[OrbitMemberCreateSimple] | None = None
    agent_ids: set[UUID] = Field(default_factory=set)
    notify: bool = False


class AgentOrbit(BaseModel):
    id: UUID
    name: str
    added_at: datetime


class OrbitCreate(BaseModel, BaseOrmConfig):
    name: str
    bucket_secret_id: UUID
    relay_id: UUID | None = None
    organization_id: UUID | None = None


class OrbitMemberCreateSimple(BaseModel):
    user_id: UUID
    role: OrbitRole


class OrbitMemberCreate(OrbitMemberCreateSimple):
    orbit_id: UUID


class UpdateOrbitMember(BaseModel):
    id: UUID
    role: OrbitRole


class OrbitMember(BaseModel, BaseOrmConfig):
    id: UUID
    orbit_id: UUID
    role: OrbitRole
    user: UserOut
    created_at: datetime
    updated_at: datetime | None = None
