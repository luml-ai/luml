from typing import Any
from uuid import UUID

import pytest
from httpx2 import AsyncClient
from luml.models import ArtifactOrm, OrganizationOrm, TrackOrm
from luml.repositories.platform_admin import PlatformAdminRepository
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.api import test_organization_skills as org_skills
from tests.integration.api.test_organization_skills import (
    Org,
    _add_skill,
    _choose_bucket,
    _delete_files,
    _forget_messages,
    _notified,
    skill_artifact,
)
from tests.support.seeds import SatelliteFixtureData

app = org_skills.app
client = org_skills.client
payload = org_skills.payload
org = org_skills.org
every_repository_uses_the_test_database = (
    org_skills.every_repository_uses_the_test_database
)
_headers = org_skills._headers


def own(org: Org, agent: str) -> str:
    return f"{org.path}/agents/{org.agents[agent]}/own-skills"


async def _add_own(
    client: AsyncClient,
    org: Org,
    agent: str,
    name: str = "churn-notes",
    headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    created = await client.post(
        own(org, agent), json=skill_artifact(name), headers=headers
    )
    assert created.status_code == 201, created.text
    body = created.json()
    done = await client.patch(
        f"{own(org, agent)}/{body['skill']['id']}/versions/{body['version']['id']}",
        json={"status": "uploaded"},
        headers=headers,
    )
    assert done.status_code == 200, done.text
    return body


async def _add_own_version(
    client: AsyncClient, org: Org, agent: str, skill_id: str
) -> dict[str, Any]:
    path = f"{own(org, agent)}/{skill_id}/versions"
    created = await client.post(path, json=skill_artifact("churn-notes"))
    assert created.status_code == 201, created.text
    version_id = created.json()["version"]["id"]
    done = await client.patch(f"{path}/{version_id}", json={"status": "uploaded"})
    assert done.status_code == 200, done.text
    return done.json()


async def test_own_skill_goes_to_the_agents_bucket_without_the_organizations(
    client: AsyncClient, org: Org
) -> None:
    created = await client.post(own(org, "Orbie"), json=skill_artifact("churn-notes"))
    assert created.status_code == 201, created.text
    body = created.json()
    location = body["version"]["artifact"]["bucket_location"]
    assert location.startswith(
        f"organization-{org.organization_id}/agents/{org.agents['Orbie']}/skills/"
    )
    org.storage.create_upload.assert_awaited_with(location, 2048)
    assert body["skill"]["name"] == "churn-notes"
    assert [s["name"] for s in body["skill"]["stages"]] == ["Production", "Staging"]

    await _forget_messages(org)
    uploaded = await client.patch(
        f"{own(org, 'Orbie')}/{body['skill']['id']}/versions/{body['version']['id']}",
        json={"status": "uploaded"},
    )
    assert uploaded.status_code == 200
    assert await _notified(org) == {"Orbie"}

    listed = (await client.get(own(org, "Orbie"))).json()
    assert [(s["name"], s["stage_id"], s["version"]) for s in listed] == [
        ("churn-notes", None, 1)
    ]
    assert (await client.get(org.agent_skills("Orbie"))).json() == []
    assert (await client.get(org.skills)).json() == []
    assert (await client.get(own(org, "Codie"))).json() == []
    skill_id = body["skill"]["id"]
    assert (await client.get(f"{org.skills}/{skill_id}")).status_code == 404
    assert (await client.get(f"{own(org, 'Codie')}/{skill_id}")).status_code == 404

    url = await client.get(
        f"{own(org, 'Orbie')}/{skill_id}/versions/{body['version']['id']}/download-url"
    )
    assert url.json() == {"url": "https://bucket/download"}
    org.storage.get_download_url.assert_awaited_with(location)


async def test_own_versions_follow_a_stage_or_stay_pinned(
    client: AsyncClient, org: Org
) -> None:
    skill_id = (await _add_own(client, org, "Orbie"))["skill"]["id"]
    path = f"{own(org, 'Orbie')}/{skill_id}"
    other_name = await client.post(f"{path}/versions", json=skill_artifact("sql-style"))
    assert other_name.status_code == 422
    v2 = await _add_own_version(client, org, "Orbie", skill_id)
    listed = (await client.get(own(org, "Orbie"))).json()
    assert [s["version"] for s in listed] == [1]

    skill = (await client.get(path)).json()
    staging = next(s["id"] for s in skill["stages"] if s["name"] == "Staging")
    following = await client.patch(path, json={"stage_id": staging})
    assert following.status_code == 200, following.text
    assert (following.json()["stage_name"], following.json()["version"]) == (
        "Staging",
        1,
    )

    await _forget_messages(org)
    staged = await client.patch(
        f"{path}/versions/{v2['id']}", json={"stage_id": staging}
    )
    assert staged.status_code == 200
    assert await _notified(org) == {"Orbie"}
    listed = (await client.get(own(org, "Orbie"))).json()
    assert [(s["stage_name"], s["version"]) for s in listed] == [("Staging", 2)]

    versions = {v["version"]: v for v in (await client.get(f"{path}/versions")).json()}
    pinned_v1 = await client.patch(path, json={"version_id": versions[1]["id"]})
    assert pinned_v1.status_code == 200
    in_use = await client.delete(
        f"{path}/versions", params={"version_ids": [versions[1]["id"]]}
    )
    assert in_use.status_code == 409
    assert in_use.json()["detail"].startswith("v1 is used by Orbie")
    await _delete_files(client, f"{path}/versions", version_ids=[versions[2]["id"]])


async def test_own_skill_names_are_unique_per_agent_and_yield_to_the_organization(
    client: AsyncClient, org: Org
) -> None:
    await _choose_bucket(client, org)
    given_id = (await _add_skill(client, org, "feature-review"))["id"]
    await client.post(
        org.agent_skills("Orbie"), json={"skills": [{"skill_id": given_id}]}
    )
    taken = await client.post(own(org, "Orbie"), json=skill_artifact("feature-review"))
    assert taken.status_code == 409
    assert taken.json()["detail"] == (
        "The organization gave Orbie a skill named feature-review"
    )
    assert (
        await client.post(own(org, "Codie"), json=skill_artifact("feature-review"))
    ).status_code == 201

    await _add_own(client, org, "Orbie", "github-token")
    twice = await client.post(own(org, "Orbie"), json=skill_artifact("github-token"))
    assert twice.status_code == 409
    assert twice.json()["detail"] == "Orbie already has a skill named github-token"
    await _add_own(client, org, "Lumen", "github-token")

    # The organization may still give a skill of that name: the agent gets its one.
    same_name = (await _add_skill(client, org, "github-token"))["id"]
    given = await client.post(
        org.agent_skills("Orbie"), json={"skills": [{"skill_id": same_name}]}
    )
    assert given.status_code == 200
    assert [s["name"] for s in (await client.get(own(org, "Orbie"))).json()] == [
        "github-token"
    ]


async def test_own_skill_rights_follow_the_agent_level(
    client: AsyncClient, org: Org
) -> None:
    pixel_skill = (
        await _add_own(client, org, "Pixel", headers=_headers(org.personal_user))
    )["skill"]["id"]
    satel_skill = (
        await _add_own(client, org, "Satel", headers=_headers(org.orbit_admin))
    )["skill"]["id"]
    await _add_own(client, org, "Satel", "org-admin-notes")

    readable = await client.get(own(org, "Pixel"))
    assert [s["name"] for s in readable.json()] == ["churn-notes"]
    assert (await client.get(f"{own(org, 'Pixel')}/{pixel_skill}")).status_code == 200
    for change in (
        client.post(own(org, "Pixel"), json=skill_artifact("admin-notes")),
        client.post(f"{own(org, 'Pixel')}/{pixel_skill}/delete-urls"),
        client.delete(f"{own(org, 'Pixel')}/{pixel_skill}"),
        client.post(
            f"{own(org, 'Pixel')}/{pixel_skill}/versions",
            json=skill_artifact("churn-notes"),
        ),
    ):
        assert (await change).status_code == 403

    profile = f"{org.path}/agents"
    permissions = {
        agent["name"]: agent["permissions"]
        for agent in (await client.get(profile)).json()
    }
    assert "own_skills" not in permissions["Pixel"]
    assert "own_skills" in permissions["Satel"]
    assert "own_skills" in permissions["Orbie"]
    user = await client.get(profile, headers=_headers(org.personal_user))
    by_name = {agent["name"]: agent["permissions"] for agent in user.json()}
    assert "own_skills" in by_name["Pixel"]

    orbit_admin = _headers(org.orbit_admin)
    assert (await client.get(own(org, "Orbie"), headers=orbit_admin)).status_code == 403
    await _delete_files(
        client, f"{own(org, 'Satel')}/{satel_skill}", headers=orbit_admin
    )

    member = _headers(org.member)
    for request in (
        client.get(own(org, "Satel"), headers=member),
        client.get(own(org, "Pixel"), headers=member),
        client.post(own(org, "Orbie"), json=skill_artifact("x"), headers=member),
    ):
        assert (await request).status_code == 403


async def test_own_skills_need_the_skills_capability_and_an_active_agent(
    client: AsyncClient, org: Org
) -> None:
    refused = await client.post(own(org, "Plain"), json=skill_artifact())
    assert refused.status_code == 409
    assert refused.json()["detail"] == "Plain did not declare skills"

    skill_id = (await _add_own(client, org, "Lumen"))["skill"]["id"]
    retired = await client.post(f"{org.path}/agents/{org.agents['Lumen']}/retire")
    assert retired.status_code == 200
    assert [s["name"] for s in (await client.get(own(org, "Lumen"))).json()] == [
        "churn-notes"
    ]
    path = f"{own(org, 'Lumen')}/{skill_id}"
    for change in (
        client.post(own(org, "Lumen"), json=skill_artifact("more")),
        client.post(f"{path}/versions", json=skill_artifact("churn-notes")),
        client.post(f"{path}/delete-urls"),
        client.delete(path),
    ):
        assert (await change).status_code == 409
    await _delete_files(client, f"{org.path}/agents/{org.agents['Lumen']}")


async def test_deleting_an_agent_deletes_its_own_skills_with_their_files(
    client: AsyncClient, org: Org
) -> None:
    first = await _add_own(client, org, "Orbie")
    second = await _add_own_version(client, org, "Orbie", first["skill"]["id"])
    await _add_own(client, org, "Codie")

    path = f"{org.path}/agents/{org.agents['Orbie']}"
    assert (await client.delete(path)).status_code == 409
    denied = await client.post(f"{path}/delete-urls", headers=_headers(org.member))
    assert denied.status_code == 403
    org.storage.get_delete_url.assert_not_called()
    urls = await _delete_files(client, path)
    assert {row["url"] for row in urls} == {
        f"https://bucket/{v['artifact']['bucket_location']}?delete"
        for v in [first["version"], second]
    }
    async with AsyncSession(org.engine) as session:
        tracks = await session.scalar(
            select(func.count(TrackOrm.id)).where(TrackOrm.agent_id.is_not(None))
        )
        artifacts = await session.scalar(select(func.count(ArtifactOrm.id)))
    assert (tracks, artifacts) == (1, 1)


async def test_admin_retires_personal_agent_before_skill_cleanup_and_can_retry(
    client: AsyncClient, org: Org
) -> None:
    created = await _add_own(client, org, "Pixel", headers=_headers(org.personal_user))
    artifact_id = created["version"]["artifact"]["id"]
    path = f"{org.path}/agents/{org.agents['Pixel']}"

    requested = await client.post(f"{path}/delete-urls")
    assert requested.status_code == 200
    assert [row["artifact_id"] for row in requested.json()] == [artifact_id]
    assert (await client.get(path)).json()["status"] == "retired"

    failed = await client.request("DELETE", path, json={"failed": [artifact_id]})
    assert failed.status_code == 204
    assert (await client.get(path)).json()["status"] == "retired"
    assert [row["artifact_id"] for row in await _delete_files(client, path)] == [
        artifact_id
    ]
    assert (await client.get(path)).status_code == 404


async def test_failed_or_stale_file_deletions_keep_the_agent_and_skills(
    client: AsyncClient, org: Org
) -> None:
    await _choose_bucket(client, org)
    given = await _add_skill(client, org)
    await client.post(
        org.agent_skills("Orbie"), json={"skills": [{"skill_id": given["id"]}]}
    )
    own_skill = await _add_own(client, org, "Orbie")
    path = f"{org.path}/agents/{org.agents['Orbie']}"
    requested = await client.post(f"{path}/delete-urls")
    [url] = requested.json()
    artifact_id = own_skill["version"]["artifact"]["id"]
    assert url["artifact_id"] == artifact_id
    failed = await client.request("DELETE", path, json={"failed": [artifact_id]})
    assert failed.status_code == 204
    assert (await client.get(path)).status_code == 200
    assert len((await client.get(org.agent_skills("Orbie"))).json()) == 1
    versions_path = f"{own(org, 'Orbie')}/{own_skill['skill']['id']}/versions"
    [version] = (await client.get(versions_path)).json()
    assert version["artifact"]["status"] == "deletion_failed"
    assert (await client.post(f"{path}/delete-urls")).status_code == 200
    await _add_own_version(client, org, "Orbie", own_skill["skill"]["id"])
    stale = await client.request("DELETE", path, json={"deleted": [artifact_id]})
    assert stale.status_code == 409
    assert len((await client.get(versions_path)).json()) == 2
    assert len(await _delete_files(client, path)) == 2
    assert (await client.get(path)).status_code == 404
    assert (await client.get(f"{org.skills}/{given['id']}")).status_code == 200


async def test_platform_admin_reports_artifacts_only_for_the_owning_organization(
    client: AsyncClient, org: Org, seeded_satellite: SatelliteFixtureData
) -> None:
    await _choose_bucket(client, org)
    await _add_skill(client, org)
    await _add_own(client, org, "Orbie")

    admin = PlatformAdminRepository(org.engine)
    page = await admin.search_organizations(None, limit=10, offset=0)
    usage = {item.id: item.usage.artifacts for item in page.items}
    assert usage.pop(seeded_satellite.organization.id) == 3
    assert set(usage.values()) == {0}
    other = await admin.get_organization_details(next(iter(usage)))
    assert other is not None
    assert other.usage.artifacts == 0


@pytest.mark.parametrize("delete_owner", [False, True])
async def test_deleting_organization_removes_organization_and_agent_skill_artifacts(
    client: AsyncClient, org: Org, delete_owner: bool
) -> None:
    await _choose_bucket(client, org)
    await _add_skill(client, org)
    own_skill = await _add_own(client, org, "Orbie")
    await _add_own_version(client, org, "Orbie", own_skill["skill"]["id"])
    admin = PlatformAdminRepository(org.engine)
    assert (await admin.get_stats()).artifacts == 3

    if delete_owner:
        assert (await client.delete("/v1/auth/users/me")).status_code == 200
    else:
        for member in (org.member, org.orbit_admin, org.personal_user):
            left = await client.delete(f"{org.path}/leave", headers=_headers(member))
            assert left.status_code == 204
        assert (await client.delete(org.path)).status_code == 204

    assert await admin.get_organization_details(org.organization_id) is None
    assert (await admin.get_stats()).artifacts == 0


async def test_own_skill_artifacts_count_in_the_artifacts_limit(
    client: AsyncClient, org: Org
) -> None:
    skill_id = (await _add_own(client, org, "Orbie"))["skill"]["id"]
    usage = {
        u["name"]: u["used"]
        for u in (await client.get(org.path)).json()["usage_limits"]
    }
    assert usage["artifacts"] == 1

    async with AsyncSession(org.engine) as session, session.begin():
        await session.execute(
            update(OrganizationOrm)
            .where(OrganizationOrm.id == UUID(str(org.organization_id)))
            .values(artifacts_limit=1)
        )
    refused = await client.post(
        f"{own(org, 'Orbie')}/{skill_id}/versions", json=skill_artifact("churn-notes")
    )
    assert refused.status_code == 409
    assert (
        await client.post(own(org, "Codie"), json=skill_artifact("other"))
    ).status_code == 409
