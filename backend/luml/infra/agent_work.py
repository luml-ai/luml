from contextvars import ContextVar
from dataclasses import dataclass
from uuid import UUID

from luml.infra.exceptions import InsufficientPermissionsError
from luml.schemas.orbit import OrbitRole
from luml.schemas.organization import OrgRole
from luml.schemas.permissions import (
    Action,
    Resource,
    orbit_permissions,
    organization_permissions,
)


@dataclass(frozen=True)
class AgentWorkAccess:
    id: UUID
    agent_id: UUID
    agent_name: str
    orbit_id: UUID
    organization_id: UUID
    responsible_user_id: UUID
    responsible_orbit_role: OrbitRole
    responsible_org_role: OrgRole

    def permits(self, resource: Resource, action: Action) -> bool:
        member_actions = orbit_permissions[OrbitRole.MEMBER].get(resource, ())
        orbit_actions = orbit_permissions[self.responsible_orbit_role].get(resource, ())
        org_actions = organization_permissions[self.responsible_org_role].get(
            resource, ()
        )
        return action in member_actions and (
            action in orbit_actions or action in org_actions
        )


current_agent_work: ContextVar[AgentWorkAccess | None] = ContextVar(
    "current_agent_work", default=None
)


def session_owner(actor_id: UUID) -> tuple[UUID, UUID | None]:
    """A private resource belongs to the acting agent and its responsible person."""
    if work := current_agent_work.get():
        if work.agent_id != actor_id:
            raise InsufficientPermissionsError()
        return work.responsible_user_id, actor_id
    return actor_id, None


def current_agent_name() -> str | None:
    work = current_agent_work.get()
    return work.agent_name if work is not None else None
