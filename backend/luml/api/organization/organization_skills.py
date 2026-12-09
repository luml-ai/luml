from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status

from luml.handlers.skills import SkillHandler
from luml.infra.dependencies import UserAuthentication
from luml.infra.endpoint_responses import endpoint_responses
from luml.schemas.artifacts import ArtifactIn
from luml.schemas.skills import (
    AgentSkill,
    AgentSkillChangeIn,
    AgentSkillsGiveIn,
    Skill,
    SkillCreated,
    SkillsBucket,
    SkillsBucketIn,
    SkillUpdateIn,
    SkillVersion,
    SkillVersionCreated,
    SkillVersionUpdateIn,
)

skills_router = APIRouter(
    prefix="/{organization_id}",
    dependencies=[Depends(UserAuthentication(["jwt", "api_key"]))],
    responses=endpoint_responses,
    tags=["organizations-skills"],
)
skill_handler = SkillHandler()


@skills_router.put("/skills/bucket")
async def choose_skills_bucket(
    request: Request, organization_id: UUID, data: SkillsBucketIn
) -> SkillsBucket:
    await skill_handler.choose_bucket(
        request.user.id, organization_id, data.bucket_secret_id
    )
    return SkillsBucket(bucket_secret_id=data.bucket_secret_id)


@skills_router.get("/skills")
async def list_skills(request: Request, organization_id: UUID) -> list[Skill]:
    return await skill_handler.list_skills(request.user.id, organization_id)


@skills_router.post("/skills", status_code=status.HTTP_201_CREATED)
async def create_skill(
    request: Request, organization_id: UUID, artifact: ArtifactIn
) -> SkillCreated:
    return await skill_handler.create_skill(request.user.id, organization_id, artifact)


@skills_router.get("/skills/{skill_id}")
async def get_skill(request: Request, organization_id: UUID, skill_id: UUID) -> Skill:
    return await skill_handler.get_skill(request.user.id, organization_id, skill_id)


@skills_router.patch("/skills/{skill_id}")
async def update_skill(
    request: Request, organization_id: UUID, skill_id: UUID, data: SkillUpdateIn
) -> Skill:
    return await skill_handler.update_skill(
        request.user.id, organization_id, skill_id, data
    )


@skills_router.delete("/skills/{skill_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_skill(request: Request, organization_id: UUID, skill_id: UUID) -> None:
    await skill_handler.delete_skill(request.user.id, organization_id, skill_id)


@skills_router.get("/skills/{skill_id}/versions")
async def list_skill_versions(
    request: Request, organization_id: UUID, skill_id: UUID
) -> list[SkillVersion]:
    return await skill_handler.list_versions(request.user.id, organization_id, skill_id)


@skills_router.post("/skills/{skill_id}/versions", status_code=status.HTTP_201_CREATED)
async def add_skill_version(
    request: Request, organization_id: UUID, skill_id: UUID, artifact: ArtifactIn
) -> SkillVersionCreated:
    return await skill_handler.add_version(
        request.user.id, organization_id, skill_id, artifact
    )


@skills_router.delete(
    "/skills/{skill_id}/versions", status_code=status.HTTP_204_NO_CONTENT
)
async def delete_skill_versions(
    request: Request,
    organization_id: UUID,
    skill_id: UUID,
    version_ids: Annotated[list[UUID], Query(min_length=1, max_length=100)],
) -> None:
    await skill_handler.delete_versions(
        request.user.id, organization_id, skill_id, version_ids
    )


@skills_router.get("/skills/{skill_id}/versions/{version_id}")
async def get_skill_version(
    request: Request, organization_id: UUID, skill_id: UUID, version_id: UUID
) -> SkillVersion:
    return await skill_handler.get_version(
        request.user.id, organization_id, skill_id, version_id
    )


@skills_router.patch("/skills/{skill_id}/versions/{version_id}")
async def update_skill_version(
    request: Request,
    organization_id: UUID,
    skill_id: UUID,
    version_id: UUID,
    data: SkillVersionUpdateIn,
) -> SkillVersion:
    return await skill_handler.update_version(
        request.user.id, organization_id, skill_id, version_id, data
    )


@skills_router.get("/skills/{skill_id}/versions/{version_id}/download-url")
async def get_skill_version_download_url(
    request: Request, organization_id: UUID, skill_id: UUID, version_id: UUID
) -> dict[str, str]:
    url = await skill_handler.download_url(
        request.user.id, organization_id, skill_id, version_id
    )
    return {"url": url}


@skills_router.get("/agents/{agent_id}/skills")
async def list_agent_skills(
    request: Request, organization_id: UUID, agent_id: UUID
) -> list[AgentSkill]:
    return await skill_handler.list_agent_skills(
        request.user.id, organization_id, agent_id
    )


@skills_router.post("/agents/{agent_id}/skills")
async def give_agent_skills(
    request: Request, organization_id: UUID, agent_id: UUID, data: AgentSkillsGiveIn
) -> list[AgentSkill]:
    return await skill_handler.give(request.user.id, organization_id, agent_id, data)


@skills_router.patch("/agents/{agent_id}/skills/{skill_id}")
async def change_agent_skill(
    request: Request,
    organization_id: UUID,
    agent_id: UUID,
    skill_id: UUID,
    data: AgentSkillChangeIn,
) -> AgentSkill:
    return await skill_handler.change(
        request.user.id, organization_id, agent_id, skill_id, data
    )


@skills_router.delete(
    "/agents/{agent_id}/skills/{skill_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def take_agent_skill(
    request: Request, organization_id: UUID, agent_id: UUID, skill_id: UUID
) -> None:
    await skill_handler.take(request.user.id, organization_id, agent_id, skill_id)
