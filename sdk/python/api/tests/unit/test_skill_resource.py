import json
from collections.abc import Iterator
from typing import Any
from unittest.mock import AsyncMock, Mock, call, patch

import pytest
from respx import MockRouter

from luml_api._exceptions import FileError, FileUploadError, ResourceNotFoundError
from luml_api._types import (
    AgentSkillIn,
    Artifact,
    Skill,
    SkillAgentIn,
    StageUpsertIn,
)
from luml_api.resources.skills import AsyncSkillResource, SkillResource

ORG = "0199c337-09f2-7af1-af5e-83fd7a5b51a0"
SKILLS = f"/v1/organizations/{ORG}/skills"
SKILL_ID = "0199d100-0000-7000-8000-000000000001"
VERSION_ID = "0199d100-0000-7000-8000-000000000002"
STAGING_ID = "0199d100-0000-7000-8000-000000000003"
AGENT_ID = "0199d100-0000-7000-8000-000000000004"
AGENT_SKILLS = f"/v1/organizations/{ORG}/agents/{AGENT_ID}/skills"
BUCKET_ID = "0199d100-0000-7000-8000-000000000005"
ARTIFACT_ID = "0199d100-0000-7000-8000-000000000006"
DELETE_URL = "https://bucket.example/skill?delete"
DELETED = {"deleted": [ARTIFACT_ID], "failed": []}


def _artifact() -> dict[str, Any]:
    return {
        "id": ARTIFACT_ID,
        "collection_id": None,
        "file_name": "feature-review.luml",
        "name": "feature-review",
        "extra_values": {},
        "manifest": {"artifact_type": "skill", "name": "feature-review"},
        "file_hash": "abc",
        "file_index": {"skill/SKILL.md": [512, 100]},
        "bucket_location": "skills/feature-review.luml",
        "size": 2048,
        "unique_identifier": "u",
        "status": "pending_upload",
        "type": "skill",
        "created_at": "2026-12-01T00:00:00Z",
    }


def _skill(**overrides: Any) -> dict[str, Any]:  # noqa: ANN401
    record: dict[str, Any] = {
        "id": SKILL_ID,
        "name": "feature-review",
        "description": "Review a feature table",
        "created_at": "2026-12-01T00:00:00Z",
        "updated_at": "2026-12-01T00:00:00Z",
        "total_versions": 1,
        "latest_version": 1,
        "stages": [
            {
                "id": STAGING_ID,
                "track_id": SKILL_ID,
                "name": "Staging",
                "created_at": "2026-12-01T00:00:00Z",
            }
        ],
        "agents": [
            {
                "agent_id": AGENT_ID,
                "name": "Codie",
                "character": "codie",
                "color": "gold",
                "stage_id": STAGING_ID,
                "stage_name": "Staging",
                "version_id": VERSION_ID,
                "version": 1,
                "created_at": "2026-12-01T00:00:00Z",
            }
        ],
    }
    record.update(overrides)
    return record


def _version() -> dict[str, Any]:
    return {
        "id": VERSION_ID,
        "skill_id": SKILL_ID,
        "version": 1,
        "stage_id": None,
        "stage_name": None,
        "added_by": "Ada",
        "created_at": "2026-12-01T00:00:00Z",
        "artifact": _artifact(),
        "used_by": [],
    }


def _agent_skill() -> dict[str, Any]:
    return {
        "skill_id": SKILL_ID,
        "name": "feature-review",
        "stage_id": None,
        "stage_name": None,
        "version_id": VERSION_ID,
        "version": 1,
        "created_at": "2026-12-01T00:00:00Z",
    }


UPLOAD_DETAILS = {
    "type": "s3",
    "url": "https://bucket.example/upload",
    "multipart": False,
    "bucket_location": "skills/feature-review.luml",
    "bucket_secret_id": BUCKET_ID,
}


@pytest.fixture
def delete_urls(httpx2_mock: MockRouter) -> list[dict[str, str]]:
    httpx2_mock.delete(DELETE_URL).respond(204)
    return [{"artifact_id": ARTIFACT_ID, "name": "feature-review", "url": DELETE_URL}]


