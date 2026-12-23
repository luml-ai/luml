from uuid import UUID, uuid4

from luml.clients.base_storage_client import BaseStorageClient
from luml.clients.storage_factory import create_storage_client
from luml.handlers.permissions import PermissionsHandler, orbit_author_name
from luml.infra.db import engine
from luml.infra.exceptions import (
    ApplicationError,
    ArtifactTypeMismatchError,
    BucketSecretNotFoundError,
    InsufficientPermissionsError,
    InvalidSkillArtifactError,
)
from luml.repositories.agents import AgentRepository
from luml.repositories.bucket_secrets import BucketSecretRepository
from luml.repositories.skills import SkillDelivery, SkillRepository, SkillScope
from luml.repositories.users import UserRepository
from luml.schemas.agent import SetupSkill
from luml.schemas.artifacts import (
    ArtifactCreate,
    ArtifactDeleteURL,
    ArtifactIn,
    ArtifactStatus,
    ArtifactType,
    LumlArtifactManifest,
)
from luml.schemas.permissions import Action, Resource
from luml.schemas.skill_artifacts import check_skill_artifact
from luml.schemas.skills import (
    AgentSkill,
    AgentSkillChangeIn,
    AgentSkillsGiveIn,
    Skill,
    SkillCreated,
    SkillFileDeletion,
    SkillUpdateIn,
    SkillVersion,
    SkillVersionCreated,
    SkillVersionUpdateIn,
)
from luml.schemas.storage import AzureUploadDetails, S3UploadDetails


