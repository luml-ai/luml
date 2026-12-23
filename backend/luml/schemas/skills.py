from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from luml.schemas.agent import AgentCharacter, AgentColor
from luml.schemas.artifacts import Artifact, ArtifactStatus
from luml.schemas.storage import AzureUploadDetails, S3UploadDetails
from luml.schemas.tracks import Stage, StageUpsertIn


class SkillsBucketIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bucket_secret_id: UUID


class SkillsBucket(BaseModel):
    bucket_secret_id: UUID


class SkillAgent(BaseModel):
    agent_id: UUID
    name: str
    character: AgentCharacter
    color: AgentColor
    stage_id: UUID | None
    stage_name: str | None
    version_id: UUID | None
    version: int | None
    created_at: datetime


class Skill(BaseModel):
    id: UUID
    name: str
    description: str | None
    created_at: datetime
    updated_at: datetime
    total_versions: int
    latest_version: int | None
    stages: list[Stage]
    agents: list[SkillAgent]


class SkillVersion(BaseModel):
    id: UUID
    skill_id: UUID
    version: int
    stage_id: UUID | None
    stage_name: str | None
    added_by: str
    created_at: datetime
    artifact: Artifact
    used_by: list[SkillAgent]


class SkillCreated(BaseModel):
    skill: Skill
    version: SkillVersion
    upload_details: S3UploadDetails | AzureUploadDetails


class SkillVersionCreated(BaseModel):
    version: SkillVersion
    upload_details: S3UploadDetails | AzureUploadDetails


class SkillFileDeletion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    deleted: set[UUID] = Field(default_factory=set)
    failed: set[UUID] = Field(default_factory=set)


class AgentSkill(BaseModel):
    skill_id: UUID
    name: str
    description: str | None
    stage_id: UUID | None
    stage_name: str | None
    version_id: UUID | None
    version: int | None
    created_at: datetime


class SkillChoice(BaseModel):
    """Follow a stage or pin a version; neither keeps or picks the default."""

    model_config = ConfigDict(extra="forbid")

    stage_id: UUID | None = None
    version_id: UUID | None = None

    @model_validator(mode="after")
    def at_most_one(self) -> Self:
        if self.stage_id is not None and self.version_id is not None:
            raise ValueError("Follow a stage or pin a version, not both")
        return self


class SkillAgentIn(SkillChoice):
    agent_id: UUID


class SkillUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    stages: list[StageUpsertIn] | None = None
    expected_stage_ids: list[UUID] | None = None
    agents: list[SkillAgentIn] | None = None

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.expected_stage_ids is not None and self.stages is None:
            raise ValueError("expected_stage_ids requires stages")
        if self.agents is not None and len({a.agent_id for a in self.agents}) != len(
            self.agents
        ):
            raise ValueError("Each agent may be listed once")
        return self


class SkillVersionUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal[ArtifactStatus.UPLOADED, ArtifactStatus.UPLOAD_FAILED] | None = None
    stage_id: UUID | None = None


class AgentSkillGiveIn(SkillChoice):
    skill_id: UUID


class AgentSkillsGiveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skills: list[AgentSkillGiveIn] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def unique(self) -> Self:
        if len({s.skill_id for s in self.skills}) != len(self.skills):
            raise ValueError("Each skill may be listed once")
        return self


class AgentSkillChangeIn(SkillChoice):
    @model_validator(mode="after")
    def exactly_one(self) -> Self:
        if self.stage_id is None and self.version_id is None:
            raise ValueError("Give a stage to follow or a version to pin")
        return self
