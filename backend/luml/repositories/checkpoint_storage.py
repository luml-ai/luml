import asyncio
import logging
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from luml.clients.base_storage_client import BaseStorageClient
from luml.clients.storage_factory import create_storage_client
from luml.infra.exceptions import ApplicationError, BucketConnectionError
from luml.models import AgentOrm, BucketSecretOrm

logger = logging.getLogger(__name__)


async def checkpoint_storage(
    session: AsyncSession, agent: AgentOrm
) -> BaseStorageClient:
    bucket = await session.scalar(
        select(BucketSecretOrm).where(
            BucketSecretOrm.id == agent.bucket_secret_id,
            BucketSecretOrm.organization_id == agent.organization_id,
        )
    )
    if bucket is None:
        raise ApplicationError("Bucket unavailable", 503)
    try:
        secret = bucket.to_bucket_secret()
        return create_storage_client(secret.type)(secret)  # ty: ignore[invalid-argument-type]
    except (BucketConnectionError, ValueError) as exc:
        raise ApplicationError("Bucket unavailable", 503) from exc


def restore_object(agent_id: UUID, message_id: UUID) -> str:
    return f"agent-memory/{agent_id}/restores/{message_id}"


async def revoke_restore(
    session: AsyncSession, agent: AgentOrm, message_id: UUID
) -> None:
    # Best effort: re-pairing, retiring and outcomes must not wait for the bucket.
    key = restore_object(agent.id, message_id)
    try:
        storage = await checkpoint_storage(session, agent)
        await asyncio.to_thread(storage.delete_object, key)
    except Exception:
        logger.warning("Could not remove restore copy %s", key, exc_info=True)
