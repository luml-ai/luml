from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from luml.clients.azure_storage_client import AzureBlobClient
from luml.infra import agent_transports
from luml.infra.agent_transports import AgentTarget
from luml.infra.exceptions import ApplicationError, BucketConnectionError, NotFoundError
from luml.models import AgentCheckpointOrm, AgentMessageOrm, AgentOrm, BucketSecretOrm
from luml.repositories.agent_access import (
    agent_for_key,
    organization_agent,
    require_active,
)
from luml.repositories.agent_messages import (
    cancel_memory_operation,
    expired_messages,
    stage_memory_operation,
)
from luml.repositories.base import RepositoryBase
from luml.repositories.checkpoint_storage import checkpoint_storage
from luml.schemas.agent_memory import (
    AgentMemory,
    BackupSchedule,
    CheckpointReceipt,
    CheckpointUpload,
    MemoryCheckpoint,
    MemoryErrorState,
    MemoryTransfer,
    RestoreReceipt,
)


def require_memory(agent: AgentOrm) -> None:
    require_active(agent)
    if not agent.supports_memory:
        raise ApplicationError("Agent does not support memory checkpoints", 409)


def current_error(agent: AgentOrm) -> MemoryErrorState | None:
    if agent.bucket_secret_id is None:
        return "bucket_unavailable"
    return agent.memory_error


def bucket_recently_unavailable(agent: AgentOrm) -> bool:
    return agent.bucket_secret_id is None or (
        agent.memory_error == "bucket_unavailable"
        and agent.memory_error_at is not None
        and datetime.now(UTC) - agent.memory_error_at < timedelta(minutes=1)
    )


async def get_checkpoint(
    session: AsyncSession, agent: AgentOrm, checkpoint_id: UUID
) -> AgentCheckpointOrm:
    checkpoint = await session.get(AgentCheckpointOrm, checkpoint_id)
    if checkpoint is None or checkpoint.agent_id != agent.id:
        raise NotFoundError("Checkpoint not found")
    return checkpoint


def checkpoint_key(agent_id: UUID, checkpoint_id: UUID, digest: str) -> str:
    return f"agent-memory/{agent_id}/{checkpoint_id}/{digest}"


async def pending_operation(
    session: AsyncSession, key_hash: str, message_id: UUID
) -> tuple[AgentOrm, AgentMessageOrm]:
    agent = await agent_for_key(session, key_hash)
    require_memory(agent)
    message = (
        await session.scalar(
            select(AgentMessageOrm).where(
                AgentMessageOrm.id == message_id,
                AgentMessageOrm.agent_id == agent.id,
                AgentMessageOrm.confirmed_at.is_(None),
                AgentMessageOrm.handed_out_at.is_not(None)
                | ~expired_messages(datetime.now(UTC)),
            )
        )
        if agent.memory_message_id == message_id
        else None
    )
    if message is None:
        raise NotFoundError("Memory operation is no longer pending")
    return agent, message


