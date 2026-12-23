from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Request, status

from luml.handlers.emails import EmailHandler
from luml.handlers.orbits import OrbitHandler
from luml.infra.dependencies import UserAuthentication
from luml.infra.endpoint_responses import endpoint_responses
from luml.schemas.orbit import (
    Orbit,
    OrbitCreateIn,
    OrbitDetails,
    OrbitUpdate,
)

organization_orbits_router = APIRouter(
    prefix="/{organization_id}/orbits",
    dependencies=[Depends(UserAuthentication(["jwt", "api_key"]))],
    tags=["orbits"],
)

orbit_handler = OrbitHandler()
email_handler = EmailHandler()


@organization_orbits_router.get("", responses=endpoint_responses)
async def get_organization_orbits(
    request: Request, organization_id: UUID
) -> list[Orbit]:
    return await orbit_handler.get_organization_orbits(request.user.id, organization_id)


@organization_orbits_router.post(
    "", responses=endpoint_responses, response_model=OrbitDetails
)
async def create_orbit(
    request: Request,
    organization_id: UUID,
    orbit: OrbitCreateIn,
    background_tasks: BackgroundTasks,
) -> OrbitDetails:
    created_orbit = await orbit_handler.create_organization_orbit(
        request.user.id, organization_id, orbit
    )
    if orbit.notify and created_orbit.members:
        notifications = orbit_handler.get_members_notification_data(created_orbit)
        for notif in notifications:
            background_tasks.add_task(email_handler.send_added_to_orbit_email, **notif)
    return created_orbit


@organization_orbits_router.get(
    "/{orbit_id}", responses=endpoint_responses, response_model=OrbitDetails
)
async def get_orbit_details(
    request: Request, organization_id: UUID, orbit_id: UUID
) -> OrbitDetails:
    return await orbit_handler.get_orbit(request.user.id, organization_id, orbit_id)


@organization_orbits_router.put(
    "/{orbit_id}/agents/{agent_id}",
    responses=endpoint_responses,
    status_code=status.HTTP_204_NO_CONTENT,
)
async def add_orbit_agent(
    request: Request, organization_id: UUID, orbit_id: UUID, agent_id: UUID
) -> None:
    await orbit_handler.set_agent_membership(
        request.user.id, organization_id, orbit_id, agent_id, assigned=True
    )


@organization_orbits_router.delete(
    "/{orbit_id}/agents/{agent_id}",
    responses=endpoint_responses,
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_orbit_agent(
    request: Request, organization_id: UUID, orbit_id: UUID, agent_id: UUID
) -> None:
    await orbit_handler.set_agent_membership(
        request.user.id, organization_id, orbit_id, agent_id, assigned=False
    )


@organization_orbits_router.patch(
    "/{orbit_id}", responses=endpoint_responses, response_model=Orbit
)
async def update_orbit(
    request: Request,
    organization_id: UUID,
    orbit_id: UUID,
    orbit: OrbitUpdate,
) -> Orbit:
    return await orbit_handler.update_orbit(
        request.user.id, organization_id, orbit_id, orbit
    )


@organization_orbits_router.delete(
    "/{orbit_id}", responses=endpoint_responses, status_code=status.HTTP_204_NO_CONTENT
)
async def delete_orbit(request: Request, organization_id: UUID, orbit_id: UUID) -> None:
    return await orbit_handler.delete_orbit(request.user.id, organization_id, orbit_id)
