import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager, suppress
from hmac import compare_digest
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    HTTPException,
    Request,
    Response,
    status,
)

from luml.api.agent_memory import worker_router as memory_worker_router
from luml.handlers.agents import AgentHandler
from luml.infra.agent_gateway import GatewayConnection, gateway_connection
from luml.infra.db import engine
from luml.infra.dependencies import UserAuthentication
from luml.repositories.agent_messages import AgentMessageQueue
from luml.schemas.agent import Agent, AgentDeclaration, AgentSetup, AgentWorkToken
from luml.schemas.agent_message import AgentMessage, MessageConfirmation
from luml.settings import config

message_queue = AgentMessageQueue(engine)
logger = logging.getLogger(__name__)
MAINTENANCE_INTERVAL_SECONDS = 30


async def _maintain_messages() -> None:
    while True:
        await asyncio.sleep(MAINTENANCE_INTERVAL_SECONDS)
        try:
            await message_queue.maintain()
        except Exception:
            logger.exception("Agent queue maintenance failed")


@asynccontextmanager
async def _queue_lifespan(app: FastAPI) -> AsyncGenerator[None]:
    maintenance = asyncio.create_task(_maintain_messages())
    try:
        yield
    finally:
        maintenance.cancel()
        with suppress(asyncio.CancelledError):
            await maintenance


agent_worker_router = APIRouter(
    prefix="/pct/v1",
    dependencies=[Depends(UserAuthentication(["agent"]))],
    tags=["agents-worker"],
    lifespan=_queue_lifespan,
)
agent_worker_router.include_router(memory_worker_router)
agent_handler = AgentHandler()
gateway_router = APIRouter(prefix="/pct/v1/gateway", tags=["agents-gateway"])
agent_work_router = APIRouter(
    prefix="/agents/v1",
    dependencies=[Depends(UserAuthentication(["agent"]))],
    tags=["agents-worker"],
)


async def require_gateway_secret(request: Request) -> None:
    secret = config.AGENT_GATEWAY_SECRET
    supplied = request.headers.get("X-Agent-Gateway-Secret", "").encode()
    if not secret or not compare_digest(supplied, secret.get_secret_value().encode()):
        raise HTTPException(401)


@gateway_router.post(
    "/identities/{agent_id}",
    status_code=204,
    dependencies=[Depends(require_gateway_secret)],
)
async def check_gateway_identity(agent_id: UUID, pairing: str) -> None:
    if not await agent_handler.matches_pairing(agent_id, pairing):
        raise HTTPException(404)


@agent_worker_router.post("/pair")
async def pair(request: Request, declaration: AgentDeclaration) -> Agent:
    return await agent_handler.pair(request.user, declaration)


@agent_worker_router.get("/setup")
async def setup(request: Request, response: Response) -> AgentSetup:
    response.headers["Cache-Control"] = "no-store"
    return await agent_handler.get_setup(request.user)


@agent_worker_router.get(
    "/gateway",
    response_model=GatewayConnection,
    responses={204: {"description": "Polling only"}},
)
async def gateway(request: Request, response: Response) -> GatewayConnection | Response:
    agent = await agent_handler.paired_agent(request.user)
    connection = gateway_connection(
        agent.id, agent.organization_id, request.user.key_hash
    )
    if connection is None:
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    response.headers["Cache-Control"] = "no-store"
    return connection


@agent_worker_router.post(
    "/poll",
    response_model=list[AgentMessage],
    responses={204: {"description": "Queue empty"}},
)
async def poll(request: Request) -> list[AgentMessage] | Response:
    messages = await message_queue.poll(request.user)
    return messages or Response(status_code=status.HTTP_204_NO_CONTENT)


@agent_worker_router.post(
    "/messages/{message_id}/confirm", status_code=status.HTTP_204_NO_CONTENT
)
async def confirm(
    request: Request, message_id: UUID, confirmation: MessageConfirmation
) -> None:
    await message_queue.confirm(request.user, message_id, confirmation)


@agent_work_router.post("/work/{work_id}/token")
async def work_token(
    request: Request, work_id: UUID, response: Response
) -> AgentWorkToken:
    response.headers["Cache-Control"] = "no-store"
    return await agent_handler.issue_work_token(request.user, work_id)
