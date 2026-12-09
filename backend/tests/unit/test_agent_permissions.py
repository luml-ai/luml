from datetime import UTC, datetime
from uuid import UUID, uuid7

import pytest
from luml.schemas.agent import Agent, AgentLevel
from luml.schemas.agent_access import AgentViewer
from luml.schemas.organization import OrgRole

USER = uuid7()
OTHER_USER = uuid7()
ORBIT = uuid7()
OTHER_ORBIT = uuid7()
EVERYTHING = [
    "edit",
    "role",
    "memory",
    "own_skills",
    "own_secrets",
    "pair",
    "update_client",
    "orbits",
    "retire",
    "delete",
]
WITHOUT_ORBITS = [name for name in EVERYTHING if name != "orbits"]
WITHOUT_OWN = [name for name in EVERYTHING if name not in ("own_skills", "own_secrets")]


def _agent(level: AgentLevel, owner_id: UUID | None) -> Agent:
    return Agent(
        id=uuid7(),
        organization_id=uuid7(),
        name="Agent",
        character="orbie",
        color="blue",
        bucket_secret_id=None,
        status="online",
        harness=None,
        llm=None,
        client_version=None,
        client_update=None,
        capabilities={},
        paired_at=None,
        last_seen_at=None,
        created_at=datetime.now(UTC),
        level=level,
        owner_id=owner_id,
        owner_name=None,
    )


def _viewer(role: OrgRole, *admin_orbits: UUID) -> AgentViewer:
    return AgentViewer(
        user_id=USER, org_role=role, admin_orbit_ids=frozenset(admin_orbits)
    )


@pytest.mark.parametrize(
    ("viewer", "agent", "expected"),
    [
        (_viewer(OrgRole.OWNER), _agent("organization", None), EVERYTHING),
        (_viewer(OrgRole.ADMIN), _agent("personal", OTHER_USER), WITHOUT_OWN),
        (_viewer(OrgRole.ADMIN), _agent("personal", USER), EVERYTHING),
        (_viewer(OrgRole.ADMIN), _agent("orbit", ORBIT), WITHOUT_ORBITS),
        (_viewer(OrgRole.ADMIN), _agent("orbit", None), WITHOUT_ORBITS),
        (
            _viewer(OrgRole.MEMBER, ORBIT),
            _agent("orbit", ORBIT),
            ["role", "memory", "own_skills", "own_secrets", "pair"],
        ),
        (_viewer(OrgRole.MEMBER, OTHER_ORBIT), _agent("orbit", ORBIT), []),
        (_viewer(OrgRole.MEMBER, ORBIT), _agent("organization", None), ["orbits"]),
        (_viewer(OrgRole.MEMBER, ORBIT), _agent("personal", OTHER_USER), ["orbits"]),
        (_viewer(OrgRole.MEMBER), _agent("personal", USER), WITHOUT_ORBITS),
        (_viewer(OrgRole.MEMBER, ORBIT), _agent("personal", USER), EVERYTHING),
        (_viewer(OrgRole.MEMBER), _agent("personal", OTHER_USER), []),
        (_viewer(OrgRole.MEMBER), _agent("personal", None), []),
        (_viewer(OrgRole.MEMBER), _agent("organization", None), []),
        (_viewer(OrgRole.MEMBER), _agent("orbit", ORBIT), []),
    ],
)
def test_permissions_follow_who_may_do_what(
    viewer: AgentViewer, agent: Agent, expected: list[str]
) -> None:
    assert viewer.permissions(agent) == expected


def test_a_non_member_has_no_permissions() -> None:
    viewer = AgentViewer(user_id=USER, org_role=None, admin_orbit_ids=frozenset())
    assert viewer.permissions(_agent("personal", USER)) == []