@pytest.fixture
def file_details() -> Iterator[Mock]:
    with patch("luml_api.resources.skills.ModelFileHandler") as handler_cls:
        handler_cls.return_value.artifact_details.return_value = Mock(
            file_name="feature-review.luml",
            extra_values={},
            manifest={"artifact_type": "skill"},
            file_hash="abc",
            file_index={"skill/SKILL.md": (512, 100)},
            size=2048,
        )
        yield handler_cls


@pytest.fixture
def upload_service() -> Iterator[Mock]:
    with patch("luml_api.resources.skills.UploadService") as service_cls:
        service_cls.return_value.upload_file.return_value = Mock(status_code=200)
        yield service_cls.return_value.upload_file


@pytest.fixture
def async_upload_service() -> Iterator[AsyncMock]:
    with patch("luml_api.resources.skills.AsyncUploadService") as service_cls:
        upload = AsyncMock(return_value=Mock(status_code=200))
        service_cls.return_value.upload_file = upload
        yield upload


def test_artifact_of_an_organization_skill_has_no_collection() -> None:
    assert Artifact.model_validate(_artifact()).collection_id is None


def test_choose_bucket(mock_sync_client: Mock) -> None:
    mock_sync_client.put.return_value = {"bucket_secret_id": BUCKET_ID}

    bucket = SkillResource(mock_sync_client).choose_bucket(BUCKET_ID)

    mock_sync_client.put.assert_called_once_with(
        f"{SKILLS}/bucket", json={"bucket_secret_id": BUCKET_ID}
    )
    assert bucket.bucket_secret_id == BUCKET_ID


def test_get_by_id_and_by_name(mock_sync_client: Mock) -> None:
    resource = SkillResource(mock_sync_client)
    mock_sync_client.get.return_value = _skill()
    by_id = resource.get(SKILL_ID)
    mock_sync_client.get.assert_called_with(f"{SKILLS}/{SKILL_ID}")

    mock_sync_client.get.return_value = [_skill(), _skill(id=BUCKET_ID, name="x")]
    by_name = resource.get("feature-review")
    mock_sync_client.get.assert_called_with(SKILLS)

    assert by_id is not None
    assert by_name is not None
    assert by_name.id == by_id.id == SKILL_ID
    assert by_id.agents[0].stage_name == "Staging"
    assert resource.get("missing") is None


def test_upload_creates_uploads_and_marks_uploaded(
    mock_sync_client: Mock, file_details: Mock, upload_service: Mock
) -> None:
    mock_sync_client.post.return_value = {
        "skill": _skill(latest_version=None),
        "version": _version(),
        "upload_details": UPLOAD_DETAILS,
    }
    mock_sync_client.patch.return_value = _version()
    mock_sync_client.get.return_value = _skill()

    skill = SkillResource(mock_sync_client).upload("feature-review.luml")

    payload = mock_sync_client.post.call_args.kwargs["json"]
    assert mock_sync_client.post.call_args.args == (SKILLS,)
    assert payload["file_name"] == "feature-review.luml"
    assert payload["size"] == 2048
    assert upload_service.call_args.kwargs["file_path"] == "feature-review.luml"
    mock_sync_client.patch.assert_called_once_with(
        f"{SKILLS}/{SKILL_ID}/versions/{VERSION_ID}", json={"status": "uploaded"}
    )
    assert skill.latest_version == 1
    mock_sync_client.delete.assert_not_called()


def test_upload_failure_deletes_the_skill(
    mock_sync_client: Mock,
    file_details: Mock,
    upload_service: Mock,
    delete_urls: list[dict[str, str]],
) -> None:
    mock_sync_client.post.side_effect = [
        {
            "skill": _skill(),
            "version": _version(),
            "upload_details": UPLOAD_DETAILS,
        },
        delete_urls,
    ]
    upload_service.return_value = Mock(status_code=403)

    with pytest.raises(FileUploadError, match="403"):
        SkillResource(mock_sync_client).upload("feature-review.luml")

    mock_sync_client.patch.assert_not_called()
    mock_sync_client.delete.assert_called_once_with(
        f"{SKILLS}/{SKILL_ID}", params=None, json=DELETED
    )


