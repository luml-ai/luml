import json
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    JsonValue,
    StringConstraints,
    TypeAdapter,
    field_validator,
)

from luml.schemas.base import BaseOrmConfig
from luml.schemas.satellite import CapabilityEnvelope, CapabilityVersion

type AgentCharacter = Literal["orbie", "lumen", "codie", "glimmer"]
type AgentColor = Literal["blue", "pink", "gold"]
type AgentStatus = Literal["not_paired", "online", "offline", "retired"]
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


class AgentSetup(Agent):
    role: str


class AgentPairingKey(BaseModel):
    agent: Agent
    pairing_key: str
