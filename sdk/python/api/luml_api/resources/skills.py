import asyncio
import builtins
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any
from uuid import UUID

from luml_api._exceptions import FileError, FileUploadError, ResourceNotFoundError
from luml_api._types import (
    AgentSkill,
    AgentSkillIn,
    ArtifactDeleteURL,
    CreatedSkill,
    CreatedSkillVersion,
    Skill,
    SkillAgentIn,
    SkillsBucket,
    SkillVersion,
    StageUpsertIn,
    UploadDetails,
    is_uuid,
)
from luml_api._utils import find_by_value
from luml_api.handlers.base_file_handler import BaseFileHandler
from luml_api.handlers.model_artifacts import ModelFileHandler
from luml_api.handlers.s3_file_handler import S3FileHandler
from luml_api.services.upload_service import AsyncUploadService, UploadService
from luml_api.utils.progress import BaseProgressHandler

if TYPE_CHECKING:
    from luml_api._client import AsyncLumlClient, LumlClient


def _artifact_payload(file_path: str) -> tuple[dict[str, Any], int, str]:
    details = ModelFileHandler(file_path).artifact_details()
    if not details.file_name.endswith(".luml"):
        raise FileError("A skill artifact is a .luml file")
    payload = {
        "file_name": details.file_name,
        "extra_values": details.extra_values,
        "manifest": details.manifest,
        "file_hash": details.file_hash,
        "file_index": details.file_index,
        "size": details.size,
    }
    return payload, details.size, details.file_name


def _check_uploaded(status_code: int) -> None:
    if not 200 <= status_code < 300:
        raise FileUploadError(f" Status {status_code}.")


def _deletion_report(
    urls: list[ArtifactDeleteURL], results: Iterable[bool]
) -> dict[str, list[str]]:
    report: dict[str, list[str]] = {"deleted": [], "failed": []}
    for entry, deleted in zip(urls, results, strict=True):
        report["deleted" if deleted else "failed"].append(entry.artifact_id)
    return report


def _check_deleted(report: dict[str, list[str]]) -> None:
    if report["failed"]:
        raise FileError(
            "Could not delete skill files from the bucket for artifacts "
            + ", ".join(report["failed"])
        )


def _version_change(
    stage_id: UUID | str | None, version_id: str | None
) -> dict[str, str]:
    if (stage_id is None) == (version_id is None):
        raise ValueError("Pass exactly one of stage_id and version_id")
    return {"stage_id": str(stage_id)} if stage_id else {"version_id": str(version_id)}


def _stage_id(skill: Skill, stage: UUID | str) -> str:
    if isinstance(stage, UUID) or is_uuid(stage):
        return str(stage)
    found = find_by_value(skill.stages, stage, condition=lambda s: s.name == stage)
    if found is None:
        raise ResourceNotFoundError("Stage", stage, all_values=skill.stages)
    return str(found.id)


def _skills_path(organization: str | None, agent_id: str | None, *parts: str) -> str:
    base = f"/v1/organizations/{organization}"
    base += f"/agents/{agent_id}/own-skills" if agent_id else "/skills"
    return "/".join([base, *parts])


