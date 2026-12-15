from collections.abc import Sequence
from uuid import UUID, uuid4

from luml.clients.base_storage_client import BaseStorageClient
from luml.clients.storage_factory import create_storage_client
from luml.handlers.lineage import LineageHandler
from luml.handlers.permissions import PermissionsHandler, orbit_author_name
from luml.infra.agent_work import current_agent_work
from luml.infra.artifact_transfers import ArtifactTransfer
from luml.infra.db import engine
from luml.infra.encryption import decrypt
from luml.infra.exceptions import (
    ArtifactDeployedError,
    ArtifactNotFoundError,
    ArtifactTrackedError,
    ArtifactTypeMismatchError,
    BucketConnectionError,
    BucketSecretNotFoundError,
    CollectionNotFoundError,
    DatabaseConstraintError,
    InsufficientPermissionsError,
    InvalidSortingError,
    InvalidStatusTransitionError,
    NotFoundError,
    OrbitNotFoundError,
    OrganizationLimitReachedError,
)
from luml.repositories.agent_work import AgentWorkRepository
from luml.repositories.artifacts import ArtifactDeletionRecord, ArtifactRepository
from luml.repositories.bucket_secrets import BucketSecretRepository
from luml.repositories.collections import CollectionRepository
from luml.repositories.deployments import DeploymentRepository
from luml.repositories.lineage import LineageRepository
from luml.repositories.orbits import OrbitRepository
from luml.repositories.tracks import TrackEntryRepository, TrackRepository
from luml.repositories.users import UserRepository
from luml.schemas.artifacts import (
    Artifact,
    ArtifactCreate,
    ArtifactCreateIn,
    ArtifactDeleteFailure,
    ArtifactDeleteReason,
    ArtifactDeleteURL,
    ArtifactDetails,
    ArtifactIn,
    ArtifactsDeleteResponse,
    ArtifactsDeleteURLsResponse,
    ArtifactsList,
    ArtifactSortBy,
    ArtifactStatus,
    ArtifactType,
    ArtifactUpdate,
    ArtifactUpdateIn,
    CreateArtifactResponse,
    LumlArtifactManifest,
    SatelliteArtifactResponse,
)
from luml.schemas.bucket_secrets import BucketSecret
from luml.schemas.collections import Collection, is_artifact_type_allowed
from luml.schemas.general import Cursor, PaginationParams, SortOrder
from luml.schemas.orbit import Orbit
from luml.schemas.permissions import Action, Resource
from luml.schemas.skill_artifacts import check_skill_artifact
from luml.utils.pagination import build_scope_id, decode_cursor, encode_cursor


