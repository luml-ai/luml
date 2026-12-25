from collections.abc import Sequence
from uuid import UUID

from luml.infra.agent_work import current_agent_work
from luml.infra.db import engine
from luml.infra.exceptions import (
    InsufficientPermissionsError,
    NotFoundError,
)
from luml.repositories.orbits import OrbitRepository
from luml.repositories.users import UserRepository
from luml.schemas.orbit import OrbitRole
from luml.schemas.organization import OrgRole
from luml.schemas.permissions import (
    Action,
    Resource,
    orbit_permissions,
    organization_permissions,
)


async def orbit_author_name(user_id: UUID, users: UserRepository) -> str:
    if work := current_agent_work.get():
        if work.agent_id != user_id:
            raise InsufficientPermissionsError()
        return work.agent_name
    user = await users.get_public_user_by_id(user_id)
    if not user:
        raise NotFoundError("User not found")
    return user.full_name or user.email


class PermissionsHandler:
    __user_repository = UserRepository(engine)
    __orbits_repository = OrbitRepository(engine)
    __org_permissions = organization_permissions
    __orbit_permissions = orbit_permissions

    def has_organization_permission(
        self, role: str, resource: Resource, action: Action
    ) -> bool:
        return action in self.__org_permissions.get(OrgRole(role), {}).get(resource, [])

    def has_orbit_permission(
        self, role: str, resource: Resource, action: Action
    ) -> bool:
        return action in self.__orbit_permissions.get(OrbitRole(role), {}).get(
            resource, []
        )

    async def check_permissions(
        self,
        organization_id: UUID,
        user_id: UUID,
        resource: Resource,
        action: Action,
        orbit_id: UUID | None = None,
    ) -> None:
        if work := current_agent_work.get():
            if (
                work.agent_id != user_id
                or work.organization_id != organization_id
                or work.orbit_id != orbit_id
                or not work.permits(resource, action)
            ):
                raise InsufficientPermissionsError()
            return

        org_member_role = await self.__user_repository.get_organization_member_role(
            organization_id, user_id
        )

        if not org_member_role:
            raise InsufficientPermissionsError()

        # Must precede the org-role short-circuit: every user owns a personal
        # organization, so an org role alone says nothing about the addressed orbit.
        if orbit_id and not await self.__orbits_repository.get_orbit_simple(
            orbit_id, organization_id
        ):
            raise NotFoundError("Orbit not found")

        has_org_permission = self.has_organization_permission(
            org_member_role, resource, action
        )
        if not orbit_id and not has_org_permission:
            raise InsufficientPermissionsError()

        if orbit_id and not has_org_permission:  # if org member
            member_role = await self.__orbits_repository.get_orbit_member_role(
                orbit_id, user_id
            )

            if not member_role:
                raise InsufficientPermissionsError()

            if not self.has_orbit_permission(member_role, resource, action):
                raise InsufficientPermissionsError()

    @staticmethod
    def _get_organization_permissions_for_role_and_resources(
        role: OrgRole,
        resources: Sequence[Resource],
    ) -> dict[str, list[str]]:
        all_permissions = organization_permissions.get(role, {})

        result: dict[str, list[str]] = {}
        for resource in resources:
            if resource in all_permissions:
                result[str(resource.value)] = [
                    action.value for action in all_permissions[resource]
                ]
        return result

    @staticmethod
    def get_orbit_permissions_for_role_and_resources(
        role: OrbitRole,
        resources: Sequence[Resource],
    ) -> dict[str, list[str]]:
        all_permissions = orbit_permissions.get(role, {})

        result: dict[str, list[str]] = {}
        for resource in resources:
            if resource in all_permissions:
                result[str(resource.value)] = [
                    action.value for action in all_permissions[resource]
                ]
        return result

    def get_organization_permissions_by_role(
        self, role: str | None
    ) -> dict[str, list[str]] | None:
        if not role:
            return None
        permissions = self._get_organization_permissions_for_role_and_resources(
            OrgRole(role),
            [
                Resource.ORGANIZATION,
                Resource.ORGANIZATION_USER,
                Resource.ORGANIZATION_INVITE,
                Resource.BILLING,
                Resource.ORBIT,
                Resource.RELAY,
                Resource.AGENT,
                Resource.SKILL,
                Resource.AGENT_SECRET,
            ],
        )
        if Action.CREATE in permissions.get(Resource.ORBIT, []):
            permissions[Resource.ORBIT] = [Action.CREATE]
        else:
            permissions.pop(Resource.ORBIT, None)
        return permissions

    def get_orbit_permissions_by_role(
        self, org_role: str | None = None, role: str | None = None
    ) -> dict[str, list[str]]:
        permissions: dict[str, list[str]] = {}

        if org_role and org_role in (OrgRole.OWNER, OrgRole.ADMIN):
            permissions = self._get_organization_permissions_for_role_and_resources(
                OrgRole(org_role),
                [
                    Resource.ORBIT,
                    Resource.ORBIT_USER,
                    Resource.ARTIFACT,
                    Resource.COLLECTION,
                    Resource.TRACK,
                    Resource.SATELLITE,
                    Resource.ORBIT_SECRET,
                    Resource.DEPLOYMENT,
                    Resource.LIVE_SESSION,
                ],
            )

        if role:
            orbit_role_permissions = self.get_orbit_permissions_for_role_and_resources(
                OrbitRole(role),
                [
                    Resource.ORBIT,
                    Resource.ORBIT_USER,
                    Resource.ARTIFACT,
                    Resource.COLLECTION,
                    Resource.TRACK,
                    Resource.SATELLITE,
                    Resource.ORBIT_SECRET,
                    Resource.DEPLOYMENT,
                    Resource.LIVE_SESSION,
                ],
            )
            for resource, actions in orbit_role_permissions.items():
                permissions[resource] = list(
                    dict.fromkeys([*permissions.get(resource, []), *actions])
                )

        return permissions
