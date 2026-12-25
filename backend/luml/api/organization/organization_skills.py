from collections.abc import Callable
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Query, Request, status

from luml.handlers.skills import SkillHandler
from luml.infra.dependencies import UserAuthentication
from luml.infra.endpoint_responses import endpoint_responses
from luml.repositories.skills import SkillScope
from luml.schemas.artifacts import ArtifactDeleteURL, ArtifactIn
from luml.schemas.skills import (
    AgentSkill,
    AgentSkillChangeIn,
    AgentSkillsGiveIn,
    Skill,
    SkillCreated,
    SkillFileDeletion,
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
organization_skills_router = APIRouter(prefix="/skills")
own_skills_router = APIRouter(prefix="/agents/{agent_id}/own-skills")
skill_handler = SkillHandler()
VersionIds = Annotated[list[UUID], Query(min_length=1, max_length=100)]
Deletion = Annotated[SkillFileDeletion, Body(default_factory=SkillFileDeletion)]


def organization_scope(organization_id: UUID) -> SkillScope:
    return SkillScope(organization_id)


def own_scope(organization_id: UUID, agent_id: UUID) -> SkillScope:
    return SkillScope(organization_id, agent_id)


def _add_delete_routes(router: APIRouter, scope_of: Callable[..., SkillScope]) -> None:
    Scope = Annotated[SkillScope, Depends(scope_of)]  # noqa: N806

    @router.post("/{skill_id}/delete-urls")
    async def skill_delete_urls(
        request: Request, scope: Scope, skill_id: UUID
    ) -> list[ArtifactDeleteURL]:
        return await skill_handler.delete_urls(request.user.id, scope, skill_id)

    @router.delete("/{skill_id}", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_skill(
        request: Request, scope: Scope, skill_id: UUID, deletion: Deletion
    ) -> None:
        await skill_handler.delete_skill(request.user.id, scope, skill_id, deletion)

    @router.post("/{skill_id}/versions/delete-urls")
    async def skill_version_delete_urls(
        request: Request, scope: Scope, skill_id: UUID, version_ids: VersionIds
    ) -> list[ArtifactDeleteURL]:
        return await skill_handler.delete_urls(
            request.user.id, scope, skill_id, version_ids
        )

    @router.delete("/{skill_id}/versions", status_code=status.HTTP_204_NO_CONTENT)
    async def delete_skill_versions(
        request: Request,
        scope: Scope,
        skill_id: UUID,
        version_ids: VersionIds,
        deletion: Deletion,
    ) -> None:
        await skill_handler.delete_skill(
            request.user.id, scope, skill_id, deletion, version_ids
        )


def _add_skill_routes(router: APIRouter, scope_of: Callable[..., SkillScope]) -> None:
    """The routes a skill has wherever it is: in the organization or of an agent."""
    Scope = Annotated[SkillScope, Depends(scope_of)]  # noqa: N806

    @router.post("", status_code=status.HTTP_201_CREATED)
    async def create_skill(
        request: Request, scope: Scope, artifact: ArtifactIn
    ) -> SkillCreated:
        return await skill_handler.create_skill(request.user.id, scope, artifact)

    @router.get("/{skill_id}")
    async def get_skill(request: Request, scope: Scope, skill_id: UUID) -> Skill:
        return await skill_handler.get_skill(request.user.id, scope, skill_id)

    @router.get("/{skill_id}/versions")
    async def list_skill_versions(
        request: Request, scope: Scope, skill_id: UUID
    ) -> list[SkillVersion]:
        return await skill_handler.list_versions(request.user.id, scope, skill_id)

    @router.post("/{skill_id}/versions", status_code=status.HTTP_201_CREATED)
    async def add_skill_version(
        request: Request, scope: Scope, skill_id: UUID, artifact: ArtifactIn
    ) -> SkillVersionCreated:
        return await skill_handler.add_version(
            request.user.id, scope, skill_id, artifact
        )

    @router.get("/{skill_id}/versions/{version_id}")
    async def get_skill_version(
        request: Request, scope: Scope, skill_id: UUID, version_id: UUID
    ) -> SkillVersion:
        return await skill_handler.get_version(
            request.user.id, scope, skill_id, version_id
        )

    @router.patch("/{skill_id}/versions/{version_id}")
    async def update_skill_version(
        request: Request,
        scope: Scope,
        skill_id: UUID,
        version_id: UUID,
        data: SkillVersionUpdateIn,
    ) -> SkillVersion:
        return await skill_handler.update_version(
            request.user.id, scope, skill_id, version_id, data
        )

    @router.get("/{skill_id}/versions/{version_id}/download-url")
    async def get_skill_version_download_url(
        request: Request, scope: Scope, skill_id: UUID, version_id: UUID
    ) -> dict[str, str]:
        url = await skill_handler.download_url(
            request.user.id, scope, skill_id, version_id
        )
        return {"url": url}


@organization_skills_router.put("/bucket")
async def choose_skills_bucket(
    request: Request, organization_id: UUID, data: SkillsBucketIn
) -> SkillsBucket:
    await skill_handler.choose_bucket(
        request.user.id, organization_id, data.bucket_secret_id
    )
    return SkillsBucket(bucket_secret_id=data.bucket_secret_id)


@organization_skills_router.get("")
async def list_skills(request: Request, organization_id: UUID) -> list[Skill]:
    return await skill_handler.list_skills(request.user.id, organization_id)


@organization_skills_router.patch("/{skill_id}")
async def update_skill(
    request: Request, organization_id: UUID, skill_id: UUID, data: SkillUpdateIn
) -> Skill:
    return await skill_handler.update_skill(
        request.user.id, organization_id, skill_id, data
    )


_add_delete_routes(organization_skills_router, organization_scope)
_add_skill_routes(organization_skills_router, organization_scope)


@own_skills_router.get("")
async def list_own_skills(
    request: Request, organization_id: UUID, agent_id: UUID
) -> list[AgentSkill]:
    return await skill_handler.list_own_skills(
        request.user.id, organization_id, agent_id
    )


@own_skills_router.patch("/{skill_id}")
async def change_own_skill(
    request: Request,
    organization_id: UUID,
    agent_id: UUID,
    skill_id: UUID,
    data: AgentSkillChangeIn,
) -> AgentSkill:
    return await skill_handler.change_own(
        request.user.id, organization_id, agent_id, skill_id, data
    )


_add_delete_routes(own_skills_router, own_scope)
_add_skill_routes(own_skills_router, own_scope)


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


skills_router.include_router(organization_skills_router)
skills_router.include_router(own_skills_router)
