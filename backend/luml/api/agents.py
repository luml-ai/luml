from fastapi import APIRouter, Depends, Request, status

from luml.handlers.agents import AgentHandler
from luml.infra.dependencies import UserAuthentication
from luml.schemas.agent import Agent, AgentDeclaration

agent_worker_router = APIRouter(
    prefix="/agents/v1",
    dependencies=[Depends(UserAuthentication(["agent"]))],
    tags=["agents-worker"],
)
agent_handler = AgentHandler()


@agent_worker_router.post("/pair")
async def pair(request: Request, declaration: AgentDeclaration) -> Agent:
    return await agent_handler.record_contact(request.user, declaration)


@agent_worker_router.post("/poll", status_code=status.HTTP_204_NO_CONTENT)
async def poll(request: Request) -> None:
    await agent_handler.record_contact(request.user)