def test_upload_refuses_a_file_that_is_not_luml(
    mock_sync_client: Mock, file_details: Mock
) -> None:
    file_details.return_value.artifact_details.return_value.file_name = "model.fnnx"

    with pytest.raises(FileError, match=".luml"):
        SkillResource(mock_sync_client).upload("model.fnnx")

    mock_sync_client.post.assert_not_called()


def test_upload_version_failure_deletes_the_version(
    mock_sync_client: Mock,
    file_details: Mock,
    upload_service: Mock,
    delete_urls: list[dict[str, str]],
) -> None:
    mock_sync_client.post.side_effect = [
        {
            "version": _version(),
            "upload_details": UPLOAD_DETAILS,
        },
        delete_urls,
    ]
    upload_service.side_effect = FileUploadError("boom")

    with pytest.raises(FileUploadError, match="boom"):
        SkillResource(mock_sync_client).upload_version(SKILL_ID, "f.luml")

    assert mock_sync_client.post.call_args_list[0].args == (
        f"{SKILLS}/{SKILL_ID}/versions",
    )
    mock_sync_client.delete.assert_called_once_with(
        f"{SKILLS}/{SKILL_ID}/versions",
        params={"version_ids": [VERSION_ID]},
        json=DELETED,
    )


def test_upload_version_returns_the_uploaded_version(
    mock_sync_client: Mock, file_details: Mock, upload_service: Mock
) -> None:
    mock_sync_client.post.return_value = {
        "version": _version(),
        "upload_details": UPLOAD_DETAILS,
    }
    mock_sync_client.patch.return_value = _version() | {
        "artifact": _artifact() | {"status": "uploaded"}
    }

    version = SkillResource(mock_sync_client).upload_version(SKILL_ID, "f.luml")

    assert version.artifact.status == "uploaded"


def test_update_sends_stages_and_agents(mock_sync_client: Mock) -> None:
    mock_sync_client.patch.return_value = _skill()

    SkillResource(mock_sync_client).update(
        SKILL_ID,
        stages=[StageUpsertIn(id=STAGING_ID, name="Staging")],
        agents=[
            SkillAgentIn(agent_id=AGENT_ID, version_id=VERSION_ID),
            SkillAgentIn(agent_id=BUCKET_ID),
        ],
    )

    mock_sync_client.patch.assert_called_once_with(
        f"{SKILLS}/{SKILL_ID}",
        json={
            "stages": [{"id": STAGING_ID, "name": "Staging"}],
            "agents": [
                {"agent_id": AGENT_ID, "version_id": VERSION_ID},
                {"agent_id": BUCKET_ID},
            ],
        },
    )


def test_update_without_changes_sends_an_empty_body(mock_sync_client: Mock) -> None:
    mock_sync_client.patch.return_value = _skill()

    SkillResource(mock_sync_client).update(SKILL_ID)

    assert mock_sync_client.patch.call_args.kwargs["json"] == {}


def test_set_version_stage_by_name(mock_sync_client: Mock) -> None:
    mock_sync_client.get.return_value = _skill()
    mock_sync_client.patch.return_value = _version()

    SkillResource(mock_sync_client).set_version_stage(SKILL_ID, VERSION_ID, "Staging")

    mock_sync_client.patch.assert_called_once_with(
        f"{SKILLS}/{SKILL_ID}/versions/{VERSION_ID}", json={"stage_id": STAGING_ID}
    )


def test_set_version_stage_none_takes_it_out(mock_sync_client: Mock) -> None:
    mock_sync_client.patch.return_value = _version()

    SkillResource(mock_sync_client).set_version_stage(SKILL_ID, VERSION_ID, None)

    mock_sync_client.get.assert_not_called()
    assert mock_sync_client.patch.call_args.kwargs["json"] == {"stage_id": None}


def test_set_version_stage_unknown_name(mock_sync_client: Mock) -> None:
    mock_sync_client.get.return_value = _skill()

    with pytest.raises(ResourceNotFoundError):
        SkillResource(mock_sync_client).set_version_stage(SKILL_ID, VERSION_ID, "QA")

    mock_sync_client.patch.assert_not_called()


