from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints

from luml.schemas.base import BaseOrmConfig

type AgentCharacter = Literal["orbie", "lumen", "codie", "glimmer"]
type AgentColor = Literal["blue", "pink", "gold"]
type AgentStatus = Literal["not_paired", "online", "offline", "retired"]


class AgentCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00]+$"
        ),
    ]
    character: AgentCharacter
    color: AgentColor
    bucket_secret_id: UUID


class Agent(BaseModel, BaseOrmConfig):
    id: UUID
    organization_id: UUID
    name: str
    character: AgentCharacter
    color: AgentColor
    bucket_secret_id: UUID | None
    status: AgentStatus
    harness: str | None
    created_at: datetime


class AgentPairingKey(BaseModel):
    agent: Agent
    pairing_key: str