class ArtifactHandler:
    __work = AgentWorkRepository(engine)
    __repository = ArtifactRepository(engine)
    __orbit_repository = OrbitRepository(engine)
    __secret_repository = BucketSecretRepository(engine)
    __collection_repository = CollectionRepository(engine)
    __deployment_repository = DeploymentRepository(engine)
    __lineage_repository = LineageRepository(engine)
    __track_entry_repository = TrackEntryRepository(engine)
    __track_repository = TrackRepository(engine)
    __user_repository = UserRepository(engine)
    __permissions_handler = PermissionsHandler()
    __lineage_handler = LineageHandler()

    __artifact_transitions = {
        ArtifactStatus.PENDING_UPLOAD: {
            ArtifactStatus.UPLOADED,
            ArtifactStatus.UPLOAD_FAILED,
        },
        ArtifactStatus.PENDING_DELETION: {ArtifactStatus.DELETION_FAILED},
    }

    async def _get_secret_or_raise(self, secret_id: UUID) -> BucketSecret:
        secret = await self.__secret_repository.get_bucket_secret(secret_id)
        if not secret:
            raise BucketSecretNotFoundError()
        return secret

    async def _get_storage_client(self, secret_id: UUID) -> BaseStorageClient:
        secret = await self._get_secret_or_raise(secret_id)
        return create_storage_client(secret.type)(secret)  # ty: ignore[invalid-argument-type]

    async def _check_orbit_and_collection_access(
        self, organization_id: UUID, orbit_id: UUID, collection_id: UUID | None
    ) -> tuple[Orbit, Collection]:
        orbit = await self.__orbit_repository.get_orbit_simple(
            orbit_id, organization_id
        )
        if not orbit or orbit.organization_id != organization_id:
            raise OrbitNotFoundError()
        collection = await self.__collection_repository.get_collection(collection_id)
        if not collection or collection.orbit_id != orbit_id:
            raise CollectionNotFoundError()
        return orbit, collection

    async def _check_orbit_and_collections_access(
        self,
        organization_id: UUID,
        orbit_id: UUID,
        collection_ids: list[UUID] | None,
    ) -> Orbit:
        orbit = await self.__orbit_repository.get_orbit_simple(
            orbit_id, organization_id
        )
        if not orbit or orbit.organization_id != organization_id:
            raise OrbitNotFoundError()

        if collection_ids:
            accessible = await self.__collection_repository.get_collections_by_ids(
                collection_ids, orbit_id=orbit_id
            )
            accessible_ids = {c.id for c in accessible}
            missing = [cid for cid in collection_ids if cid not in accessible_ids]
            if missing:
                raise CollectionNotFoundError(
                    "You don't have access to the following collections: "
                    + ", ".join(str(cid) for cid in missing)
                )
        return orbit

    async def _artifact_deletion_checks(
        self,
        user_id: UUID,
        organization_id: UUID,
        orbit_id: UUID,
        collection_id: UUID,
        artifact_id: UUID,
    ) -> ArtifactDetails:
        await self.__permissions_handler.check_permissions(
            organization_id,
            user_id,
            Resource.ARTIFACT,
            Action.DELETE,
            orbit_id,
        )
        await self._check_orbit_and_collection_access(
            organization_id, orbit_id, collection_id
        )

        artifact = await self.__repository.get_artifact_details(artifact_id)

        if not artifact or artifact.collection_id != collection_id:
            raise ArtifactNotFoundError()

        if await self.__track_entry_repository.has_entries_for_artifact(artifact_id):
            raise ArtifactTrackedError()

        return artifact

    async def _check_organization_artifacts_limit(self, organization_id: UUID) -> None:
        organization = await self.__user_repository.get_organization_details(
            organization_id
        )
        if not organization:
            raise NotFoundError("Organization not found")

        if organization.total_artifacts >= organization.artifacts_limit:
            raise OrganizationLimitReachedError(
                "Organization reached maximum number of artifacts"
            )

    async def _is_metric_sort(self, collection_id: UUID, sort_by: str) -> bool:
        if sort_by == "extra_values":
            raise InvalidSortingError(
                "Cannot sort by 'extra_values'. Pass a metric key"
            )

        if sort_by in ArtifactSortBy._value2member_map_:
            return False

        extra_values = await self.__repository.get_collection_artifacts_extra_values(
            collection_id
        )
        if sort_by not in extra_values:
            raise InvalidSortingError(f"Invalid sorting column: {sort_by}")
        return True

    @staticmethod
    def _define_artifact_type(artifact: ArtifactIn) -> ArtifactType:
        structure = artifact.file_index.keys()
        model_structure_files = [
            "dtypes.json",
            "env.json",
            "manifest.json",
            "meta.json",
            "ops.json",
            "variant_config.json",
        ]

        try:
            if isinstance(artifact.manifest, LumlArtifactManifest):
                return ArtifactType(artifact.manifest.type)
        except Exception as e:
            raise ArtifactTypeMismatchError("Unsupported LUML Artifact type.") from e

        if all(file in structure for file in model_structure_files):
            return ArtifactType.MODEL

        raise ArtifactTypeMismatchError("Could not define artifact type.")

    def _validate_upload(
        self, artifact: ArtifactCreateIn, collection: Collection
    ) -> tuple[ArtifactType, bool]:
        artifact_type = self._define_artifact_type(artifact)

        if artifact.type and artifact_type != artifact.type:
            raise ArtifactTypeMismatchError(
                "Artifact's real type does not match the type you specified."
            )

        needs_fallback = not is_artifact_type_allowed(collection.type, artifact_type)
        if needs_fallback and current_agent_work.get() is None:
            raise ArtifactTypeMismatchError()

        if artifact_type == ArtifactType.SKILL:
            check_skill_artifact(artifact.manifest, list(artifact.file_index))

        return artifact_type, needs_fallback

    async def create_artifact(
        self,
        user_id: UUID,
        organization_id: UUID,
        orbit_id: UUID,
        collection_id: UUID,
        artifact: ArtifactCreateIn,
        auth_scopes: Sequence[str],
    ) -> CreateArtifactResponse:
        await self.__permissions_handler.check_permissions(
            organization_id,
            user_id,
            Resource.ARTIFACT,
            Action.CREATE,
            orbit_id,
        )

        orbit, collection = await self._check_orbit_and_collection_access(
            organization_id, orbit_id, collection_id
        )

        artifact_type, needs_fallback = self._validate_upload(artifact, collection)

        await self._check_organization_artifacts_limit(organization_id)

        author = await orbit_author_name(user_id, self.__user_repository)

        lineage_inputs = list(dict.fromkeys(artifact.lineage_inputs or []))
        if lineage_inputs:
            input_artifacts = await self.__repository.get_artifacts_by_ids_in_orbit(
                orbit_id, lineage_inputs
            )
            if {input_artifact.id for input_artifact in input_artifacts} != set(
                lineage_inputs
            ):
                raise ArtifactNotFoundError()

        if needs_fallback:
            collection = await self.__collection_repository.other_types_collection(
                orbit_id, collection_id
            )
            collection_id = collection.id

        unique_id = uuid4().hex
        object_name = f"{unique_id}-{artifact.file_name}"
        bucket_location = f"orbit-{orbit_id}/collection-{collection_id}/{object_name}"

        storage_service = await self._get_storage_client(orbit.bucket_secret_id)
        upload_data = await storage_service.create_upload(
            bucket_location, artifact.size
        )

        created_artifact = await self.__repository.create_artifact(
            ArtifactCreate(
                collection_id=collection_id,
                file_name=artifact.file_name,
                name=artifact.name or artifact.file_name,
                description=artifact.description,
                extra_values=artifact.extra_values,
                manifest=artifact.manifest,
                file_hash=artifact.file_hash,
                file_index=artifact.file_index,
                bucket_location=bucket_location,
                size=artifact.size,
                unique_identifier=unique_id,
                tags=artifact.tags,
                status=ArtifactStatus.PENDING_UPLOAD,
                created_by_user=author,
                type=artifact_type,
            )
        )

        if lineage_inputs:
            try:
                await self.__lineage_handler.link_inputs(
                    user_id,
                    organization_id,
                    orbit_id,
                    created_artifact.id,
                    lineage_inputs,
                    auth_scopes,
                    check_access=False,
                )
            except Exception:
                await self.__repository.delete_artifact(created_artifact.id)
                raise

        if work := current_agent_work.get():
            created_artifact.collection_name = collection.name
            if upload_data.url is not None:
                method = "POST" if upload_data.multipart else "PUT"
                url = ArtifactTransfer.issue(work, created_artifact.id, method)
                upload_data = upload_data.model_copy(update={"url": url})
        return CreateArtifactResponse(
            artifact=created_artifact, upload_details=upload_data
        )

    async def update_artifact(
        self,
        user_id: UUID,
        organization_id: UUID,
        orbit_id: UUID,
        collection_id: UUID,
        artifact_id: UUID,
        artifact: ArtifactUpdateIn,
    ) -> Artifact:
        await self.__permissions_handler.check_permissions(
            organization_id,
            user_id,
            Resource.ARTIFACT,
            Action.UPDATE,
            orbit_id,
        )
        _, collection = await self._check_orbit_and_collection_access(
            organization_id, orbit_id, collection_id
        )

        artifact_obj = await self.__repository.get_artifact(artifact_id)

        if not artifact_obj or artifact_obj.collection_id != collection_id:
            raise ArtifactNotFoundError()

        if artifact.status and artifact.status not in self.__artifact_transitions.get(
            artifact_obj.status, set()
        ):
            raise InvalidStatusTransitionError(
                f"Invalid status transition from "
                f"{artifact_obj.status} to {artifact.status}"
            )

        update_data = artifact.model_dump(exclude_unset=True)
        update_data["id"] = artifact_id
        updated = await self.__repository.update_artifact(
            artifact_id,
            collection_id,
            ArtifactUpdate(**update_data),
        )

        if not updated:
            raise ArtifactNotFoundError()

        if current_agent_work.get() is not None:
            updated.collection_name = collection.name
        return updated

    async def request_download_url(
        self,
        user_id: UUID,
        organization_id: UUID,
        orbit_id: UUID,
        collection_id: UUID,
        artifact_id: UUID,
    ) -> str:
        await self.__permissions_handler.check_permissions(
            organization_id,
            user_id,
            Resource.ARTIFACT,
            Action.READ,
            orbit_id,
        )

        orbit, collection = await self._check_orbit_and_collection_access(
            organization_id, orbit_id, collection_id
        )
        artifact = await self.__repository.get_artifact(artifact_id)
        if not artifact or artifact.collection_id != collection_id:
            raise ArtifactNotFoundError()

        return await self._download_url(orbit, artifact)

    async def _download_url(self, orbit: Orbit, artifact: Artifact) -> str:
        if work := current_agent_work.get():
            return ArtifactTransfer.issue(work, artifact.id, "GET")
        storage = await self._get_storage_client(orbit.bucket_secret_id)
        return await storage.get_download_url(artifact.bucket_location)

    async def resolve_transfer(self, transfer: ArtifactTransfer) -> str:
        access = await self.__work.access(
            transfer.work_id, transfer.agent_id, transfer.orbit_id
        )
        reading = transfer.method == "GET"
        if not access.permits(
            Resource.ARTIFACT, Action.READ if reading else Action.CREATE
        ):
            raise InsufficientPermissionsError()
        if (
            transfer.upstream is not None
            and not self.__permissions_handler.has_organization_permission(
                access.responsible_org_role, Resource.BUCKET_SECRET, Action.READ
            )
        ):
            raise InsufficientPermissionsError()
        artifact = await self.__repository.get_artifact(transfer.artifact_id)
        if artifact is None:
            raise ArtifactNotFoundError()
        orbit, _ = await self._check_orbit_and_collection_access(
            access.organization_id, transfer.orbit_id, artifact.collection_id
        )
        if not reading and artifact.status != ArtifactStatus.PENDING_UPLOAD:
            raise InvalidStatusTransitionError("Artifact is no longer pending upload")
        if transfer.upstream is not None:
            return decrypt(transfer.upstream)
        storage = await self._get_storage_client(orbit.bucket_secret_id)
        if reading:
            return await storage.get_download_url(artifact.bucket_location)
        details = await storage.create_upload(artifact.bucket_location, artifact.size)
        if details.url is None:
            raise InvalidStatusTransitionError("No upload URL for this artifact")
        return details.url

    async def request_delete_url(
        self,
        user_id: UUID,
        organization_id: UUID,
        orbit_id: UUID,
        collection_id: UUID,
        artifact_id: UUID,
    ) -> str:
        await self.__permissions_handler.check_permissions(
            organization_id,
            user_id,
            Resource.ARTIFACT,
            Action.DELETE,
            orbit_id,
        )
        await self._check_orbit_and_collection_access(
            organization_id, orbit_id, collection_id
        )
        artifact = await self.__repository.get_artifact(artifact_id)
        if not artifact or artifact.collection_id != collection_id:
            raise ArtifactNotFoundError()

        orbit = await self.__orbit_repository.get_orbit_simple(
            orbit_id, organization_id
        )
        if not orbit:
            raise OrbitNotFoundError()

        storage_service = await self._get_storage_client(orbit.bucket_secret_id)
        url = await storage_service.get_delete_url(artifact.bucket_location)

        if await self.__repository.request_deletion(artifact_id, collection_id) is None:
            raise ArtifactNotFoundError()
        return url

    @staticmethod
    def _deletion_failure(
        artifact_id: UUID,
        reason: ArtifactDeleteReason,
        record: ArtifactDeletionRecord | None = None,
    ) -> ArtifactDeleteFailure:
        deployments = (
            record.deployments
            if record and reason == ArtifactDeleteReason.DEPLOYMENTS
            else []
        )
        tracks = (
            record.tracks if record and reason == ArtifactDeleteReason.TRACKS else []
        )

        return ArtifactDeleteFailure(
            artifact_id=artifact_id,
            name=record.artifact.display_name if record else None,
            reason=reason,
            deployments=deployments,
            tracks=tracks,
        )

    @classmethod
    def _classify_deletion_record(
        cls,
        record: ArtifactDeletionRecord,
        *,
        require_pending_deletion: bool,
    ) -> ArtifactDeleteFailure | None:
        if record.deployments:
            return cls._deletion_failure(
                record.artifact.id,
                ArtifactDeleteReason.DEPLOYMENTS,
                record,
            )
        if record.tracks:
            return cls._deletion_failure(
                record.artifact.id,
                ArtifactDeleteReason.TRACKS,
                record,
            )
        if (
            require_pending_deletion
            and record.artifact.status != ArtifactStatus.PENDING_DELETION
        ):
            return cls._deletion_failure(
                record.artifact.id,
                ArtifactDeleteReason.NOT_PENDING_DELETION,
                record,
            )
        return None

    async def request_delete_urls(
        self,
        user_id: UUID,
        organization_id: UUID,
        orbit_id: UUID,
        collection_id: UUID,
        artifact_ids: list[UUID],
    ) -> ArtifactsDeleteURLsResponse:
        await self.__permissions_handler.check_permissions(
            organization_id,
            user_id,
            Resource.ARTIFACT,
            Action.DELETE,
            orbit_id,
        )
        orbit, _ = await self._check_orbit_and_collection_access(
            organization_id, orbit_id, collection_id
        )
        storage_service = await self._get_storage_client(orbit.bucket_secret_id)

        requested_ids = list(dict.fromkeys(artifact_ids))
        records = await self.__repository.request_batch_deletion(
            collection_id, requested_ids
        )
        records_by_id = {record.artifact.id: record for record in records}
        urls: list[ArtifactDeleteURL] = []
        failed: list[ArtifactDeleteFailure] = []
        signing_failures: list[UUID] = []

        for artifact_id in requested_ids:
            record = records_by_id.get(artifact_id)
            if record is None:
                failed.append(
                    self._deletion_failure(artifact_id, ArtifactDeleteReason.NOT_FOUND)
                )
                continue

            blocker = self._classify_deletion_record(
                record, require_pending_deletion=False
            )
            if blocker:
                failed.append(blocker)
                continue

            try:
                url = await storage_service.get_delete_url(
                    record.artifact.bucket_location
                )
            except BucketConnectionError:
                signing_failures.append(artifact_id)
                failed.append(
                    self._deletion_failure(
                        artifact_id,
                        ArtifactDeleteReason.STORAGE_ERROR,
                        record,
                    )
                )
                continue

            urls.append(
                ArtifactDeleteURL(
                    artifact_id=artifact_id,
                    name=record.artifact.display_name,
                    url=url,
                )
            )

        if signing_failures:
            await self.__repository.mark_deletion_failed(
                collection_id, signing_failures
            )
        return ArtifactsDeleteURLsResponse(urls=urls, failed=failed)

    async def request_satellite_download_url(
        self,
        orbit_id: UUID,
        artifact_id: UUID,
    ) -> str:
        artifact = await self.__repository.get_artifact(artifact_id)
        if not artifact:
            raise ArtifactNotFoundError()

        collection = await self.__collection_repository.get_collection(
            artifact.collection_id
        )
        if not collection or collection.orbit_id != orbit_id:
            raise ArtifactNotFoundError()

        orbit = await self.__orbit_repository.get_orbit_by_id(orbit_id)
        if not orbit:
            raise OrbitNotFoundError()

        return await self._download_url(orbit, artifact)

    async def confirm_deletion(
        self,
        user_id: UUID,
        organization_id: UUID,
        orbit_id: UUID,
        collection_id: UUID,
        artifact_id: UUID,
    ) -> None:
        artifact = await self._artifact_deletion_checks(
            user_id, organization_id, orbit_id, collection_id, artifact_id
        )

        if artifact.status != ArtifactStatus.PENDING_DELETION:
            raise InvalidStatusTransitionError(
                f"Unable to confirm deletion with status '{artifact.status}'"
            )
        if artifact.deployments:
            raise ArtifactDeployedError()
        await self._delete_artifact(orbit_id, artifact_id)

    async def _delete_artifact(
        self, orbit_id: UUID, artifact_id: UUID, *, undeploy: bool = False
    ) -> None:
        async with self.__lineage_repository.transaction() as session:
            await self.__lineage_repository.lock_orbit(orbit_id, session)
            if undeploy:
                await self.__deployment_repository.undeploy_artifact_deployments(
                    artifact_id, session
                )
            await self.__lineage_repository.refresh_node_copy(artifact_id, session)
            await self.__repository.delete_artifact(artifact_id, session)
            await self.__lineage_repository.delete_unreachable_deleted_nodes(
                orbit_id, session
            )

    async def confirm_deletions(
        self,
        user_id: UUID,
        organization_id: UUID,
        orbit_id: UUID,
        collection_id: UUID,
        artifact_ids: list[UUID],
        *,
        force: bool = False,
    ) -> ArtifactsDeleteResponse:
        await self.__permissions_handler.check_permissions(
            organization_id,
            user_id,
            Resource.ARTIFACT,
            Action.DELETE,
            orbit_id,
        )
        await self._check_orbit_and_collection_access(
            organization_id, orbit_id, collection_id
        )

        requested_ids = list(dict.fromkeys(artifact_ids))
        records = await self.__repository.get_batch_deletion_records(
            collection_id, requested_ids
        )
        records_by_id = {record.artifact.id: record for record in records}
        deleted: list[UUID] = []
        failed: list[ArtifactDeleteFailure] = []

        for artifact_id in requested_ids:
            record = records_by_id.get(artifact_id)
            if record is None:
                failed.append(
                    self._deletion_failure(artifact_id, ArtifactDeleteReason.NOT_FOUND)
                )
                continue

            blocker = self._classify_deletion_record(
                record, require_pending_deletion=not force
            )
            if blocker:
                failed.append(blocker)
                continue

            try:
                was_deleted = await self.__repository.delete_artifact_record(
                    artifact_id, collection_id
                )
            except DatabaseConstraintError:
                refreshed = await self.__repository.get_batch_deletion_records(
                    collection_id, [artifact_id]
                )
                refreshed_record = refreshed[0] if refreshed else None
                if refreshed_record is None:
                    failed.append(
                        self._deletion_failure(
                            artifact_id, ArtifactDeleteReason.NOT_FOUND
                        )
                    )
                    continue

                race_blocker = self._classify_deletion_record(
                    refreshed_record, require_pending_deletion=False
                )
                if race_blocker is None:
                    raise
                failed.append(race_blocker)
                continue

            if was_deleted:
                deleted.append(artifact_id)
            else:
                failed.append(
                    self._deletion_failure(artifact_id, ArtifactDeleteReason.NOT_FOUND)
                )

        return ArtifactsDeleteResponse(deleted=deleted, failed=failed)

    async def force_delete_artifact(
        self,
        user_id: UUID,
        organization_id: UUID,
        orbit_id: UUID,
        collection_id: UUID,
        artifact_id: UUID,
    ) -> None:
        await self._artifact_deletion_checks(
            user_id, organization_id, orbit_id, collection_id, artifact_id
        )

        await self._delete_artifact(orbit_id, artifact_id, undeploy=True)

    @staticmethod
    def _validate_cursor(
        cursor: Cursor | None, sort_by: str, order: SortOrder, scope_id: UUID
    ) -> Cursor | None:
        if cursor and (
            cursor.sort_by == sort_by
            and cursor.order == order.value
            and cursor.scope_id == scope_id
        ):
            return cursor
        return None

    async def get_collection_artifacts(
        self,
        user_id: UUID,
        organization_id: UUID,
        orbit_id: UUID,
        collection_ids: list[UUID] | None = None,
        artifact_types: list[ArtifactType] | None = None,
        cursor_str: str | None = None,
        limit: int = 100,
        sort_by: str = "created_at",
        order: SortOrder = SortOrder.DESC,
        search: str | None = None,
        excluded_tracks: list[UUID] | None = None,
    ) -> ArtifactsList:
        await self.__permissions_handler.check_permissions(
            organization_id,
            user_id,
            Resource.ARTIFACT,
            Action.LIST,
            orbit_id,
        )
        await self._check_orbit_and_collections_access(
            organization_id, orbit_id, collection_ids
        )

        scope_id = build_scope_id(
            orbit_id=orbit_id,
            collection_ids=collection_ids,
            artifact_types=artifact_types,
            search=search,
            excluded_tracks=excluded_tracks,
        )

        cursor = decode_cursor(cursor_str)
        use_cursor = self._validate_cursor(cursor, sort_by, order, scope_id)

        pagination = PaginationParams(
            cursor=use_cursor,
            sort_by=sort_by,
            order=order,
            limit=limit,
            scope_id=scope_id,
        )

        items, cursor = await self.__repository.get_collection_artifacts(
            orbit_id=orbit_id,
            pagination=pagination,
            collection_ids=collection_ids,
            artifact_types=artifact_types,
            search=search,
            excluded_tracks=excluded_tracks,
        )

        return ArtifactsList(items=items[:limit], cursor=encode_cursor(cursor))

    async def get_artifact(
        self,
        user_id: UUID,
        organization_id: UUID,
        orbit_id: UUID,
        collection_id: UUID,
        artifact_id: UUID,
    ) -> ArtifactDetails:
        await self.__permissions_handler.check_permissions(
            organization_id,
            user_id,
            Resource.ARTIFACT,
            Action.READ,
            orbit_id,
        )
        await self._check_orbit_and_collection_access(
            organization_id, orbit_id, collection_id
        )
        artifact = await self.__repository.get_artifact_details(artifact_id)

        if not artifact or artifact.collection_id != collection_id:
            raise NotFoundError("Artifact not found")

        artifact.tracks = await self.__track_repository.get_tracks_for_artifact(
            artifact_id
        )
        return artifact

    async def get_satellite_artifact(
        self,
        orbit_id: UUID,
        artifact_id: UUID,
    ) -> SatelliteArtifactResponse:
        artifact = await self.__repository.get_artifact(artifact_id)

        if not artifact:
            raise ArtifactNotFoundError()

        collection = await self.__collection_repository.get_collection(
            artifact.collection_id
        )
        if not collection or collection.orbit_id != orbit_id:
            raise ArtifactNotFoundError()

        orbit = await self.__orbit_repository.get_orbit_by_id(orbit_id)
        if not orbit:
            raise OrbitNotFoundError()

        url = await self._download_url(orbit, artifact)
        return SatelliteArtifactResponse(artifact=artifact, url=url)