def test_versions_and_delete(
    mock_sync_client: Mock, delete_urls: list[dict[str, str]]
) -> None:
    resource = SkillResource(mock_sync_client)
    mock_sync_client.get.return_value = [_version()]
    mock_sync_client.post.side_effect = [delete_urls, []]

    versions = resource.list_versions(SKILL_ID)
    resource.delete_versions(SKILL_ID, [VERSION_ID])
    resource.delete(SKILL_ID)

    assert versions[0].artifact.collection_id is None
    path = f"{SKILLS}/{SKILL_ID}"
    params = {"version_ids": [VERSION_ID]}
    assert mock_sync_client.post.call_args_list == [
        call(f"{path}/versions/delete-urls", params=params),
        call(f"{path}/delete-urls", params=None),
    ]
    assert mock_sync_client.delete.call_args_list == [
        call(f"{path}/versions", params=params, json=DELETED),
        call(path, params=None, json={"deleted": [], "failed": []}),
    ]


@pytest.mark.parametrize("asynchronous", [False, True])
async def test_delete_reports_storage_failures_and_accepts_missing_files(
    mock_sync_client: Mock,
    mock_async_client: AsyncMock,
    httpx2_mock: MockRouter,
    asynchronous: bool,
) -> None:
    client = mock_async_client if asynchronous else mock_sync_client
    missing = f"{DELETE_URL}=missing"
    httpx2_mock.delete(missing).respond(404)
    httpx2_mock.delete(DELETE_URL).respond(403)
    client.post.return_value = [
        {"artifact_id": "missing", "name": "skill", "url": missing},
        {"artifact_id": ARTIFACT_ID, "name": "skill", "url": DELETE_URL},
    ]
    if asynchronous:
        with pytest.raises(FileError, match=ARTIFACT_ID):
            await AsyncSkillResource(mock_async_client).delete(
                SKILL_ID, agent_id=AGENT_ID
            )
    else:
        with pytest.raises(FileError, match=ARTIFACT_ID):
            SkillResource(mock_sync_client).delete(SKILL_ID, agent_id=AGENT_ID)
    path = f"{OWN_SKILLS}/{SKILL_ID}"
    client.post.assert_called_once_with(f"{path}/delete-urls", params=None)
    client.delete.assert_called_once_with(
        path, params=None, json={"deleted": ["missing"], "failed": [ARTIFACT_ID]}
    )


def test_download_uses_the_artifact_file_name(mock_sync_client: Mock) -> None:
    mock_sync_client.get.side_effect = [_version(), {"url": "https://bucket/x"}]

    with patch("luml_api.resources.skills.S3FileHandler") as handler_cls:
        SkillResource(mock_sync_client).download(SKILL_ID, VERSION_ID)

    assert mock_sync_client.get.call_args_list[1] == call(
        f"{SKILLS}/{SKILL_ID}/versions/{VERSION_ID}/download-url"
    )
    kwargs = handler_cls.return_value.download_file_with_progress.call_args.kwargs
    assert kwargs["url"] == "https://bucket/x"
    assert kwargs["file_path"] == "feature-review.luml"


def test_agent_skills(mock_sync_client: Mock) -> None:
    resource = SkillResource(mock_sync_client)
    mock_sync_client.get.return_value = [_agent_skill()]
    mock_sync_client.post.return_value = [_agent_skill()]
    mock_sync_client.patch.return_value = _agent_skill()

    assert resource.list_agent_skills(AGENT_ID)[0].version == 1
    resource.give(
        AGENT_ID,
        [
            AgentSkillIn(skill_id=SKILL_ID),
            AgentSkillIn(skill_id=BUCKET_ID, stage_id=STAGING_ID),
        ],
    )
    resource.change_agent_skill(AGENT_ID, SKILL_ID, stage_id=STAGING_ID)
    resource.take(AGENT_ID, SKILL_ID)

    mock_sync_client.get.assert_called_once_with(AGENT_SKILLS)
    mock_sync_client.post.assert_called_once_with(
        AGENT_SKILLS,
        json={
            "skills": [
                {"skill_id": SKILL_ID},
                {"skill_id": BUCKET_ID, "stage_id": STAGING_ID},
            ]
        },
    )
    mock_sync_client.patch.assert_called_once_with(
        f"{AGENT_SKILLS}/{SKILL_ID}", json={"stage_id": STAGING_ID}
    )
    mock_sync_client.delete.assert_called_once_with(f"{AGENT_SKILLS}/{SKILL_ID}")


