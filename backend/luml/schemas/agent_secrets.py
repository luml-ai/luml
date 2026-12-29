from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
)

from luml.schemas.agent import AgentCharacter, AgentColor
from luml.schemas.orbit_secret import TagList

# A harness passes the name on as an environment variable.
SecretName = Annotated[
    str, Field(min_length=1, max_length=255, pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
]
SecretValue = Annotated[str, Field(min_length=1, max_length=8192)]


class SecretAgent(BaseModel):
    agent_id: UUID
    name: str
    character: AgentCharacter
    color: AgentColor
    retired: bool
    created_at: datetime


class OrganizationSecret(BaseModel):
    id: UUID
    name: str
    tags: list[str]
    agents: list[SecretAgent]
    created_at: datetime
    updated_at: datetime


class OwnSecret(BaseModel):
    id: UUID
    name: str
    tags: list[str]
    created_by: str
    created_at: datetime
    updated_at: datetime


class GivenSecret(BaseModel):
    secret_id: UUID
    name: str
    created_at: datetime


def _unique(ids: list[UUID] | None) -> list[UUID] | None:
    if ids is not None and len(set(ids)) != len(ids):
        raise ValueError("Each item may be listed once")
    return ids


class SecretCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: SecretName
    value: SecretValue
    tags: TagList = Field(default_factory=list)


class OrganizationSecretCreateIn(SecretCreateIn):
    agent_ids: list[UUID] = Field(default_factory=list, max_length=1000)

    _check_agents = field_validator("agent_ids")(_unique)


class SecretUpdateIn(BaseModel):
    """Omitted fields stay; a value given replaces the one kept."""

    model_config = ConfigDict(extra="forbid")

    name: SecretName | None = None
    value: SecretValue | None = None
    tags: TagList | None = None

    @field_validator("name", "value", "tags", mode="before")
    @classmethod
    def reject_null(cls, value: Any, info: ValidationInfo) -> Any:  # noqa: ANN401
        if value is None:
            raise ValueError(f"{info.field_name} cannot be null; omit it instead")
        return value


class OrganizationSecretUpdateIn(SecretUpdateIn):
    agent_ids: list[UUID] | None = Field(default=None, max_length=1000)

    _check_agents = field_validator("agent_ids")(_unique)


class AgentSecretsGiveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    secret_ids: list[UUID] = Field(min_length=1, max_length=100)

    _check_secrets = field_validator("secret_ids")(_unique)
