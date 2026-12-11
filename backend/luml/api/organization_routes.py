from fastapi import APIRouter, Depends

from luml.api.orbits.orbit_artifacts import artifacts_router
from luml.api.orbits.orbit_collections import collections_router
from luml.api.orbits.orbit_deployments import deployments_router
from luml.api.orbits.orbit_flows import flows_router
from luml.api.orbits.orbit_lineage import lineage_router
from luml.api.orbits.orbit_live_sessions import live_sessions_router
from luml.api.orbits.orbit_satellites import organization_orbit_satellites_router
from luml.api.orbits.orbit_secrets import orbit_secrets_router
from luml.api.orbits.orbit_tracks import (
    tracks_router,
    tracks_router_entries,
)
from luml.api.orbits.orbits import organization_orbits_router
from luml.api.orbits.orbits_members import orbit_members_router
from luml.api.organization.organization_agent_secrets import agent_secrets_router
from luml.api.organization.organization_agents import agents_router
from luml.api.organization.organization_bucket_secrets import bucket_secrets_router
from luml.api.organization.organization_invites import invites_router
from luml.api.organization.organization_members import members_router
from luml.api.organization.organization_relays import relays_router
from luml.api.organization.organization_skills import skills_router
from luml.infra.dependencies import orbit_work_context

organization_all_routers = APIRouter(
    prefix="/organizations",
    dependencies=[Depends(orbit_work_context)],
)

organization_all_routers.include_router(invites_router)
organization_all_routers.include_router(members_router)
organization_all_routers.include_router(agents_router)
organization_all_routers.include_router(organization_orbits_router)
organization_all_routers.include_router(orbit_members_router)
organization_all_routers.include_router(bucket_secrets_router)
organization_all_routers.include_router(relays_router)
organization_all_routers.include_router(skills_router)
organization_all_routers.include_router(agent_secrets_router)
organization_all_routers.include_router(collections_router)
organization_all_routers.include_router(artifacts_router)
organization_all_routers.include_router(lineage_router)
organization_all_routers.include_router(orbit_secrets_router)
organization_all_routers.include_router(deployments_router)
organization_all_routers.include_router(tracks_router)
organization_all_routers.include_router(tracks_router_entries)
organization_all_routers.include_router(organization_orbit_satellites_router)
organization_all_routers.include_router(live_sessions_router)
organization_all_routers.include_router(flows_router)