@pytest.mark.parametrize(
    ("stage_id", "version_id"), [(None, None), (STAGING_ID, VERSION_ID)]
)
def test_change_agent_skill_needs_exactly_one_choice(
    mock_sync_client: Mock, stage_id: str | None, version_id: str | None
) -> None:
    with pytest.raises(ValueError, match="exactly one"):
        SkillResource(mock_sync_client).change_agent_skill(
            AGENT_ID, SKILL_ID, stage_id=stage_id, version_id=version_id
        )
    mock_sync_client.patch.assert_not_called()


@pytest.mark.asyncio
async def test_async_upload_failure_deletes_the_skill(
    mock_async_client: AsyncMock,
    file_details: Mock,
    async_upload_service: AsyncMock,
    delete_urls: list[dict[str, str]],
) -> None:
    mock_async_client.post.side_effect = [
        {
            "skill": _skill(),
            "version": _version(),
            "upload_details": UPLOAD_DETAILS,
        },
        delete_urls,
    ]
    async_upload_service.side_effect = FileUploadError("boom")

    with pytest.raises(FileUploadError):
        await AsyncSkillResource(mock_async_client).upload("feature-review.luml")

    mock_async_client.delete.assert_awaited_once_with(
        f"{SKILLS}/{SKILL_ID}", params=None, json=DELETED
    )


@pytest.mark.asyncio
async def test_async_upload_and_version(
    mock_async_client: AsyncMock, file_details: Mock, async_upload_service: AsyncMock
) -> None:
    resource = AsyncSkillResource(mock_async_client)
    mock_async_client.post.side_effect = [
        {"skill": _skill(), "version": _version(), "upload_details": UPLOAD_DETAILS},
        {"version": _version(), "upload_details": UPLOAD_DETAILS},
    ]
    mock_async_client.patch.return_value = _version()
    mock_async_client.get.return_value = _skill()

    skill = await resource.upload("feature-review.luml")
    version = await resource.upload_version(SKILL_ID, "feature-review.luml")

    assert skill.id == SKILL_ID
    assert version.id == VERSION_ID
    assert async_upload_service.await_count == 2
    mock_async_client.delete.assert_not_called()


@pytest.mark.asyncio
async def test_async_reads_and_agent_skills(
    mock_async_client: AsyncMock, delete_urls: list[dict[str, str]]
) -> None:
    resource = AsyncSkillResource(mock_async_client)
    mock_async_client.put.return_value = {"bucket_secret_id": BUCKET_ID}
    mock_async_client.get.side_effect = [
        [_skill()],
        _skill(),
        [_version()],
        _version(),
        {"url": "https://bucket/x"},
        [_agent_skill()],
    ]
    mock_async_client.post.side_effect = [[_agent_skill()], delete_urls, []]
    mock_async_client.patch.side_effect = [_version(), _skill(), _agent_skill()]

    await resource.choose_bucket(BUCKET_ID)
    assert (await resource.get("feature-review")) is not None
    await resource.set_version_stage(SKILL_ID, VERSION_ID, "Staging")
    await resource.list_versions(SKILL_ID)
    await resource.get_version(SKILL_ID, VERSION_ID)
    assert await resource.download_url(SKILL_ID, VERSION_ID) == "https://bucket/x"
    await resource.list_agent_skills(AGENT_ID)
    await resource.update(SKILL_ID, agents=[SkillAgentIn(agent_id=AGENT_ID)])
    await resource.give(AGENT_ID, [AgentSkillIn(skill_id=SKILL_ID)])
    await resource.change_agent_skill(AGENT_ID, SKILL_ID, version_id=VERSION_ID)
    await resource.delete_versions(SKILL_ID, [VERSION_ID])
    await resource.take(AGENT_ID, SKILL_ID)
    await resource.delete(SKILL_ID)

    assert mock_async_client.patch.call_args_list[0] == call(
        f"{SKILLS}/{SKILL_ID}/versions/{VERSION_ID}", json={"stage_id": STAGING_ID}
    )
    assert mock_async_client.patch.call_args_list[2] == call(
        f"{AGENT_SKILLS}/{SKILL_ID}", json={"version_id": VERSION_ID}
    )
    mock_async_client.delete.assert_any_await(
        f"{SKILLS}/{SKILL_ID}/versions",
        params={"version_ids": [VERSION_ID]},
        json=DELETED,
    )
    assert mock_async_client.delete.await_count == 3


