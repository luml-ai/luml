from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, Request, Response, status

from luml.api.agent_memory import profile_router as memory_profile_router
from luml.handlers.agents import AgentHandler
from luml.handlers.orbits import OrbitHandler
from luml.infra.dependencies import UserAuthentication
from luml.infra.endpoint_responses import endpoint_responses
from luml.schemas.agent import Agent, AgentCreateIn, AgentPairingKey, AgentUpdateIn
from luml.schemas.artifacts import ArtifactDeleteURL
from luml.schemas.orbit import AgentOrbit
from luml.schemas.skills import SkillFileDeletion

agents_router = APIRouter(
    prefix="/{organization_id}/agents",
    dependencies=[Depends(UserAuthentication(["jwt", "api_key"]))],
    responses=endpoint_responses,
    tags=["organizations-agents"],
)
agents_router.include_router(memory_profile_router)
agent_handler = AgentHandler()
orbit_handler = OrbitHandler()


@agents_router.get("")
async def list_agents(request: Request, organization_id: UUID) -> list[Agent]:
    return await agent_handler.list_agents(request.user.id, organization_id)


@agents_router.post("", status_code=status.HTTP_201_CREATED)
async def create_agent(
    request: Request, response: Response, organization_id: UUID, data: AgentCreateIn
) -> AgentPairingKey:
    response.headers["Cache-Control"] = "no-store"
    return await agent_handler.create_agent(request.user.id, organization_id, data)


@agents_router.post("/{agent_id}/regenerate-key")
async def regenerate_key(
    request: Request, response: Response, organization_id: UUID, agent_id: UUID
) -> AgentPairingKey:
    response.headers["Cache-Control"] = "no-store"
    return await agent_handler.regenerate_key(
        request.user.id, organization_id, agent_id
    )


@agents_router.get("/{agent_id}")
async def get_agent(request: Request, organization_id: UUID, agent_id: UUID) -> Agent:
    return await agent_handler.get_agent(request.user.id, organization_id, agent_id)


@agents_router.patch("/{agent_id}")
async def update_agent(
    request: Request, organization_id: UUID, agent_id: UUID, data: AgentUpdateIn
) -> Agent:
    return await agent_handler.update_agent(
        request.user.id, organization_id, agent_id, data
    )


@agents_router.get("/{agent_id}/role")
async def get_role(request: Request, organization_id: UUID, agent_id: UUID) -> str:
    return await agent_handler.get_role(request.user.id, organization_id, agent_id)


@agents_router.post("/{agent_id}/update-client")
async def update_client(
    request: Request,
    organization_id: UUID,
    agent_id: UUID,
    version: Annotated[str, Body(embed=True, min_length=1, max_length=64)],
) -> Agent:
    return await agent_handler.update_client(
        request.user.id, organization_id, agent_id, version
    )


@agents_router.get("/{agent_id}/orbits")
async def get_agent_orbits(
    request: Request, organization_id: UUID, agent_id: UUID
) -> list[AgentOrbit]:
    return await orbit_handler.get_agent_orbits(
        request.user.id, organization_id, agent_id
    )


@agents_router.post("/{agent_id}/re-pair")
async def re_pair(
    request: Request, response: Response, organization_id: UUID, agent_id: UUID
) -> AgentPairingKey:
    response.headers["Cache-Control"] = "no-store"
    return await agent_handler.regenerate_key(
        request.user.id, organization_id, agent_id, re_pair=True
    )


@agents_router.post("/{agent_id}/retire")
async def retire_agent(
    request: Request, organization_id: UUID, agent_id: UUID
) -> Agent:
    return await agent_handler.retire(request.user.id, organization_id, agent_id)


@agents_router.post("/{agent_id}/delete-urls")
async def agent_delete_urls(
    request: Request, organization_id: UUID, agent_id: UUID
) -> list[ArtifactDeleteURL]:
    return await agent_handler.delete_urls(request.user.id, organization_id, agent_id)


@agents_router.delete("/{agent_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_agent(
    request: Request,
    organization_id: UUID,
    agent_id: UUID,
    deletion: Annotated[SkillFileDeletion, Body(default_factory=SkillFileDeletion)],
) -> None:
    await agent_handler.delete(request.user.id, organization_id, agent_id, deletion)
