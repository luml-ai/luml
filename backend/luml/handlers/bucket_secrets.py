from uuid import UUID

from pydantic import ValidationError

from luml.clients.base_storage_client import BaseStorageClient
from luml.clients.storage_factory import create_storage_client
from luml.handlers.permissions import PermissionsHandler
from luml.infra.db import engine
from luml.infra.exceptions import (
    ApplicationError,
    BucketSecretInUseError,
    DatabaseConstraintError,
    InsufficientPermissionsError,
    NotFoundError,
)
from luml.repositories.agent_work import AgentWorkRepository
from luml.repositories.artifacts import ArtifactRepository
from luml.repositories.bucket_secrets import BucketSecretRepository
from luml.schemas.bucket_secrets import (
    AzureBucketSecretCreate,
    AzureBucketSecretCreateIn,
    BucketSecret,
    BucketSecretCreateIn,
    BucketSecretOut,
    BucketSecretUpdate,
    BucketSecretUpdateIn,
    BucketSecretUrls,
    BucketType,
    S3BucketSecretCreate,
    S3BucketSecretCreateIn,
    azure_public_endpoint,
    validate_bucket_secret_out,
)
from luml.schemas.permissions import Action, Resource
from luml.schemas.storage import (
    AzureMultiPartUploadDetails,
    BucketMultipartUpload,
    S3MultiPartUploadDetails,
)