@pytest.mark.asyncio
async def test_async_download(mock_async_client: AsyncMock) -> None:
    mock_async_client.get.side_effect = [_version(), {"url": "https://bucket/x"}]

    with patch("luml_api.resources.skills.S3FileHandler") as handler_cls:
        await AsyncSkillResource(mock_async_client).download(SKILL_ID, VERSION_ID)

    kwargs = handler_cls.return_value.download_file_with_progress.call_args.kwargs
    assert kwargs["file_path"] == "feature-review.luml"


OWN_SKILLS = f"/v1/organizations/{ORG}/agents/{AGENT_ID}/own-skills"


def test_own_skills_use_the_agents_paths(
    mock_sync_client: Mock,
    file_details: Mock,
    upload_service: Mock,
    delete_urls: list[dict[str, str]],
) -> None:
    resource = SkillResource(mock_sync_client)
    mock_sync_client.post.side_effect = [
        {"skill": _skill(), "version": _version(), "upload_details": UPLOAD_DETAILS},
        {"version": _version(), "upload_details": UPLOAD_DETAILS},
        delete_urls,
        [],
    ]
    mock_sync_client.patch.side_effect = [
        _version(),
        _version(),
        _version(),
        _agent_skill(),
    ]
    mock_sync_client.get.side_effect = [
        _skill(),
        _skill(),
        [_agent_skill()],
        [_agent_skill()],
        _skill(),
        {"url": "https://bucket/x"},
    ]

    resource.upload("feature-review.luml", agent_id=AGENT_ID)
    resource.upload_version(SKILL_ID, "feature-review.luml", agent_id=AGENT_ID)
    resource.set_version_stage(SKILL_ID, VERSION_ID, "Staging", agent_id=AGENT_ID)
    assert resource.list_own(AGENT_ID)[0].name == "feature-review"
    by_name = resource.get("feature-review", agent_id=AGENT_ID)
    assert by_name is not None
    assert resource.download_url(SKILL_ID, VERSION_ID, agent_id=AGENT_ID)
    resource.change_own(AGENT_ID, SKILL_ID, version_id=VERSION_ID)
    resource.delete_versions(SKILL_ID, [VERSION_ID], agent_id=AGENT_ID)
    resource.delete(SKILL_ID, agent_id=AGENT_ID)

    assert [c.args[0] for c in mock_sync_client.post.call_args_list] == [
        OWN_SKILLS,
        f"{OWN_SKILLS}/{SKILL_ID}/versions",
        f"{OWN_SKILLS}/{SKILL_ID}/versions/delete-urls",
        f"{OWN_SKILLS}/{SKILL_ID}/delete-urls",
    ]
    assert [c.args[0] for c in mock_sync_client.get.call_args_list] == [
        f"{OWN_SKILLS}/{SKILL_ID}",
        f"{OWN_SKILLS}/{SKILL_ID}",
        OWN_SKILLS,
        OWN_SKILLS,
        f"{OWN_SKILLS}/{SKILL_ID}",
        f"{OWN_SKILLS}/{SKILL_ID}/versions/{VERSION_ID}/download-url",
    ]
    assert mock_sync_client.patch.call_args_list[2] == call(
        f"{OWN_SKILLS}/{SKILL_ID}/versions/{VERSION_ID}",
        json={"stage_id": STAGING_ID},
    )
    assert mock_sync_client.patch.call_args_list[3] == call(
        f"{OWN_SKILLS}/{SKILL_ID}", json={"version_id": VERSION_ID}
    )
    assert [c.args[0] for c in mock_sync_client.delete.call_args_list] == [
        f"{OWN_SKILLS}/{SKILL_ID}/versions",
        f"{OWN_SKILLS}/{SKILL_ID}",
    ]


