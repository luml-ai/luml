from datetime import timedelta
from uuid import UUID

from minio import Minio
from minio.commonconfig import CopySource
from minio.datatypes import Part
from minio.helpers import DictType

from luml.clients.base_storage_client import BaseStorageClient, StorageRange
from luml.infra.exceptions import BucketConnectionError
from luml.schemas.bucket_secrets import (
    BucketType,
    S3BucketSecret,
    S3BucketSecretCreateIn,
)
from luml.schemas.storage import (
    MultipartUploadInfo,
    S3MultiPartUploadDetails,
    S3UploadDetails,
)


class S3Client(BaseStorageClient):
    def __init__(self, secret: S3BucketSecret | S3BucketSecretCreateIn) -> None:
        self._bucket_id: UUID | None = getattr(secret, "id", None)
        self._bucket_name = secret.bucket_name
        self._client = self._create_client(secret)

    @staticmethod
    def _create_client(secret: S3BucketSecret | S3BucketSecretCreateIn) -> Minio:  # ty: ignore[incompatible-method-override]
        return Minio(
            secret.endpoint,
            access_key=secret.access_key,
            secret_key=secret.secret_key,
            session_token=secret.session_token,
            secure=secret.secure if secret.secure is not None else True,
            region=secret.region,
            cert_check=secret.cert_check if secret.cert_check is not None else True,
        )

    async def get_initiate_multipart_url(self, object_name: str) -> str:
        try:
            return self._client.get_presigned_url(
                "POST",
                bucket_name=self._bucket_name,
                object_name=object_name,
                expires=timedelta(hours=self._url_expire),
                extra_query_params={"uploads": ""},
            )
        except Exception as error:
            raise BucketConnectionError(
                f"Failed to generate initiate URL: {error}"
            ) from error

    def _initiate_multipart_upload(
        self, object_name: str, file_size: int
    ) -> MultipartUploadInfo:
        try:
            parts_count, part_size = self._calculate_multipart_params(file_size)

            upload_id = self._client._create_multipart_upload(
                bucket_name=self._bucket_name,
                object_name=object_name,
                headers={"Transfer-Encoding": "chunked"},
            )

            return MultipartUploadInfo(
                upload_id=upload_id, parts_count=parts_count, part_size=part_size
            )

        except Exception as error:
            raise BucketConnectionError(
                f"Failed to initiate multipart upload: {error}"
            ) from error

    async def _get_multipart_upload_urls(
        self, object_name: str, upload_id: str, parts_count: int
    ) -> list[str]:
        try:
            urls = []
            for part_number in range(1, parts_count + 1):
                url = self._client.get_presigned_url(
                    "PUT",
                    bucket_name=self._bucket_name,
                    object_name=object_name,
                    expires=timedelta(hours=self._url_expire),
                    extra_query_params={
                        "partNumber": str(part_number),
                        "uploadId": upload_id,
                    },
                )
                urls.append(url)
            return urls
        except Exception as error:
            raise BucketConnectionError(f"Failed to generate URL: {error}") from error

    def copy_object(self, source: str, destination: str) -> None:
        self._client.copy_object(
            self._bucket_name, destination, CopySource(self._bucket_name, source)
        )

    def compose_checkpoint(self, sources: list[StorageRange], destination: str) -> None:
        bucket = self._bucket_name
        upload_id = self._client._create_multipart_upload(bucket, destination, {})
        parts = []
        try:
            for number, (key, offset, length) in enumerate(sources, start=1):
                headers: DictType = {**CopySource(bucket, key).gen_copy_headers()}
                headers["x-amz-copy-source-range"] = (
                    f"bytes={offset}-{offset + length - 1}"
                )
                etag, _ = self._client._upload_part_copy(
                    bucket, destination, upload_id, number, headers
                )
                parts.append(Part(number, etag))
            self._client._complete_multipart_upload(
                bucket, destination, upload_id, parts
            )
        except Exception:
            self._client._abort_multipart_upload(bucket, destination, upload_id)
            raise

    def delete_object(self, object_name: str) -> None:
        self._client.remove_object(self._bucket_name, object_name)

    async def get_upload_url(
        self, object_name: str, expires: timedelta | None = None
    ) -> str:
        try:
            return self._client.presigned_put_object(
                bucket_name=self._bucket_name,
                object_name=object_name,
                expires=self._lifetime(expires),
            )
        except Exception as error:
            raise BucketConnectionError(
                f"Failed to generate upload URL: {error}"
            ) from error

    async def get_complete_url(self, object_name: str, upload_id: str) -> str:
        try:
            return self._client.get_presigned_url(
                "POST",
                self._bucket_name,
                object_name,
                expires=timedelta(hours=self._url_expire),
                extra_query_params={"uploadId": upload_id},
            )
        except Exception as error:
            raise BucketConnectionError(
                f"Failed to generate complete URL: {error}"
            ) from error

    async def get_download_url(self, object_name: str) -> str:
        try:
            return self._client.presigned_get_object(
                bucket_name=self._bucket_name,
                object_name=object_name,
                expires=timedelta(hours=self._url_expire),
            )
        except Exception as error:
            raise BucketConnectionError(
                f"Failed to generate download URL: {error}"
            ) from error

    async def get_delete_url(self, object_name: str) -> str:
        try:
            return self._client.get_presigned_url(
                "DELETE",
                bucket_name=self._bucket_name,
                object_name=object_name,
                expires=timedelta(hours=self._url_expire),
            )
        except Exception as error:
            raise BucketConnectionError(
                f"Failed to generate delete URL: {error}"
            ) from error

    async def create_multipart_upload(
        self, bucket_location: str, size: int, upload_id: str | None = None
    ) -> S3MultiPartUploadDetails:
        self.validate_size(size)

        if upload_id is None:
            raise ValueError("upload_id is required for S3 multipart uploads")

        parts_count, part_size = self._calculate_multipart_params(size)

        urls = await self._get_multipart_upload_urls(
            bucket_location, upload_id, parts_count
        )
        return S3MultiPartUploadDetails(
            upload_id=upload_id,
            parts=self._parts_upload_details(urls, size, part_size),
            complete_url=await self.get_complete_url(bucket_location, upload_id),
        )

    async def create_upload(self, bucket_location: str, size: int) -> S3UploadDetails:
        if self._bucket_id is None:
            raise ValueError("Bucket secret ID is required for creating upload URLs")

        self.validate_size(size)

        if self._should_use_multipart(size):
            return S3UploadDetails(
                type=BucketType.S3,
                url=await self.get_initiate_multipart_url(bucket_location),
                multipart=True,
                bucket_location=bucket_location,
                bucket_secret_id=self._bucket_id,
            )
        return S3UploadDetails(
            type=BucketType.S3,
            url=await self.get_upload_url(bucket_location),
            bucket_location=bucket_location,
            bucket_secret_id=self._bucket_id,
        )
