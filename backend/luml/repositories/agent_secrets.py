from collections import defaultdict
from collections.abc import Collection
from uuid import UUID

from fastapi import status
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from luml.infra.encryption import decrypt, encrypt
from luml.infra.exceptions import ApplicationError, NotFoundError
from luml.models import AgentOrm, AgentSecretGrantOrm, AgentSecretOrm
from luml.repositories.base import RepositoryBase, violates
from luml.repositories.skills import Wake, setup_changed, wake
from luml.schemas.agent_secrets import (
    GivenSecret,
    OrganizationSecret,
    OrganizationSecretCreateIn,
    OrganizationSecretUpdateIn,
    OwnSecret,
    SecretAgent,
    SecretCreateIn,
    SecretUpdateIn,
)

NAME_CONSTRAINTS = ("uq_agent_secrets_organization_name", "uq_agent_secrets_agent_name")


async def _lock_agent(
    session: AsyncSession, organization_id: UUID, agent_id: UUID
) -> AgentOrm:
    agent = await session.scalar(
        select(AgentOrm)
        .where(AgentOrm.organization_id == organization_id, AgentOrm.id == agent_id)
        .with_for_update()
    )
    if agent is None:
        raise NotFoundError("Agent not found")
    return agent


async def _lock_agents(
    session: AsyncSession, organization_id: UUID, agent_ids: Collection[UUID]
) -> dict[UUID, AgentOrm]:
    agents = (
        await session.scalars(
            select(AgentOrm)
            .where(
                AgentOrm.organization_id == organization_id,
                AgentOrm.id.in_(agent_ids),
            )
            .order_by(AgentOrm.id)
            .with_for_update()
        )
    ).all()
    if len(agents) != len(set(agent_ids)):
        raise NotFoundError("Agent not found")
    return {agent.id: agent for agent in agents}


def _require_active(agent: AgentOrm) -> None:
    if agent.retired_at is not None:
        raise ApplicationError(
            f"{agent.name} is retired; its secrets are read only",
            status.HTTP_409_CONFLICT,
        )


def _require_receiver(agent: AgentOrm) -> None:
    _require_active(agent)
    if not agent.supports_secrets:
        raise ApplicationError(
            f"{agent.name} did not declare secrets", status.HTTP_409_CONFLICT
        )


async def _lock_organization_secrets(
    session: AsyncSession, organization_id: UUID, secret_ids: Collection[UUID]
) -> dict[UUID, AgentSecretOrm]:
    secrets = (
        await session.scalars(
            select(AgentSecretOrm)
            .where(
                AgentSecretOrm.organization_id == organization_id,
                AgentSecretOrm.agent_id.is_(None),
                AgentSecretOrm.id.in_(secret_ids),
            )
            .order_by(AgentSecretOrm.id)
            .with_for_update()
        )
    ).all()
    if len(secrets) != len(set(secret_ids)):
        raise NotFoundError("Secret not found")
    return {secret.id: secret for secret in secrets}


async def _lock_own_secret(
    session: AsyncSession, agent_id: UUID, secret_id: UUID
) -> AgentSecretOrm:
    secret = await session.scalar(
        select(AgentSecretOrm)
        .where(AgentSecretOrm.agent_id == agent_id, AgentSecretOrm.id == secret_id)
        .with_for_update()
    )
    if secret is None:
        raise NotFoundError("Secret not found")
    return secret


async def _holders(session: AsyncSession, secret_id: UUID) -> dict[UUID, AgentOrm]:
    return {
        agent.id: agent
        for agent in await session.scalars(
            select(AgentOrm)
            .join(AgentSecretGrantOrm, AgentSecretGrantOrm.agent_id == AgentOrm.id)
            .where(AgentSecretGrantOrm.secret_id == secret_id)
        )
    }


async def _refuse_given_name(session: AsyncSession, agent: AgentOrm, name: str) -> None:
    given = await session.scalar(
        select(AgentSecretOrm.id)
        .join(AgentSecretGrantOrm, AgentSecretGrantOrm.secret_id == AgentSecretOrm.id)
        .where(AgentSecretGrantOrm.agent_id == agent.id, AgentSecretOrm.name == name)
    )
    if given is not None:
        raise ApplicationError(
            f"The organization gave {agent.name} a secret named {name}",
            status.HTTP_409_CONFLICT,
        )