@pytest.mark.asyncio
async def test_async_own_skills_use_the_agents_paths(
    mock_async_client: AsyncMock, file_details: Mock, async_upload_service: AsyncMock
) -> None:
    resource = AsyncSkillResource(mock_async_client)
    mock_async_client.post.return_value = {
        "skill": _skill(),
        "version": _version(),
        "upload_details": UPLOAD_DETAILS,
    }
    mock_async_client.patch.side_effect = [_version(), _agent_skill()]
    mock_async_client.get.side_effect = [_skill(), [_agent_skill()], [], _skill()]

    await resource.upload("feature-review.luml", agent_id=AGENT_ID)
    assert (await resource.list_own(AGENT_ID))[0].version == 1
    assert await resource.get("missing", agent_id=AGENT_ID) is None
    await resource.change_own(AGENT_ID, SKILL_ID, stage_id=STAGING_ID)
    await resource.get(SKILL_ID, agent_id=AGENT_ID)

    assert mock_async_client.post.call_args.args == (OWN_SKILLS,)
    assert mock_async_client.patch.call_args_list[1] == call(
        f"{OWN_SKILLS}/{SKILL_ID}", json={"stage_id": STAGING_ID}
    )
    assert mock_async_client.get.call_args_list[-1] == call(f"{OWN_SKILLS}/{SKILL_ID}")


def _json_bodies(client_method: Mock | AsyncMock) -> list[Any]:
    bodies = [c.kwargs["json"] for c in client_method.call_args_list]
    json.dumps(bodies)
    return bodies


def test_stage_id_from_a_skill_is_accepted_and_sent_as_text(
    mock_sync_client: Mock,
) -> None:
    resource = SkillResource(mock_sync_client)
    staging_id = Skill.model_validate(_skill()).stages[0].id
    mock_sync_client.get.return_value = _skill()
    mock_sync_client.post.return_value = [_agent_skill()]
    mock_sync_client.patch.side_effect = [
        _skill(),
        _agent_skill(),
        _agent_skill(),
        _version(),
    ]

    resource.update(
        SKILL_ID, agents=[SkillAgentIn(agent_id=AGENT_ID, stage_id=staging_id)]
    )
    resource.give(AGENT_ID, [AgentSkillIn(skill_id=SKILL_ID, stage_id=staging_id)])
    resource.change_agent_skill(AGENT_ID, SKILL_ID, stage_id=staging_id)
    resource.change_own(AGENT_ID, SKILL_ID, stage_id=staging_id)
    resource.set_version_stage(SKILL_ID, VERSION_ID, staging_id)

    assert _json_bodies(mock_sync_client.patch) == [
        {"agents": [{"agent_id": AGENT_ID, "stage_id": STAGING_ID}]},
        {"stage_id": STAGING_ID},
        {"stage_id": STAGING_ID},
        {"stage_id": STAGING_ID},
    ]
    assert _json_bodies(mock_sync_client.post) == [
        {"skills": [{"skill_id": SKILL_ID, "stage_id": STAGING_ID}]}
    ]


@pytest.mark.asyncio
async def test_async_stage_id_from_a_skill_is_accepted_and_sent_as_text(
    mock_async_client: AsyncMock,
) -> None:
    resource = AsyncSkillResource(mock_async_client)
    staging_id = Skill.model_validate(_skill()).stages[0].id
    mock_async_client.get.return_value = _skill()
    mock_async_client.post.return_value = [_agent_skill()]
    mock_async_client.patch.side_effect = [
        _skill(),
        _agent_skill(),
        _agent_skill(),
        _version(),
    ]

    await resource.update(
        SKILL_ID, agents=[SkillAgentIn(agent_id=AGENT_ID, stage_id=staging_id)]
    )
    await resource.give(
        AGENT_ID, [AgentSkillIn(skill_id=SKILL_ID, stage_id=staging_id)]
    )
    await resource.change_agent_skill(AGENT_ID, SKILL_ID, stage_id=staging_id)
    await resource.change_own(AGENT_ID, SKILL_ID, stage_id=staging_id)
    await resource.set_version_stage(SKILL_ID, VERSION_ID, staging_id)

    assert _json_bodies(mock_async_client.patch) == [
        {"agents": [{"agent_id": AGENT_ID, "stage_id": STAGING_ID}]},
        {"stage_id": STAGING_ID},
        {"stage_id": STAGING_ID},
        {"stage_id": STAGING_ID},
    ]
    assert _json_bodies(mock_async_client.post) == [
        {"skills": [{"skill_id": SKILL_ID, "stage_id": STAGING_ID}]}
    ]
