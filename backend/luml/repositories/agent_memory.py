import asyncio
import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from luml.clients.azure_storage_client import AzureBlobClient
from luml.clients.base_storage_client import BaseStorageClient, StorageRange
from luml.constants import USE_MULTIPART_BYTES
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
from luml.repositories.checkpoint_storage import checkpoint_storage, restore_object
from luml.schemas.agent_memory import (
    AgentMemory,
    BackupSchedule,
    CheckpointReceipt,
    MemoryCheckpoint,
    MemoryErrorState,
    MemoryTransfer,
)

logger = logging.getLogger(__name__)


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


def checkpoint_keys(
    agent_id: UUID, checkpoint_id: UUID, digest: str
) -> tuple[str, str]:
    archive = f"agent-memory/{agent_id}/{checkpoint_id}/{digest}"
    return archive, f"{archive}.upload"


def checkpoint_parts(
    storage: BaseStorageClient, key: str, size: int, *, staged: bool
) -> list[StorageRange]:
    max_parts = 50000 if isinstance(storage, AzureBlobClient) else 10000
    part_size = max(USE_MULTIPART_BYTES, (size + max_parts - 1) // max_parts)
    parts = []
    for offset in range(0, size, part_size):
        split = staged and size > part_size
        parts.append(
            StorageRange(
                f"{key}.{offset}" if split else key,
                0 if split else offset,
                min(part_size, size - offset),
            )
        )
    return parts


async def copy_checkpoint(
    storage: BaseStorageClient, parts: list[StorageRange], destination: str
) -> None:
    try:
        if len(parts) == 1:
            await asyncio.to_thread(storage.copy_object, parts[0].key, destination)
        else:
            await asyncio.to_thread(storage.compose_checkpoint, parts, destination)
    except Exception as exc:
        raise ApplicationError("Bucket unavailable", 503) from exc


async def lock_checkpoint(session: AsyncSession, operation: UUID) -> None:
    # A slow bucket copy must not hold the agent lock and delay re-pairing.
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:operation, 0))"),
        {"operation": f"agent-memory/{operation}"},
    )


async def discard_object(storage: BaseStorageClient, key: str) -> None:
    try:
        await asyncio.to_thread(storage.delete_object, key)
    except Exception:
        logger.warning("Could not remove temporary checkpoint object %s", key)


async def pending_operation(
    session: AsyncSession, key_hash: str, message_id: UUID, *, lock: bool = True
) -> tuple[AgentOrm, AgentMessageOrm]:
    agent = await agent_for_key(session, key_hash, lock=lock)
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


async def restore_transfer(
    session: AsyncSession, key_hash: str, agent: AgentOrm, message: AgentMessageOrm
) -> MemoryTransfer:
    checkpoint = await get_checkpoint(
        session, agent, UUID(str(message.content["checkpoint_id"]))
    )
    receipt = CheckpointReceipt(size=checkpoint.size, sha256=checkpoint.sha256)
    storage = await checkpoint_storage(session, agent)
    message_id = message.id
    key = restore_object(agent.id, message_id)
    if not message.content.get("restore_granted"):
        archive, _ = checkpoint_keys(agent.id, checkpoint.id, receipt.sha256)
        await copy_checkpoint(
            storage, checkpoint_parts(storage, archive, receipt.size, staged=False), key
        )
        session.expire_all()
        try:
            _, message = await pending_operation(session, key_hash, message_id)
        except ApplicationError:
            await session.rollback()
            await discard_object(storage, key)
            raise
        message.content = {**message.content, "restore_granted": True}
    return MemoryTransfer(
        url=await storage.get_download_url(key),
        azure=isinstance(storage, AzureBlobClient),
        receipt=receipt,
    )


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
        self, key_hash: str, message_id: UUID, upload: CheckpointReceipt | None
    ) -> MemoryTransfer | None:
        async with self._get_session() as session, session.begin():
            await lock_checkpoint(session, message_id)
            agent, message = await pending_operation(
                session, key_hash, message_id, lock=False
            )
            try:
                if message.type == "memory restore":
                    return await restore_transfer(session, key_hash, agent, message)
                if await session.get(AgentCheckpointOrm, message_id) is not None:
                    return None
                if upload is None:
                    raise ApplicationError(
                        "A backup needs its archive size and checksum", 422
                    )
                storage = await checkpoint_storage(session, agent)
                _, key = checkpoint_keys(agent.id, message_id, upload.sha256)
                parts = checkpoint_parts(storage, key, upload.size, staged=True)
                azure = isinstance(storage, AzureBlobClient)
                if len(parts) == 1:
                    return MemoryTransfer(
                        url=await storage.get_upload_url(key), azure=azure
                    )
                return MemoryTransfer(
                    azure=azure,
                    parts=[await storage.get_upload_url(part.key) for part in parts],
                    part_size=parts[0].length,
                )
            except (BucketConnectionError, ValueError) as exc:
                raise ApplicationError("Bucket unavailable", 503) from exc

    async def record(
        self, key_hash: str, message_id: UUID, receipt: CheckpointReceipt
    ) -> None:
        async with self._get_session() as session, session.begin():
            await lock_checkpoint(session, message_id)
            agent, message = await pending_operation(
                session, key_hash, message_id, lock=False
            )
            if message.type != "memory backup":
                raise ApplicationError("A backup operation is required", 409)
            existing = await session.get(AgentCheckpointOrm, message_id)
            if existing is not None:
                if (existing.size, existing.sha256) != (receipt.size, receipt.sha256):
                    raise ApplicationError("Checkpoint already recorded", 409)
                return
            storage = await checkpoint_storage(session, agent)
            archive_key, upload_key = checkpoint_keys(
                agent.id, message_id, receipt.sha256
            )
            parts = checkpoint_parts(storage, upload_key, receipt.size, staged=True)
            await copy_checkpoint(storage, parts, archive_key)
            session.expire_all()
            try:
                agent, _ = await pending_operation(session, key_hash, message_id)
            except ApplicationError:
                await session.rollback()
                await discard_object(storage, archive_key)
                for part in parts:
                    await discard_object(storage, part.key)
                raise
            session.add(
                AgentCheckpointOrm(
                    id=message_id,
                    agent_id=agent.id,
                    harness=agent.harness,
                    **receipt.model_dump(),
                )
            )
        for part in parts:
            await discard_object(storage, part.key)