def _update_payload(
    stages: builtins.list[StageUpsertIn] | None,
    agents: builtins.list[SkillAgentIn] | None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    if stages is not None:
        payload["stages"] = [stage.model_dump(mode="json") for stage in stages]
    if agents is not None:
        payload["agents"] = [
            agent.model_dump(mode="json", exclude_none=True) for agent in agents
        ]
    return payload


class SkillResource:
    """Skills of the configured organization and the skills of its agents.

    A skill is a track of skill artifacts outside any orbit: each version is one
    `.luml` file built with the SDK (`python -m luml pack-skill <folder>`). An
    agent with a skill follows a stage or is pinned to a version. Only owners
    and admins of the organization manage skills.

    An agent's own skills belong to that agent only and are stored in its
    bucket. Pass `agent_id=` to the skill and version methods to work on them;
    who may change them follows the agent's level (`own_skills` in the agent's
    permissions).
    """

    def __init__(self, client: "LumlClient") -> None:
        self._client = client

    def _path(self, *parts: str, agent_id: str | None = None) -> str:
        return _skills_path(self._client.organization, agent_id, *parts)

    def _agent_path(self, agent_id: str, *parts: str) -> str:
        return "/".join(
            [
                f"/v1/organizations/{self._client.organization}/agents/{agent_id}/skills",
                *parts,
            ]
        )

    def _upload(
        self,
        upload_details: UploadDetails,
        file_path: str,
        size: int,
        file_name: str,
        on_progress: BaseProgressHandler | None,
    ) -> None:
        response = UploadService(self._client.bucket_secrets).upload_file(
            upload_details=upload_details,
            file_path=file_path,
            file_size=size,
            file_name=file_name,
            on_progress=on_progress,
        )
        _check_uploaded(response.status_code)

    def choose_bucket(self, bucket_secret_id: str) -> SkillsBucket:
        """
        Choose the organization's bucket for skills, once.

        Raises:
            ConflictError: If the bucket was already chosen; it cannot change.
            NotFoundError: If the organization has no such bucket.
        """
        return SkillsBucket.model_validate(
            self._client.put(
                self._path("bucket"), json={"bucket_secret_id": bucket_secret_id}
            )
        )

    def list(self) -> builtins.list[Skill]:
        """List the organization's skills by name; empty while no bucket is chosen."""
        return [Skill.model_validate(skill) for skill in self._client.get(self._path())]

    def get(self, skill_value: str, *, agent_id: str | None = None) -> Skill | None:
        """
        Get a skill by ID or name; with `agent_id`, one of that agent's own.

        Example:
        ```python
        skill = client.skills.get("feature-review")
        skill.latest_version, [agent.name for agent in skill.agents]
        ```
        """
        if is_uuid(skill_value):
            return Skill.model_validate(
                self._client.get(self._path(skill_value, agent_id=agent_id))
            )
        if agent_id is not None:
            own = find_by_value(
                self.list_own(agent_id),
                skill_value,
                lambda skill: skill.name == skill_value,
            )
            if own is None:
                return None
            return self.get(own.skill_id, agent_id=agent_id)
        return find_by_value(
            self.list(), skill_value, lambda skill: skill.name == skill_value
        )

    def upload(
        self,
        file_path: str,
        on_progress: BaseProgressHandler | None = None,
        *,
        agent_id: str | None = None,
    ) -> Skill:
        """
        Add a skill from a skill artifact; it becomes v1.

        The skill's name and description come from the artifact's `SKILL.md`.
        It gets the stages Production and Staging. When the upload fails, the
        skill is deleted again and the error is raised. With `agent_id` it is
        an own skill of that agent, which gets it pinned to v1.

        Raises:
            ConflictError: If no bucket is chosen for skills, or a skill with
                that name exists. For an own skill: if the agent is retired,
                did not declare skills, or the organization gave it a skill of
                that name.
            UnprocessableEntityError: If the file is not a skill artifact.
        """
        payload, size, file_name = _artifact_payload(file_path)
        created = CreatedSkill.model_validate(
            self._client.post(self._path(agent_id=agent_id), json=payload)
        )
        try:
            self._upload(
                created.upload_details, file_path, size, file_name, on_progress
            )
            self._mark_uploaded(created.skill.id, created.version.id, agent_id=agent_id)
        except Exception:
            self.delete(created.skill.id, agent_id=agent_id)
            raise
        skill = self.get(created.skill.id, agent_id=agent_id)
        assert skill is not None
        return skill

    def update(
        self,
        skill_id: str,
        stages: builtins.list[StageUpsertIn] | None = None,
        agents: builtins.list[SkillAgentIn] | None = None,
    ) -> Skill:
        """
        Change a skill's stages and the agents that have it.

        `stages` is the whole list, as in `client.tracks.update`: a stage left
        out is removed, and agents that followed it stay pinned to the version
        they have. `agents` is the whole list of active agents with the skill:
        an agent left out loses it. Retired agents are never listed.

        Example:
        ```python
        from luml_api._types import SkillAgentIn

        client.skills.update(
            skill.id,
            agents=[
                SkillAgentIn(agent_id=orbie_id, version_id=v3.id),
                SkillAgentIn(agent_id=codie_id, stage_id=staging.id),
            ],
        )
        ```
        """
        return Skill.model_validate(
            self._client.patch(
                self._path(skill_id), json=_update_payload(stages, agents)
            )
        )

    def delete(self, skill_id: str, *, agent_id: str | None = None) -> None:
        """Delete a skill with all its versions and take it from every agent."""
        self._delete_files(self._path(skill_id, agent_id=agent_id))

    def _delete_files(
        self, path: str, version_ids: builtins.list[str] | None = None
    ) -> None:
        params = {"version_ids": version_ids} if version_ids is not None else None
        response = self._client.post(f"{path}/delete-urls", params=params)
        urls = [ArtifactDeleteURL.model_validate(entry) for entry in response]
        with ThreadPoolExecutor() as executor:
            results = executor.map(
                BaseFileHandler.delete_file, (entry.url for entry in urls)
            )
            report = _deletion_report(urls, results)
        self._client.delete(path, params=params, json=report)
        _check_deleted(report)

    def list_versions(
        self, skill_id: str, *, agent_id: str | None = None
    ) -> builtins.list[SkillVersion]:
        """List a skill's versions, newest first, with the agents using each."""
        return [
            SkillVersion.model_validate(version)
            for version in self._client.get(
                self._path(skill_id, "versions", agent_id=agent_id)
            )
        ]

    def get_version(
        self, skill_id: str, version_id: str, *, agent_id: str | None = None
    ) -> SkillVersion:
        return SkillVersion.model_validate(
            self._client.get(
                self._path(skill_id, "versions", version_id, agent_id=agent_id)
            )
        )

    def upload_version(
        self,
        skill_id: str,
        file_path: str,
        on_progress: BaseProgressHandler | None = None,
        *,
        agent_id: str | None = None,
    ) -> SkillVersion:
        """
        Add the next version of a skill from a skill artifact.

        When the upload fails, the version is deleted again and the error is
        raised.

        Raises:
            UnprocessableEntityError: If the artifact has another skill name.
        """
        payload, size, file_name = _artifact_payload(file_path)
        created = CreatedSkillVersion.model_validate(
            self._client.post(
                self._path(skill_id, "versions", agent_id=agent_id), json=payload
            )
        )
        try:
            self._upload(
                created.upload_details, file_path, size, file_name, on_progress
            )
            return self._mark_uploaded(skill_id, created.version.id, agent_id=agent_id)
        except Exception:
            self.delete_versions(skill_id, [created.version.id], agent_id=agent_id)
            raise

    def _mark_uploaded(
        self, skill_id: str, version_id: str, *, agent_id: str | None = None
    ) -> SkillVersion:
        return SkillVersion.model_validate(
            self._client.patch(
                self._path(skill_id, "versions", version_id, agent_id=agent_id),
                json={"status": "uploaded"},
            )
        )

    def set_version_stage(
        self,
        skill_id: str,
        version_id: str,
        stage: UUID | str | None,
        *,
        agent_id: str | None = None,
    ) -> SkillVersion:
        """
        Put a version in a stage, by stage name or ID; `None` takes it out.

        The stage leaves the version it was on, and agents that follow the
        stage move to this version.
        """
        stage_id = None
        if stage is not None:
            skill = self.get(skill_id, agent_id=agent_id)
            assert skill is not None
            stage_id = _stage_id(skill, stage)
        return SkillVersion.model_validate(
            self._client.patch(
                self._path(skill_id, "versions", version_id, agent_id=agent_id),
                json={"stage_id": stage_id},
            )
        )

    def delete_versions(
        self,
        skill_id: str,
        version_ids: builtins.list[str],
        *,
        agent_id: str | None = None,
    ) -> None:
        """
        Delete versions of a skill with their artifacts.

        Raises:
            ConflictError: If an active agent is pinned to one of them.
        """
        self._delete_files(
            self._path(skill_id, "versions", agent_id=agent_id), version_ids
        )

    def download_url(
        self, skill_id: str, version_id: str, *, agent_id: str | None = None
    ) -> str:
        response = self._client.get(
            self._path(
                skill_id, "versions", version_id, "download-url", agent_id=agent_id
            )
        )
        return response["url"]

    def download(
        self,
        skill_id: str,
        version_id: str,
        file_path: str | None = None,
        *,
        agent_id: str | None = None,
    ) -> None:
        """Save a version's `.luml` file, by default under its own file name."""
        if file_path is None:
            file_path = self.get_version(
                skill_id, version_id, agent_id=agent_id
            ).artifact.file_name
        S3FileHandler().download_file_with_progress(
            url=self.download_url(skill_id, version_id, agent_id=agent_id),
            file_path=file_path,
            file_name=f'skill version id="{version_id}"',
        )

    def list_agent_skills(self, agent_id: str) -> builtins.list[AgentSkill]:
        """List the organization's skills an agent has, with its versions."""
        return [
            AgentSkill.model_validate(skill)
            for skill in self._client.get(self._agent_path(agent_id))
        ]

    def give(
        self, agent_id: str, skills: builtins.list[AgentSkillIn]
    ) -> builtins.list[AgentSkill]:
        """
        Give organization skills to an agent; returns all of its skills.

        Raises:
            ConflictError: If the agent is retired or did not declare skills.
        """
        return [
            AgentSkill.model_validate(skill)
            for skill in self._client.post(
                self._agent_path(agent_id),
                json={
                    "skills": [
                        skill.model_dump(mode="json", exclude_none=True)
                        for skill in skills
                    ]
                },
            )
        ]

    def change_agent_skill(
        self,
        agent_id: str,
        skill_id: str,
        *,
        stage_id: UUID | str | None = None,
        version_id: str | None = None,
    ) -> AgentSkill:
        """Make an agent follow a stage or pin it to a version; pass exactly one."""
        return AgentSkill.model_validate(
            self._client.patch(
                self._agent_path(agent_id, skill_id),
                json=_version_change(stage_id, version_id),
            )
        )

    def take(self, agent_id: str, skill_id: str) -> None:
        """Take an organization skill away from an agent."""
        return self._client.delete(self._agent_path(agent_id, skill_id))

    def list_own(self, agent_id: str) -> builtins.list[AgentSkill]:
        """List an agent's own skills, with the versions it gets."""
        return [
            AgentSkill.model_validate(skill)
            for skill in self._client.get(self._path(agent_id=agent_id))
        ]

    def change_own(
        self,
        agent_id: str,
        skill_id: str,
        *,
        stage_id: UUID | str | None = None,
        version_id: str | None = None,
    ) -> AgentSkill:
        """Make an agent follow a stage of its own skill or pin it to a version."""
        return AgentSkill.model_validate(
            self._client.patch(
                self._path(skill_id, agent_id=agent_id),
                json=_version_change(stage_id, version_id),
            )
        )


class AsyncSkillResource:
    """Async variant of `SkillResource`."""

    def __init__(self, client: "AsyncLumlClient") -> None:
        self._client = client

    def _path(self, *parts: str, agent_id: str | None = None) -> str:
        return _skills_path(self._client.organization, agent_id, *parts)

    def _agent_path(self, agent_id: str, *parts: str) -> str:
        return "/".join(
            [
                f"/v1/organizations/{self._client.organization}/agents/{agent_id}/skills",
                *parts,
            ]
        )

    async def _upload(
        self,
        upload_details: UploadDetails,
        file_path: str,
        size: int,
        file_name: str,
        on_progress: BaseProgressHandler | None,
    ) -> None:
        response = await AsyncUploadService(self._client.bucket_secrets).upload_file(
            upload_details=upload_details,
            file_path=file_path,
            file_size=size,
            file_name=file_name,
            on_progress=on_progress,
        )
        _check_uploaded(response.status_code)

    async def choose_bucket(self, bucket_secret_id: str) -> SkillsBucket:
        """Async variant of `SkillResource.choose_bucket`."""
        return SkillsBucket.model_validate(
            await self._client.put(
                self._path("bucket"), json={"bucket_secret_id": bucket_secret_id}
            )
        )

    async def list(self) -> builtins.list[Skill]:
        """Async variant of `SkillResource.list`."""
        return [
            Skill.model_validate(skill)
            for skill in await self._client.get(self._path())
        ]

    async def get(
        self, skill_value: str, *, agent_id: str | None = None
    ) -> Skill | None:
        """Async variant of `SkillResource.get`."""
        if is_uuid(skill_value):
            return Skill.model_validate(
                await self._client.get(self._path(skill_value, agent_id=agent_id))
            )
        if agent_id is not None:
            own = find_by_value(
                await self.list_own(agent_id),
                skill_value,
                lambda skill: skill.name == skill_value,
            )
            if own is None:
                return None
            return await self.get(own.skill_id, agent_id=agent_id)
        return find_by_value(
            await self.list(), skill_value, lambda skill: skill.name == skill_value
        )

    async def upload(
        self,
        file_path: str,
        on_progress: BaseProgressHandler | None = None,
        *,
        agent_id: str | None = None,
    ) -> Skill:
        """Async variant of `SkillResource.upload`."""
        payload, size, file_name = _artifact_payload(file_path)
        created = CreatedSkill.model_validate(
            await self._client.post(self._path(agent_id=agent_id), json=payload)
        )
        try:
            await self._upload(
                created.upload_details, file_path, size, file_name, on_progress
            )
            await self._mark_uploaded(
                created.skill.id, created.version.id, agent_id=agent_id
            )
        except Exception:
            await self.delete(created.skill.id, agent_id=agent_id)
            raise
        skill = await self.get(created.skill.id, agent_id=agent_id)
        assert skill is not None
        return skill

    async def update(
        self,
        skill_id: str,
        stages: builtins.list[StageUpsertIn] | None = None,
        agents: builtins.list[SkillAgentIn] | None = None,
    ) -> Skill:
        """Async variant of `SkillResource.update`."""
        return Skill.model_validate(
            await self._client.patch(
                self._path(skill_id), json=_update_payload(stages, agents)
            )
        )

    async def delete(self, skill_id: str, *, agent_id: str | None = None) -> None:
        """Async variant of `SkillResource.delete`."""
        await self._delete_files(self._path(skill_id, agent_id=agent_id))

    async def _delete_files(
        self, path: str, version_ids: builtins.list[str] | None = None
    ) -> None:
        params = {"version_ids": version_ids} if version_ids is not None else None
        response = await self._client.post(f"{path}/delete-urls", params=params)
        urls = [ArtifactDeleteURL.model_validate(entry) for entry in response]
        results = await asyncio.gather(
            *(BaseFileHandler.delete_file_async(entry.url) for entry in urls)
        )
        report = _deletion_report(urls, results)
        await self._client.delete(path, params=params, json=report)
        _check_deleted(report)

    async def list_versions(
        self, skill_id: str, *, agent_id: str | None = None
    ) -> builtins.list[SkillVersion]:
        """Async variant of `SkillResource.list_versions`."""
        return [
            SkillVersion.model_validate(version)
            for version in await self._client.get(
                self._path(skill_id, "versions", agent_id=agent_id)
            )
        ]

    async def get_version(
        self, skill_id: str, version_id: str, *, agent_id: str | None = None
    ) -> SkillVersion:
        return SkillVersion.model_validate(
            await self._client.get(
                self._path(skill_id, "versions", version_id, agent_id=agent_id)
            )
        )

    async def upload_version(
        self,
        skill_id: str,
        file_path: str,
        on_progress: BaseProgressHandler | None = None,
        *,
        agent_id: str | None = None,
    ) -> SkillVersion:
        """Async variant of `SkillResource.upload_version`."""
        payload, size, file_name = _artifact_payload(file_path)
        created = CreatedSkillVersion.model_validate(
            await self._client.post(
                self._path(skill_id, "versions", agent_id=agent_id), json=payload
            )
        )
        try:
            await self._upload(
                created.upload_details, file_path, size, file_name, on_progress
            )
            return await self._mark_uploaded(
                skill_id, created.version.id, agent_id=agent_id
            )
        except Exception:
            await self.delete_versions(
                skill_id, [created.version.id], agent_id=agent_id
            )
            raise

    async def _mark_uploaded(
        self, skill_id: str, version_id: str, *, agent_id: str | None = None
    ) -> SkillVersion:
        return SkillVersion.model_validate(
            await self._client.patch(
                self._path(skill_id, "versions", version_id, agent_id=agent_id),
                json={"status": "uploaded"},
            )
        )

    async def set_version_stage(
        self,
        skill_id: str,
        version_id: str,
        stage: UUID | str | None,
        *,
        agent_id: str | None = None,
    ) -> SkillVersion:
        """Async variant of `SkillResource.set_version_stage`."""
        stage_id = None
        if stage is not None:
            skill = await self.get(skill_id, agent_id=agent_id)
            assert skill is not None
            stage_id = _stage_id(skill, stage)
        return SkillVersion.model_validate(
            await self._client.patch(
                self._path(skill_id, "versions", version_id, agent_id=agent_id),
                json={"stage_id": stage_id},
            )
        )

    async def delete_versions(
        self,
        skill_id: str,
        version_ids: builtins.list[str],
        *,
        agent_id: str | None = None,
    ) -> None:
        """Async variant of `SkillResource.delete_versions`."""
        await self._delete_files(
            self._path(skill_id, "versions", agent_id=agent_id), version_ids
        )

    async def download_url(
        self, skill_id: str, version_id: str, *, agent_id: str | None = None
    ) -> str:
        response = await self._client.get(
            self._path(
                skill_id, "versions", version_id, "download-url", agent_id=agent_id
            )
        )
        return response["url"]

    async def download(
        self,
        skill_id: str,
        version_id: str,
        file_path: str | None = None,
        *,
        agent_id: str | None = None,
    ) -> None:
        """Async variant of `SkillResource.download`."""
        if file_path is None:
            version = await self.get_version(skill_id, version_id, agent_id=agent_id)
            file_path = version.artifact.file_name
        S3FileHandler().download_file_with_progress(
            url=await self.download_url(skill_id, version_id, agent_id=agent_id),
            file_path=file_path,
            file_name=f'skill version id="{version_id}"',
        )

    async def list_agent_skills(self, agent_id: str) -> builtins.list[AgentSkill]:
        """Async variant of `SkillResource.list_agent_skills`."""
        return [
            AgentSkill.model_validate(skill)
            for skill in await self._client.get(self._agent_path(agent_id))
        ]

    async def give(
        self, agent_id: str, skills: builtins.list[AgentSkillIn]
    ) -> builtins.list[AgentSkill]:
        """Async variant of `SkillResource.give`."""
        return [
            AgentSkill.model_validate(skill)
            for skill in await self._client.post(
                self._agent_path(agent_id),
                json={
                    "skills": [
                        skill.model_dump(mode="json", exclude_none=True)
                        for skill in skills
                    ]
                },
            )
        ]

    async def change_agent_skill(
        self,
        agent_id: str,
        skill_id: str,
        *,
        stage_id: UUID | str | None = None,
        version_id: str | None = None,
    ) -> AgentSkill:
        """Async variant of `SkillResource.change_agent_skill`."""
        return AgentSkill.model_validate(
            await self._client.patch(
                self._agent_path(agent_id, skill_id),
                json=_version_change(stage_id, version_id),
            )
        )

    async def take(self, agent_id: str, skill_id: str) -> None:
        """Async variant of `SkillResource.take`."""
        return await self._client.delete(self._agent_path(agent_id, skill_id))

    async def list_own(self, agent_id: str) -> builtins.list[AgentSkill]:
        """Async variant of `SkillResource.list_own`."""
        return [
            AgentSkill.model_validate(skill)
            for skill in await self._client.get(self._path(agent_id=agent_id))
        ]

    async def change_own(
        self,
        agent_id: str,
        skill_id: str,
        *,
        stage_id: UUID | str | None = None,
        version_id: str | None = None,
    ) -> AgentSkill:
        """Async variant of `SkillResource.change_own`."""
        return AgentSkill.model_validate(
            await self._client.patch(
                self._path(skill_id, agent_id=agent_id),
                json=_version_change(stage_id, version_id),
            )
        )
