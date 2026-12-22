import json
from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    TypeAdapter,
    field_validator,
    model_validator,
)

from luml.infra.agent_transports import PRISMA_CLIENT
from luml.schemas.base import BaseOrmConfig
from luml.schemas.satellite import CapabilityEnvelope, CapabilityVersion

type AgentCharacter = Literal["orbie", "lumen", "codie", "glimmer"]
type AgentColor = Literal["blue", "pink", "gold"]
type AgentStatus = Literal["not_paired", "online", "offline", "retired"]
type AgentLevel = Literal["organization", "orbit", "personal"]
type AgentPermission = Literal[
    "edit",
    "role",
    "memory",
    "own_skills",
    "own_secrets",
    "pair",
    "update_client",
    "orbits",
    "retire",
    "delete",
]
type AgentName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00]+$"
    ),
]
type AgentLabel = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00]+$"
    ),
]
type AgentCapabilities = dict[str, dict[str, JsonValue]]
_version = TypeAdapter(CapabilityVersion)


class AgentDeclaration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    harness: AgentLabel
    llm: AgentLabel | None
    client_version: AgentLabel
    capabilities: AgentCapabilities

    @field_validator("capabilities")
    @classmethod
    def validate_capabilities(cls, value: AgentCapabilities) -> AgentCapabilities:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
        if len(encoded) > 65536:
            raise ValueError("Capabilities exceed 64 KiB")
        for name, details in value.items():
            if not name.strip():
                raise ValueError("A capability needs a name")
            if name in {"memory", "update"}:
                CapabilityEnvelope.model_validate(details)
            else:
                _version.validate_python(details.get("version"))
        return value


class AgentCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: AgentName
    character: AgentCharacter
    color: AgentColor
    bucket_secret_id: UUID
    level: AgentLevel = "organization"
    orbit_id: UUID | None = None
    user_id: UUID | None = None

    @model_validator(mode="after")
    def validate_owner(self) -> Self:
        if (self.orbit_id is not None) != (self.level == "orbit"):
            raise ValueError("orbit_id is required exactly for an orbit-level agent")
        if (self.user_id is not None) != (self.level == "personal"):
            raise ValueError("user_id is required exactly for a personal agent")
        return self


class AgentUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: AgentName | None = None
    character: AgentCharacter | None = None
    color: AgentColor | None = None
    role: str | None = None

    @field_validator("name", "character", "color", "role", mode="before")
    @classmethod
    def reject_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("Omit fields that should stay unchanged")
        return value

    @field_validator("role")
    @classmethod
    def validate_role(cls, value: str) -> str:
        if "\x00" in value or len(value.encode()) > 1024 * 1024:
            raise ValueError("Role must be text of at most 1 MiB without null bytes")
        return value


class AgentClientUpdate(BaseModel):
    status: Literal["available", "updating", "failed"]
    version: str
    reason: str | None = None


class Agent(BaseModel, BaseOrmConfig):
    id: UUID
    organization_id: UUID
    name: str
    character: AgentCharacter
    color: AgentColor
    bucket_secret_id: UUID | None
    status: AgentStatus
    harness: str | None
    llm: str | None
    client_version: str | None
    client_update: AgentClientUpdate | None
    capabilities: AgentCapabilities
    paired_at: datetime | None
    last_seen_at: datetime | None
    created_at: datetime
    level: AgentLevel
    owner_id: UUID | None
    owner_name: str | None
    permissions: list[AgentPermission] = Field(default_factory=list)
    transport: str = Field(default=PRISMA_CLIENT, exclude=True)
    gateway_pairing: str | None = Field(default=None, exclude=True, repr=False)


class SetupSkill(BaseModel):
    """A skill the agent gets; without `url` the agent keeps the copy it has."""

    skill_id: UUID
    name: str
    version: int
    url: str | None
    size: int | None


class SetupSecret(BaseModel):
    name: str
    value: str


class AgentSetup(Agent):
    role: str
    skills: list[SetupSkill] = Field(default_factory=list)
    secrets: list[SetupSecret] = Field(default_factory=list)


class AgentPairingKey(BaseModel):
    agent: Agent
    pairing_key: str


class AgentWorkToken(BaseModel):
    token: str
    organization_id: UUID
    orbit_id: UUID