class AgentMemoryRepository(RepositoryBase):
    async def profile(self, org_id: UUID, agent_id: UUID) -> AgentMemory:
        async with self._get_session() as session:
            agent = await organization_agent(session, org_id, agent_id)
            bucket_name = await session.scalar(
                select(BucketSecretOrm.bucket_name).where(
                    BucketSecretOrm.id == agent.bucket_secret_id,
                    BucketSecretOrm.organization_id == org_id,
                )
            )
            rows = await session.scalars(
                select(AgentCheckpointOrm)
                .where(AgentCheckpointOrm.agent_id == agent_id)
                .order_by(
                    AgentCheckpointOrm.taken_at.desc(), AgentCheckpointOrm.id.desc()
                )
            )
            return AgentMemory(
                schedule=agent.backup_schedule
                if agent.supports_memory
                and agent.paired_at
                and agent.retired_at is None
                else None,
                bucket=bucket_name,
                pending=agent.memory_message_id is not None,
                error=current_error(agent),
                checkpoints=[
                    MemoryCheckpoint(
                        id=r.id,
                        taken_at=r.taken_at,
                        size=r.size,
                        harness=r.harness,
                        possibly_incompatible=r.harness != agent.harness,
                    )
                    for r in rows
                ],
            )

    async def configure(
        self, org_id: UUID, agent_id: UUID, schedule: BackupSchedule | None
    ) -> None:
        async with self._get_session() as session, session.begin():
            agent = await organization_agent(session, org_id, agent_id, lock=True)
            require_memory(agent)
            if schedule == agent.backup_schedule:
                return
            agent.backup_schedule = schedule
            agent.advance_backup_schedule(datetime.now(UTC))
            if agent.memory_error == "bucket_unavailable":
                agent.memory_error = None
                agent.memory_error_at = None
            if schedule is None and agent.memory_message_id is not None:
                pending = await session.get(AgentMessageOrm, agent.memory_message_id)
                if pending and pending.type == "memory backup":
                    await cancel_memory_operation(session, agent)

    async def request_operation(
        self,
        org_id: UUID,
        agent_id: UUID,
        checkpoint_id: UUID | None = None,
        confirmed_harness: str | None = None,
    ) -> None:
        async with self._get_session() as session, session.begin():
            agent = await organization_agent(session, org_id, agent_id, lock=True)
            require_memory(agent)
            if checkpoint_id is not None:
                checkpoint = await get_checkpoint(session, agent, checkpoint_id)
                if not await agent_transports.reachable(agent):
                    raise ApplicationError("Agent is offline", 409)
                if bucket_recently_unavailable(agent):
                    raise ApplicationError("Bucket unavailable", 409)
                if (
                    checkpoint.harness != agent.harness
                    and confirmed_harness != agent.harness
                ):
                    raise ApplicationError(
                        "Confirm restoring memory from a different harness", 409
                    )
            elif agent.backup_schedule is None or agent.memory_error != "backup_failed":
                raise ApplicationError("No failed backup to retry", 409)
            await stage_memory_operation(session, agent, checkpoint_id)
            target = AgentTarget.of(agent)
        await agent_transports.wake(target)

    async def transfer(
        self, key_hash: str, message_id: UUID, upload: CheckpointUpload | None
    ) -> MemoryTransfer | None:
        async with self._get_session() as session, session.begin():
            agent, message = await pending_operation(session, key_hash, message_id)
            if message.type == "memory backup":
                if await session.get(AgentCheckpointOrm, message_id) is not None:
                    return None
                if upload is None:
                    raise ApplicationError(
                        "A backup needs its archive size and checksum", 422
                    )
            elif upload is not None:
                raise ApplicationError("A backup operation is required", 409)

            storage = await checkpoint_storage(session, agent)
            azure = isinstance(storage, AzureBlobClient)
            try:
                if upload is None:
                    checkpoint = await get_checkpoint(
                        session, agent, UUID(str(message.content["checkpoint_id"]))
                    )
                    key = checkpoint_key(agent.id, checkpoint.id, checkpoint.sha256)
                    storage.use_short_expiry()
                    return MemoryTransfer(
                        url=await storage.get_download_url(key),
                        azure=azure,
                        receipt=RestoreReceipt(
                            size=checkpoint.size, sha256=checkpoint.sha256
                        ),
                    )

                key = checkpoint_key(agent.id, message_id, upload.sha256)
                if upload.upload_id is None:
                    details = await storage.create_upload(key, upload.size)
                    if details.url is not None:
                        return MemoryTransfer(
                            url=details.url, multipart=details.multipart, azure=azure
                        )
                elif azure or not storage.should_use_multipart(upload.size):
                    raise ApplicationError("Unexpected multipart upload ID", 422)

                multipart = await storage.create_multipart_upload(
                    key, upload.size, upload.upload_id
                )
                return MemoryTransfer(
                    azure=azure,
                    multipart=True,
                    parts=multipart.parts,
                    complete_url=multipart.complete_url,
                )
            except (BucketConnectionError, ValueError) as exc:
                raise ApplicationError("Bucket unavailable", 503) from exc

    async def record(
        self, key_hash: str, message_id: UUID, receipt: CheckpointReceipt
    ) -> None:
        async with self._get_session() as session, session.begin():
            agent, message = await pending_operation(session, key_hash, message_id)
            if message.type != "memory backup":
                raise ApplicationError("A backup operation is required", 409)
            existing = await session.get(AgentCheckpointOrm, message_id)
            if existing is not None:
                if (existing.size, existing.sha256) != (receipt.size, receipt.sha256):
                    raise ApplicationError("Checkpoint already recorded", 409)
                return
            session.add(
                AgentCheckpointOrm(
                    id=message_id,
                    agent_id=agent.id,
                    harness=agent.harness,
                    **receipt.model_dump(),
                )
            )
