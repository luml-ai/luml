from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response

from luml.handlers.permissions import PermissionsHandler
from luml.infra.db import engine
from luml.repositories.agent_memory import AgentMemoryRepository
from luml.schemas.agent_memory import (
    AgentMemory,
    BackupSettings,
    CheckpointReceipt,
    MemoryTransfer,
    RestoreCheckpoint,
)
from luml.schemas.permissions import Action, Resource

memory = AgentMemoryRepository(engine)
permissions = PermissionsHandler()


async def require_agent_management(request: Request, organization_id: UUID) -> None:
    await permissions.check_permissions(
        organization_id, request.user.id, Resource.AGENT, Action.UPDATE
    )


profile_router = APIRouter(
    prefix="/{agent_id}/memory", dependencies=[Depends(require_agent_management)]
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
    receipt: CheckpointReceipt | None = None,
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