async def _flush_named(session: AsyncSession, owner: str, name: str) -> None:
    try:
        await session.flush()
    except IntegrityError as error:
        if any(violates(error, constraint) for constraint in NAME_CONSTRAINTS):
            raise ApplicationError(
                f"{owner} already has a secret named {name}",
                status.HTTP_409_CONFLICT,
            ) from error
        raise


def _apply_update(secret: AgentSecretOrm, data: SecretUpdateIn) -> bool:
    """Apply the change and tell whether what an agent gets changed."""
    delivered = False
    if data.name is not None and data.name != secret.name:
        secret.name = data.name
        delivered = True
    if data.value is not None:
        secret.value = encrypt(data.value)
        delivered = True
    if data.tags is not None:
        secret.tags = data.tags
    return delivered


async def _organization_secrets(
    session: AsyncSession, organization_id: UUID, secret_ids: list[UUID] | None = None
) -> list[OrganizationSecret]:
    query = select(AgentSecretOrm).where(
        AgentSecretOrm.organization_id == organization_id,
        AgentSecretOrm.agent_id.is_(None),
    )
    if secret_ids is not None:
        query = query.where(AgentSecretOrm.id.in_(secret_ids))
    secrets = list(
        await session.scalars(
            query.order_by(AgentSecretOrm.name).execution_options(
                populate_existing=True
            )
        )
    )
    rows = await session.execute(
        select(AgentSecretGrantOrm, AgentOrm)
        .join(AgentOrm, AgentOrm.id == AgentSecretGrantOrm.agent_id)
        .where(AgentSecretGrantOrm.secret_id.in_([secret.id for secret in secrets]))
        .order_by(AgentOrm.name, AgentOrm.id)
    )
    agents: dict[UUID, list[SecretAgent]] = defaultdict(list)
    for grant, agent in rows.tuples():
        agents[grant.secret_id].append(
            SecretAgent(
                agent_id=agent.id,
                name=agent.name,
                character=agent.character,  # ty: ignore[invalid-argument-type]
                color=agent.color,  # ty: ignore[invalid-argument-type]
                retired=agent.retired_at is not None,
                created_at=grant.created_at,
            )
        )
    return [
        OrganizationSecret(
            id=secret.id,
            name=secret.name,
            tags=secret.tags,
            agents=agents.get(secret.id, []),
            created_at=secret.created_at,
            updated_at=secret.updated_at or secret.created_at,
        )
        for secret in secrets
    ]


async def _organization_secret(
    session: AsyncSession, organization_id: UUID, secret_id: UUID
) -> OrganizationSecret:
    found = await _organization_secrets(session, organization_id, [secret_id])
    if not found:
        raise NotFoundError("Secret not found")
    return found[0]


async def _own_secrets(
    session: AsyncSession, agent_id: UUID, secret_id: UUID | None = None
) -> list[OwnSecret]:
    query = select(AgentSecretOrm).where(AgentSecretOrm.agent_id == agent_id)
    if secret_id is not None:
        query = query.where(AgentSecretOrm.id == secret_id)
    return [
        OwnSecret(
            id=secret.id,
            name=secret.name,
            tags=secret.tags,
            created_by=secret.created_by_user,
            created_at=secret.created_at,
            updated_at=secret.updated_at or secret.created_at,
        )
        for secret in await session.scalars(
            query.order_by(AgentSecretOrm.name).execution_options(
                populate_existing=True
            )
        )
    ]


async def _given_secrets(session: AsyncSession, agent_id: UUID) -> list[GivenSecret]:
    rows = await session.execute(
        select(AgentSecretGrantOrm, AgentSecretOrm.name)
        .join(AgentSecretOrm, AgentSecretOrm.id == AgentSecretGrantOrm.secret_id)
        .where(AgentSecretGrantOrm.agent_id == agent_id)
        .order_by(AgentSecretOrm.name)
    )
    return [
        GivenSecret(secret_id=grant.secret_id, name=name, created_at=grant.created_at)
        for grant, name in rows.tuples()
    ]


