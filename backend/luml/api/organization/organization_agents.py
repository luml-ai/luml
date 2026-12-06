from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status

from luml.handlers.agents import AgentHandler
from luml.infra.dependencies import UserAuthentication
from luml.infra.endpoint_responses import endpoint_responses
from luml.schemas.agent import Agent, AgentCreateIn, AgentPairingKey

agents_router = APIRouter(
    prefix="/{organization_id}/agents",
    dependencies=[Depends(UserAuthentication(["jwt", "api_key"]))],
    responses=endpoint_responses,
    tags=["organizations-agents"],
)
agent_handler = AgentHandler()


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
