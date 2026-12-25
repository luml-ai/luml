from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, HttpUrl, field_validator

from luml.schemas.base import BaseOrmConfig
from luml.schemas.orbit import Orbit
from luml.schemas.user import UserOut


class OrgRole(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"


class OrganizationCreateIn(BaseModel):
    name: str = Field(max_length=100)
    logo: HttpUrl | None = Field(default=None, max_length=2048)


class OrganizationCreate(BaseModel):
    name: str = Field(max_length=100)
    logo: str | None = None


class OrganizationUpdate(BaseModel):
    id: UUID | None = None
    name: str | None = Field(default=None, max_length=100)
    logo: HttpUrl | str | None = Field(default=None, max_length=2048)


class Organization(BaseModel, BaseOrmConfig):
    id: UUID
    name: str = Field(max_length=100)
    logo: HttpUrl | None = None
    created_at: datetime
    updated_at: datetime | None = None


class OrganizationSwitcher(Organization):
    role: OrgRole | None = None
    permissions: dict[str, Any] | None = None


class CreateOrganizationInviteIn(BaseModel):
    email: EmailStr = Field(max_length=254)
    role: OrgRole

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.lower()

    @field_validator("role")
    @classmethod
    def forbid_owner(cls, value: OrgRole) -> OrgRole:
        if value == OrgRole.OWNER:
            raise ValueError("Role 'OWNER' cant be assigned")
        return value


class CreateOrganizationInvite(BaseModel):
    email: EmailStr
    role: OrgRole
    organization_id: UUID
    invited_by: UUID


class OrganizationInvite(BaseModel, BaseOrmConfig):
    id: UUID
    email: EmailStr
    role: OrgRole
    organization_id: UUID
    invited_by_user: UserOut | None = None
    organization: Organization | None = None
    created_at: datetime
    expires_at: datetime


class OrganizationInviteSimple(BaseModel, BaseOrmConfig):
    id: UUID
    email: EmailStr
    role: OrgRole
    organization_id: UUID
    created_at: datetime


class UserInvite(OrganizationInvite):
    organization: Organization | None = None


class UpdateOrganizationMember(BaseModel):
    id: UUID | None = None
    role: OrgRole

    @field_validator("role")
    @classmethod
    def forbid_owner(cls, value: OrgRole) -> OrgRole:
        if value == OrgRole.OWNER:
            raise ValueError("Role 'OWNER' cant be assigned")
        return value


class OrganizationMember(BaseModel, BaseOrmConfig):
    id: UUID
    organization_id: UUID
    role: OrgRole
    user: UserOut
    created_at: datetime
    updated_at: datetime | None = None


class OrganizationMemberCreateIn(BaseModel):
    user_id: UUID
    role: OrgRole

    @field_validator("role")
    @classmethod
    def forbid_owner(cls, value: OrgRole) -> OrgRole:
        if value == OrgRole.OWNER:
            raise ValueError("Role 'OWNER' cant be assigned")
        return value


class OrganizationMemberCreate(OrganizationMemberCreateIn):
    organization_id: UUID


class OrganizationOwnerCreate(BaseModel):
    user_id: UUID
    organization_id: UUID
    role: OrgRole

    @field_validator("role")
    @classmethod
    def forbid_owner(cls, value: OrgRole) -> OrgRole:
        if value != OrgRole.OWNER:
            raise ValueError("Role 'OWNER' cant be assigned")
        return value


class OrganizationLimitUsage(BaseModel):
    name: str
    label: str
    used: int | None = Field(ge=0, strict=True)
    limit: int = Field(ge=0)


class OrganizationDetails(Organization):
    usage_limits: list[OrganizationLimitUsage] = Field(default_factory=list)
    invites: list[OrganizationInvite]
    members: list[OrganizationMember]
    orbits: list[Orbit]
    members_limit: int = 0
    orbits_limit: int = 0
    satellites_limit: int = 0
    artifacts_limit: int = 0
    managed_relay_sessions_limit: int = 0
    own_relay_sessions_limit: int = 0
    total_orbits: int = 0
    total_members: int = 0
    total_satellites: int = 0
    total_artifacts: int = 0
    members_by_role: dict[str, int] = Field(default_factory=dict)
    permissions: dict[str, Any] | None = None
    skills_bucket_secret_id: UUID | None = None


class OwnershipTransfer(BaseModel, BaseOrmConfig):
    email_delivery_failed: bool = False
    id: UUID
    organization_id: UUID
    organization_name: str
    sender_id: UUID
    sender_email: EmailStr
    recipient_id: UUID | None
    recipient_email: EmailStr
    status: str
    created_at: datetime
    expires_at: datetime


class OwnershipTransferCreate(BaseModel):
    member_id: UUID