class SkillHandler:
    __repository = SkillRepository(engine)
    __agents = AgentRepository(engine)
    __users = UserRepository(engine)
    __buckets = BucketSecretRepository(engine)
    __permissions = PermissionsHandler()

    async def _check(
        self, organization_id: UUID, user_id: UUID, action: Action
    ) -> None:
        await self.__permissions.check_permissions(
            organization_id, user_id, Resource.SKILL, action
        )

    async def _authorize(
        self, user_id: UUID, scope: SkillScope, action: Action
    ) -> None:
        """The organization's skills follow the role; an agent's own skills are read
        by whoever manages the agent and changed by those with `own_skills`."""
        if scope.agent_id is None:
            await self._check(scope.organization_id, user_id, action)
            return
        await self.__permissions.check_permissions(
            scope.organization_id, user_id, Resource.AGENT, Action.READ
        )
        viewer = await self.__agents.viewer(scope.organization_id, user_id)
        agent = await self.__agents.get_agent(scope.organization_id, scope.agent_id)
        if action in (Action.LIST, Action.READ):
            allowed = viewer.manages(agent)
        else:
            allowed = "own_skills" in viewer.permissions(agent)
        if not allowed:
            raise InsufficientPermissionsError()

    async def _storage(self, bucket_secret_id: UUID) -> BaseStorageClient:
        secret = await self.__buckets.get_bucket_secret(bucket_secret_id)
        if secret is None:
            raise BucketSecretNotFoundError()
        return create_storage_client(secret.type)(secret)  # ty: ignore[invalid-argument-type]

    async def _bucket(self, scope: SkillScope) -> UUID:
        bucket = await self.__repository.bucket(scope)
        if bucket is None:
            raise ApplicationError(
                "Choose a bucket for skills first"
                if scope.agent_id is None
                else "The agent has no bucket",
                409,
            )
        return bucket

    @staticmethod
    def _skill_artifact(
        scope: SkillScope, artifact: ArtifactIn, author: str
    ) -> ArtifactCreate:
        if artifact.type is not None and artifact.type != ArtifactType.SKILL:
            raise ArtifactTypeMismatchError(
                "Artifact's real type does not match the type you specified."
            )
        check_skill_artifact(artifact.manifest, list(artifact.file_index))
        manifest = artifact.manifest
        if not isinstance(manifest, LumlArtifactManifest) or manifest.type != "skill":
            raise InvalidSkillArtifactError(
                "manifest.json: artifact_type must be 'skill'"
            )
        unique_id = uuid4().hex
        folder = f"organization-{scope.organization_id}"
        if scope.agent_id is not None:
            folder += f"/agents/{scope.agent_id}"
        return ArtifactCreate(
            collection_id=None,
            file_name=artifact.file_name,
            name=manifest.name,
            description=artifact.description or manifest.description,
            extra_values=artifact.extra_values,
            manifest=manifest,
            file_hash=artifact.file_hash,
            file_index=artifact.file_index,
            bucket_location=f"{folder}/skills/{unique_id}-{artifact.file_name}",
            size=artifact.size,
            unique_identifier=unique_id,
            tags=artifact.tags,
            status=ArtifactStatus.PENDING_UPLOAD,
            created_by_user=author,
            type=ArtifactType.SKILL,
        )

    async def _skill_create(
        self, user_id: UUID, scope: SkillScope, artifact: ArtifactIn
    ) -> tuple[ArtifactCreate, str]:
        author = await orbit_author_name(user_id, self.__users)
        return self._skill_artifact(scope, artifact, author), author

    async def _upload(
        self, scope: SkillScope, create: ArtifactCreate
    ) -> S3UploadDetails | AzureUploadDetails:
        storage = await self._storage(await self._bucket(scope))
        return await storage.create_upload(create.bucket_location, create.size)

    async def file_delete_urls(
        self,
        scope: SkillScope,
        skill_id: UUID | None = None,
        version_ids: list[UUID] | None = None,
    ) -> list[ArtifactDeleteURL]:
        bucket = await self.__repository.bucket(scope)
        storage = await self._storage(bucket) if bucket is not None else None
        async with self.__repository.request_deletion(
            scope, skill_id, version_ids
        ) as artifacts:
            if not artifacts:
                return []
            if storage is None:
                raise BucketSecretNotFoundError()
            return [
                ArtifactDeleteURL(
                    artifact_id=artifact.id,
                    name=artifact.display_name,
                    url=await storage.get_delete_url(artifact.bucket_location),
                )
                for artifact in artifacts
            ]

    async def deliveries(self, agent_id: UUID) -> list[SetupSkill]:
        storages: dict[UUID, BaseStorageClient | None] = {}

        async def url(delivery: SkillDelivery) -> str | None:
            bucket = delivery.bucket_secret_id
            if bucket is None or delivery.location is None:
                return None
            if bucket not in storages:
                try:
                    storages[bucket] = await self._storage(bucket)
                except BucketSecretNotFoundError:
                    storages[bucket] = None
            storage = storages[bucket]
            if storage is None:
                return None
            return await storage.get_download_url(delivery.location)

        return [
            SetupSkill(
                skill_id=delivery.skill_id,
                name=delivery.name,
                version=delivery.version,
                url=await url(delivery),
                size=delivery.size,
            )
            for delivery in await self.__repository.deliveries(agent_id)
        ]

    async def choose_bucket(
        self, user_id: UUID, organization_id: UUID, bucket_secret_id: UUID
    ) -> None:
        await self._check(organization_id, user_id, Action.UPDATE)
        await self.__repository.choose_bucket(organization_id, bucket_secret_id)

    async def list_skills(self, user_id: UUID, organization_id: UUID) -> list[Skill]:
        await self._check(organization_id, user_id, Action.LIST)
        return await self.__repository.list_skills(organization_id)

    async def get_skill(
        self, user_id: UUID, scope: SkillScope, skill_id: UUID
    ) -> Skill:
        await self._authorize(user_id, scope, Action.READ)
        return await self.__repository.get_skill(scope, skill_id)

    async def create_skill(
        self, user_id: UUID, scope: SkillScope, artifact: ArtifactIn
    ) -> SkillCreated:
        await self._authorize(user_id, scope, Action.CREATE)
        create, author = await self._skill_create(user_id, scope, artifact)
        upload = await self._upload(scope, create)
        skill, version = await self.__repository.create_skill(scope, create, author)
        return SkillCreated(skill=skill, version=version, upload_details=upload)

    async def update_skill(
        self, user_id: UUID, organization_id: UUID, skill_id: UUID, data: SkillUpdateIn
    ) -> Skill:
        await self._check(organization_id, user_id, Action.UPDATE)
        return await self.__repository.update_skill(organization_id, skill_id, data)

    async def delete_urls(
        self,
        user_id: UUID,
        scope: SkillScope,
        skill_id: UUID,
        version_ids: list[UUID] | None = None,
    ) -> list[ArtifactDeleteURL]:
        await self._authorize(user_id, scope, Action.DELETE)
        return await self.file_delete_urls(scope, skill_id, version_ids)

    async def delete_skill(
        self,
        user_id: UUID,
        scope: SkillScope,
        skill_id: UUID,
        deletion: SkillFileDeletion,
        version_ids: list[UUID] | None = None,
    ) -> None:
        await self._authorize(user_id, scope, Action.DELETE)
        await self.__repository.delete_skill(scope, skill_id, deletion, version_ids)

    async def list_versions(
        self, user_id: UUID, scope: SkillScope, skill_id: UUID
    ) -> list[SkillVersion]:
        await self._authorize(user_id, scope, Action.READ)
        return await self.__repository.list_versions(scope, skill_id)

    async def get_version(
        self, user_id: UUID, scope: SkillScope, skill_id: UUID, version_id: UUID
    ) -> SkillVersion:
        await self._authorize(user_id, scope, Action.READ)
        return await self.__repository.get_version(scope, skill_id, version_id)

    async def add_version(
        self, user_id: UUID, scope: SkillScope, skill_id: UUID, artifact: ArtifactIn
    ) -> SkillVersionCreated:
        await self._authorize(user_id, scope, Action.CREATE)
        skill = await self.__repository.get_skill(scope, skill_id)
        create, author = await self._skill_create(user_id, scope, artifact)
        if create.name != skill.name:
            raise ApplicationError(
                f"The artifact is named {create.name}, not {skill.name}", 422
            )
        upload = await self._upload(scope, create)
        version = await self.__repository.add_version(scope, skill_id, create, author)
        return SkillVersionCreated(version=version, upload_details=upload)

    async def update_version(
        self,
        user_id: UUID,
        scope: SkillScope,
        skill_id: UUID,
        version_id: UUID,
        data: SkillVersionUpdateIn,
    ) -> SkillVersion:
        await self._authorize(user_id, scope, Action.UPDATE)
        return await self.__repository.update_version(scope, skill_id, version_id, data)

    async def download_url(
        self, user_id: UUID, scope: SkillScope, skill_id: UUID, version_id: UUID
    ) -> str:
        version = await self.get_version(user_id, scope, skill_id, version_id)
        storage = await self._storage(await self._bucket(scope))
        return await storage.get_download_url(version.artifact.bucket_location)

    async def list_agent_skills(
        self, user_id: UUID, organization_id: UUID, agent_id: UUID
    ) -> list[AgentSkill]:
        await self.__permissions.check_permissions(
            organization_id, user_id, Resource.AGENT, Action.READ
        )
        viewer = await self.__agents.viewer(organization_id, user_id)
        agent = await self.__agents.get_agent(organization_id, agent_id)
        if not viewer.manages(agent):
            raise InsufficientPermissionsError()
        return await self.__repository.list_agent_skills(
            SkillScope(organization_id), agent_id
        )

    async def give(
        self,
        user_id: UUID,
        organization_id: UUID,
        agent_id: UUID,
        data: AgentSkillsGiveIn,
    ) -> list[AgentSkill]:
        await self._check(organization_id, user_id, Action.UPDATE)
        return await self.__repository.give(
            organization_id, agent_id, {item.skill_id: item for item in data.skills}
        )

    async def change(
        self,
        user_id: UUID,
        organization_id: UUID,
        agent_id: UUID,
        skill_id: UUID,
        data: AgentSkillChangeIn,
    ) -> AgentSkill:
        await self._check(organization_id, user_id, Action.UPDATE)
        return await self.__repository.change(
            SkillScope(organization_id), agent_id, skill_id, data
        )

    async def take(
        self, user_id: UUID, organization_id: UUID, agent_id: UUID, skill_id: UUID
    ) -> None:
        await self._check(organization_id, user_id, Action.UPDATE)
        await self.__repository.take(organization_id, agent_id, skill_id)

    async def list_own_skills(
        self, user_id: UUID, organization_id: UUID, agent_id: UUID
    ) -> list[AgentSkill]:
        scope = SkillScope(organization_id, agent_id)
        await self._authorize(user_id, scope, Action.LIST)
        return await self.__repository.list_agent_skills(scope, agent_id)

    async def change_own(
        self,
        user_id: UUID,
        organization_id: UUID,
        agent_id: UUID,
        skill_id: UUID,
        data: AgentSkillChangeIn,
    ) -> AgentSkill:
        scope = SkillScope(organization_id, agent_id)
        await self._authorize(user_id, scope, Action.UPDATE)
        return await self.__repository.change(scope, agent_id, skill_id, data)
