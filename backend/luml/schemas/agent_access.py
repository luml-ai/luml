from dataclasses import dataclass
from typing import get_args
from uuid import UUID

from luml.schemas.agent import Agent, AgentPermission
from luml.schemas.organization import OrgRole

ALL_AGENT_PERMISSIONS: tuple[AgentPermission, ...] = get_args(AgentPermission.__value__)
ORBIT_ADMIN_PERMISSIONS: frozenset[AgentPermission] = frozenset(
    {"role", "memory", "own_skills", "own_secrets", "pair"}
)


@dataclass(frozen=True)
class AgentViewer:
    user_id: UUID
    org_role: OrgRole | None
    admin_orbit_ids: frozenset[UUID]

    def manages(self, agent: Agent) -> bool:
        """Organization owners and admins, the admins of an orbit-level agent's
        orbit, and the user of a personal agent."""
        if self.org_role is None:
            return False
        if self.org_role in (OrgRole.OWNER, OrgRole.ADMIN):
            return True
        if agent.level == "orbit":
            return agent.owner_id in self.admin_orbit_ids
        return agent.level == "personal" and agent.owner_id == self.user_id

    def permissions(self, agent: Agent) -> list[AgentPermission]:
        """The rights of "Who may do what", in a fixed order."""
        if self.org_role is None:
            return []
        is_org_admin = self.org_role in (OrgRole.OWNER, OrgRole.ADMIN)
        granted: set[AgentPermission] = set()
        is_user = agent.level == "personal" and agent.owner_id == self.user_id
        if is_org_admin or is_user:
            granted.update(ALL_AGENT_PERMISSIONS)
            if not is_org_admin:
                granted.discard("orbits")
            # What a personal agent's user adds is theirs: admins only read it.
            if agent.level == "personal" and not is_user:
                granted.difference_update({"own_skills", "own_secrets"})
        elif agent.level == "orbit" and agent.owner_id in self.admin_orbit_ids:
            granted.update(ORBIT_ADMIN_PERMISSIONS)
        # Orbit admins add organization-level and personal agents to their orbits.
        if self.admin_orbit_ids and agent.level != "orbit":
            granted.add("orbits")
        if agent.level == "orbit":
            granted.discard("orbits")
        return [name for name in ALL_AGENT_PERMISSIONS if name in granted]
