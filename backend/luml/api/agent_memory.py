from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from luml.handlers.agents import AgentHandler
from luml.infra.db import engine
from luml.repositories.agent_memory import AgentMemoryRepository
from luml.schemas.agent_memory import (
    AgentMemory,
    BackupSettings,
    CheckpointReceipt,
    CheckpointUpload,
    MemoryTransfer,
    RestoreCheckpoint,
)

memory = AgentMemoryRepository(engine)
agent_handler = AgentHandler()


async def require_memory_permission(
    request: Request, organization_id: UUID, agent_id: UUID
) -> None:
    await agent_handler.require(request.user.id, organization_id, agent_id, "memory")


profile_router = APIRouter(
    prefix="/{agent_id}/memory", dependencies=[Depends(require_memory_permission)]
)
worker_router = APIRouter(prefix="/memory")


@profile_router.get("")
async def get_memory(organization_id: UUID, agent_id: UUID) -> AgentMemory:
    return await memory.profile(organization_id, agent_id)


@profile_router.put("", status_code=204)
async def set_backup(
    organization_id: UUID, agent_id: UUID, settings: BackupSettings
) -> None:
    await memory.configure(organization_id, agent_id, settings.schedule)


@profile_router.post("/backup", status_code=202)
async def retry_backup(organization_id: UUID, agent_id: UUID) -> None:
    await memory.request_operation(organization_id, agent_id)


@profile_router.post("/{checkpoint_id}/restore", status_code=202)
async def restore_checkpoint(
    organization_id: UUID,
    agent_id: UUID,
    checkpoint_id: UUID,
    confirmation: RestoreCheckpoint,
) -> None:
    await memory.request_operation(
        organization_id, agent_id, checkpoint_id, confirmation.confirmed_harness
    )


@worker_router.post(
    "/{message_id}/transfer",
    response_model=MemoryTransfer,
    responses={204: {"description": "Already uploaded"}},
)
async def transfer(
    request: Request,
    response: Response,
    message_id: UUID,
    receipt: CheckpointUpload | None = None,
) -> MemoryTransfer | Response:
    transfer = await memory.transfer(request.user.key_hash, message_id, receipt)
    if transfer is None:
        return Response(status_code=204)
    response.headers["Cache-Control"] = "no-store"
    return transfer


@worker_router.put("/{message_id}/checkpoint", status_code=204)
async def record_checkpoint(
    request: Request, message_id: UUID, receipt: CheckpointReceipt
) -> None:
    await memory.record(request.user.key_hash, message_id, receipt)