async def _replace_holders(
    session: AsyncSession,
    organization_id: UUID,
    secret: AgentSecretOrm,
    holders: dict[UUID, AgentOrm],
    wanted: set[UUID],
) -> set[UUID]:
    """Give the secret to exactly the wanted agents; retired holders keep it."""
    added = wanted - set(holders)
    agents = await _lock_agents(session, organization_id, added | set(holders))
    for agent_id in added:
        _require_receiver(agents[agent_id])
        session.add(AgentSecretGrantOrm(agent_id=agent_id, secret_id=secret.id))
    removed = {
        agent_id
        for agent_id in set(holders) - wanted
        if agents[agent_id].retired_at is None
    }
    for grant in await session.scalars(
        select(AgentSecretGrantOrm).where(
            AgentSecretGrantOrm.secret_id == secret.id,
            AgentSecretGrantOrm.agent_id.in_(removed),
        )
    ):
        await session.delete(grant)
    return added | removed


class AgentSecretRepository(RepositoryBase):
    async def deliveries(self, agent_id: UUID) -> dict[str, str]:
        """The names and values the agent gets; the organization's secret wins over
        an own one of the same name."""
        async with self._get_session() as session:
            agent = await session.get(AgentOrm, agent_id)
            if agent is None or not agent.supports_secrets:
                return {}
            granted = select(AgentSecretGrantOrm.secret_id).where(
                AgentSecretGrantOrm.agent_id == agent_id
            )
            rows = await session.execute(
                select(AgentSecretOrm.name, AgentSecretOrm.value)
                .where(
                    or_(
                        AgentSecretOrm.id.in_(granted),
                        AgentSecretOrm.agent_id == agent_id,
                    )
                )
                .order_by(AgentSecretOrm.name, AgentSecretOrm.agent_id.nulls_first())
            )
            values: dict[str, str] = {}
            for name, value in rows.tuples():
                if name not in values:
                    values[name] = decrypt(value)
            return values

    async def list_organization_secrets(
        self, organization_id: UUID
    ) -> list[OrganizationSecret]:
        async with self._get_session() as session:
            return await _organization_secrets(session, organization_id)

    async def get_organization_secret(
        self, organization_id: UUID, secret_id: UUID
    ) -> OrganizationSecret:
        async with self._get_session() as session:
            return await _organization_secret(session, organization_id, secret_id)

    async def create_organization_secret(
        self, organization_id: UUID, data: OrganizationSecretCreateIn, author: str
    ) -> OrganizationSecret:
        async with self._get_session() as session, session.begin():
            agents = await _lock_agents(session, organization_id, data.agent_ids)
            for agent in agents.values():
                _require_receiver(agent)
            secret = AgentSecretOrm(
                organization_id=organization_id,
                name=data.name,
                value=encrypt(data.value),
                tags=data.tags,
                created_by_user=author,
            )
            session.add(secret)
            await _flush_named(session, "The organization", data.name)
            session.add_all(
                AgentSecretGrantOrm(agent_id=agent_id, secret_id=secret.id)
                for agent_id in agents
            )
            woken = await setup_changed(session, list(agents))
            await session.flush()
            created = await _organization_secret(session, organization_id, secret.id)
        await wake(woken)
        return created

    async def update_organization_secret(
        self, organization_id: UUID, secret_id: UUID, data: OrganizationSecretUpdateIn
    ) -> OrganizationSecret:
        async with self._get_session() as session, session.begin():
            secret = (
                await _lock_organization_secrets(session, organization_id, [secret_id])
            )[secret_id]
            holders = await _holders(session, secret_id)
            changed: set[UUID] = set()
            if _apply_update(secret, data):
                changed.update(holders)
            if data.agent_ids is not None:
                changed.update(
                    await _replace_holders(
                        session, organization_id, secret, holders, set(data.agent_ids)
                    )
                )
            await _flush_named(session, "The organization", secret.name)
            woken = await setup_changed(session, changed)
            updated = await _organization_secret(session, organization_id, secret_id)
        await wake(woken)
        return updated

    async def delete_organization_secret(
        self, organization_id: UUID, secret_id: UUID
    ) -> None:
        async with self._get_session() as session, session.begin():
            secret = (
                await _lock_organization_secrets(session, organization_id, [secret_id])
            )[secret_id]
            holders = await _holders(session, secret_id)
            await session.delete(secret)
            woken = await setup_changed(session, list(holders))
        await wake(woken)

    async def list_given(self, agent_id: UUID) -> list[GivenSecret]:
        async with self._get_session() as session:
            return await _given_secrets(session, agent_id)

    async def give(
        self, organization_id: UUID, agent_id: UUID, secret_ids: list[UUID]
    ) -> list[GivenSecret]:
        async with self._get_session() as session, session.begin():
            secrets = await _lock_organization_secrets(
                session, organization_id, secret_ids
            )
            agent = await _lock_agent(session, organization_id, agent_id)
            _require_receiver(agent)
            held = await session.scalars(
                select(AgentSecretOrm.name)
                .join(
                    AgentSecretGrantOrm,
                    AgentSecretGrantOrm.secret_id == AgentSecretOrm.id,
                )
                .where(
                    AgentSecretGrantOrm.agent_id == agent_id,
                    AgentSecretOrm.id.in_(list(secrets)),
                )
                .order_by(AgentSecretOrm.name)
            )
            if names := list(held):
                raise ApplicationError(
                    f"{agent.name} already has {', '.join(names)}",
                    status.HTTP_409_CONFLICT,
                )
            session.add_all(
                AgentSecretGrantOrm(agent_id=agent_id, secret_id=secret_id)
                for secret_id in secrets
            )
            woken = await setup_changed(session, [agent_id])
            await session.flush()
            given = await _given_secrets(session, agent_id)
        await wake(woken)
        return given

    async def take(
        self, organization_id: UUID, agent_id: UUID, secret_id: UUID
    ) -> None:
        """Allowed on a retired agent too."""
        async with self._get_session() as session, session.begin():
            await _lock_organization_secrets(session, organization_id, [secret_id])
            agent = await _lock_agent(session, organization_id, agent_id)
            grant = await session.scalar(
                select(AgentSecretGrantOrm).where(
                    AgentSecretGrantOrm.agent_id == agent_id,
                    AgentSecretGrantOrm.secret_id == secret_id,
                )
            )
            if grant is None:
                raise NotFoundError(f"{agent.name} does not have this secret")
            await session.delete(grant)
            woken = await setup_changed(session, [agent_id])
        await wake(woken)

    async def list_own(self, agent_id: UUID) -> list[OwnSecret]:
        async with self._get_session() as session:
            return await _own_secrets(session, agent_id)

    async def create_own(
        self, organization_id: UUID, agent_id: UUID, data: SecretCreateIn, author: str
    ) -> OwnSecret:
        async with self._get_session() as session, session.begin():
            agent = await _lock_agent(session, organization_id, agent_id)
            _require_receiver(agent)
            await _refuse_given_name(session, agent, data.name)
            secret = AgentSecretOrm(
                organization_id=organization_id,
                agent_id=agent_id,
                name=data.name,
                value=encrypt(data.value),
                tags=data.tags,
                created_by_user=author,
            )
            session.add(secret)
            await _flush_named(session, agent.name, data.name)
            woken = await setup_changed(session, [agent_id])
            [created] = await _own_secrets(session, agent_id, secret.id)
        await wake(woken)
        return created

    async def update_own(
        self,
        organization_id: UUID,
        agent_id: UUID,
        secret_id: UUID,
        data: SecretUpdateIn,
    ) -> OwnSecret:
        async with self._get_session() as session, session.begin():
            agent = await _lock_agent(session, organization_id, agent_id)
            _require_active(agent)
            secret = await _lock_own_secret(session, agent_id, secret_id)
            if data.name is not None and data.name != secret.name:
                await _refuse_given_name(session, agent, data.name)
            woken: Wake = []
            if _apply_update(secret, data):
                woken = await setup_changed(session, [agent_id])
            await _flush_named(session, agent.name, secret.name)
            [updated] = await _own_secrets(session, agent_id, secret_id)
        await wake(woken)
        return updated

    async def delete_own(
        self, organization_id: UUID, agent_id: UUID, secret_id: UUID
    ) -> None:
        """Allowed on a retired agent too."""
        async with self._get_session() as session, session.begin():
            await _lock_agent(session, organization_id, agent_id)
            await session.delete(await _lock_own_secret(session, agent_id, secret_id))
            woken = await setup_changed(session, [agent_id])
        await wake(woken)