class BucketSecretHandler:
    __secret_repository = BucketSecretRepository(engine)
    __artifact_repository = ArtifactRepository(engine)
    __permissions_handler = PermissionsHandler()

    _AZURE_FORBIDDEN_FIELDS = {
        "access_key",
        "secret_key",
        "session_token",
        "secure",
        "region",
        "cert_check",
    }

    async def create_bucket_secret(
        self,
        user_id: UUID,
        organization_id: UUID,
        secret: BucketSecretCreateIn,
    ) -> BucketSecretOut:
        await self.__permissions_handler.check_permissions(
            organization_id, user_id, Resource.BUCKET_SECRET, Action.CREATE
        )
        if isinstance(secret, S3BucketSecretCreateIn):
            secret_create: S3BucketSecretCreate | AzureBucketSecretCreate = (
                S3BucketSecretCreate(
                    **secret.model_dump(), organization_id=organization_id
                )
            )
        else:
            secret_create = AzureBucketSecretCreate(
                **secret.model_dump(), organization_id=organization_id
            )
        try:
            created = await self.__secret_repository.create_bucket_secret(secret_create)
            return validate_bucket_secret_out(created)
        except DatabaseConstraintError as error:
            raise ApplicationError(
                "Bucket secret with the given bucket name and endpoint already exists.",
                409,
            ) from error

    async def get_organization_bucket_secrets(
        self, user_id: UUID, organization_id: UUID
    ) -> list[BucketSecretOut]:
        await self.__permissions_handler.check_permissions(
            organization_id, user_id, Resource.BUCKET_SECRET, Action.LIST
        )
        return await self.__secret_repository.get_organization_bucket_secrets(
            organization_id
        )

    async def get_bucket_secret(
        self, user_id: UUID, organization_id: UUID, secret_id: UUID
    ) -> BucketSecretOut:
        await self.__permissions_handler.check_permissions(
            organization_id, user_id, Resource.BUCKET_SECRET, Action.READ
        )
        secret = await self.__secret_repository.get_bucket_secret_details(
            secret_id, organization_id
        )

        if not secret:
            raise NotFoundError("Secret not found")

        return validate_bucket_secret_out(secret)

    async def update_bucket_secret(
        self,
        user_id: UUID,
        organization_id: UUID,
        secret_id: UUID,
        secret: BucketSecretUpdateIn,
    ) -> BucketSecretOut:
        await self.__permissions_handler.check_permissions(
            organization_id, user_id, Resource.BUCKET_SECRET, Action.UPDATE
        )

        existing = await self.__secret_repository.get_bucket_secret(
            secret_id, organization_id
        )
        if not existing:
            raise NotFoundError("Secret not found")

        update_data = secret.model_dump(exclude_unset=True, exclude={"id", "type"})
        if existing.type == BucketType.AZURE:
            set_fields = secret.model_fields_set & self._AZURE_FORBIDDEN_FIELDS
            if set_fields:
                raise ApplicationError(
                    f"Fields {sorted(set_fields)} cannot be set "
                    f"for Azure bucket secrets",
                    400,
                )
            if secret.endpoint == azure_public_endpoint(existing.endpoint):
                update_data.pop("endpoint", None)
            elif secret.endpoint is not None:
                try:
                    AzureBucketSecretCreateIn(
                        endpoint=secret.endpoint, bucket_name=existing.bucket_name
                    )
                except ValidationError as error:
                    raise ApplicationError(
                        "Invalid Azure connection string", 400
                    ) from error

        secret_update = BucketSecretUpdate(
            id=secret_id,
            type=existing.type,
            **update_data,
        )
        try:
            db_secret = await self.__secret_repository.update_bucket_secret(
                secret_update, organization_id
            )
        except DatabaseConstraintError as error:
            raise ApplicationError(
                "Bucket secret with the given bucket name and endpoint already exists.",
                409,
            ) from error

        if not db_secret:
            raise NotFoundError("Secret not found")

        return validate_bucket_secret_out(db_secret)

    async def delete_bucket_secret(
        self, user_id: UUID, organization_id: UUID, secret_id: UUID
    ) -> None:
        await self.__permissions_handler.check_permissions(
            organization_id, user_id, Resource.BUCKET_SECRET, Action.DELETE
        )
        try:
            deleted = await self.__secret_repository.delete_bucket_secret(
                secret_id, organization_id
            )
        except DatabaseConstraintError as e:
            raise BucketSecretInUseError() from e

        if not deleted:
            raise NotFoundError("Secret not found")

    async def get_bucket_urls(self, secret: BucketSecretCreateIn) -> BucketSecretUrls:
        return await self.generate_bucket_urls(secret)

    @staticmethod
    async def generate_bucket_urls(
        secret_data: BucketSecretCreateIn | BucketSecret,
    ) -> BucketSecretUrls:
        object_name = "test_file"
        storage_service = create_storage_client(secret_data.type)(secret_data)  # ty: ignore[invalid-argument-type]

        return BucketSecretUrls(
            presigned_url=await storage_service.get_upload_url(object_name),
            download_url=await storage_service.get_download_url(object_name),
            delete_url=await storage_service.get_delete_url(object_name),
        )

    async def get_existing_bucket_urls(
        self,
        user_id: UUID,
        organization_id: UUID,
        secret_id: UUID,
        secret: BucketSecretUpdate,
    ) -> BucketSecretUrls:
        await self.__permissions_handler.check_permissions(
            organization_id, user_id, Resource.BUCKET_SECRET, Action.READ
        )

        if secret.id != secret_id:
            raise ApplicationError("Secret id does not match the path", 400)

        original_secret = await self.__secret_repository.get_bucket_secret(
            secret_id, organization_id
        )

        if not original_secret:
            raise NotFoundError("Secret not found")

        if secret.type is not None and original_secret.type != secret.type:
            raise ApplicationError("Bucket type cannot be changed", 400)

        update_data = secret.model_dump(exclude_unset=True, exclude={"id"})
        if (
            original_secret.type == BucketType.AZURE
            and secret.endpoint == azure_public_endpoint(original_secret.endpoint)
        ):
            update_data.pop("endpoint", None)
        updated_secret = original_secret.model_copy(update=update_data)

        return await self.generate_bucket_urls(updated_secret)

    async def get_bucket_multipart_urls(
        self,
        user_id: UUID,
        data: BucketMultipartUpload,
        *,
        agent_work: tuple[UUID, str] | None = None,
    ) -> S3MultiPartUploadDetails | AzureMultiPartUploadDetails:
        secret = await self.__secret_repository.get_bucket_secret(data.bucket_id)

        if not secret:
            raise NotFoundError("Secret not found")

        if agent_work is None:
            await self.__permissions_handler.check_permissions(
                secret.organization_id, user_id, Resource.BUCKET_SECRET, Action.READ
            )
        pending = await self.__artifact_repository.get_pending_upload(
            data.bucket_id, secret.organization_id, data.bucket_location
        )
        if pending is None:
            raise NotFoundError("Pending upload artifact not found")
        owner_id = agent_work[0] if agent_work is not None else user_id
        if (
            pending.owner_id != owner_id
            or pending.size != data.size
            or not BaseStorageClient.should_use_multipart(pending.size)
        ):
            raise InsufficientPermissionsError()
        if agent_work is not None:
            work_id, key_hash = agent_work
            work = await AgentWorkRepository(engine).access(
                work_id, user_id, pending.orbit_id, key_hash=key_hash
            )
            if not self.__permissions_handler.has_organization_permission(
                work.responsible_org_role, Resource.BUCKET_SECRET, Action.READ
            ) or not work.permits(Resource.ARTIFACT, Action.CREATE):
                raise InsufficientPermissionsError()
        else:
            await self.__permissions_handler.check_permissions(
                secret.organization_id,
                user_id,
                Resource.ARTIFACT,
                Action.CREATE,
                pending.orbit_id,
            )

        await self._bind_upload_id(secret.type, pending.artifact_id, data.upload_id)
        storage = create_storage_client(secret.type)(secret)  # ty: ignore[invalid-argument-type]
        if agent_work is not None:
            storage.use_agent_artifact_access()
        return await storage.create_multipart_upload(
            data.bucket_location, data.size, data.upload_id
        )

    async def _bind_upload_id(
        self, provider: BucketType, artifact_id: UUID, upload_id: str | None
    ) -> None:
        if provider == BucketType.AZURE:
            if upload_id is not None:
                raise ApplicationError("Unexpected multipart upload ID", 422)
            return
        if not upload_id:
            raise ApplicationError("S3 multipart upload ID is required", 422)
        if not await self.__artifact_repository.bind_multipart_upload(
            artifact_id, upload_id
        ):
            raise InsufficientPermissionsError()
