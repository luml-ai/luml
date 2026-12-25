from datetime import timedelta
from uuid import UUID

from botocore.auth import S3SigV4QueryAuth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials
from minio import Minio
from minio.helpers import BaseURL, check_bucket_name, check_object_name

from luml.clients.base_storage_client import BaseStorageClient
from luml.infra.exceptions import BucketConnectionError
from luml.schemas.bucket_secrets import (
    BucketType,
    S3BucketSecret,
    S3BucketSecretCreateIn,
)
from luml.schemas.storage import (
    S3MultiPartUploadDetails,
    S3UploadDetails,
)


class S3Client(BaseStorageClient):
    def __init__(self, secret: S3BucketSecret | S3BucketSecretCreateIn) -> None:
        self._secret: S3BucketSecret | S3BucketSecretCreateIn = secret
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
            # A missing region makes MinIO query the bucket before signing.
            region=secret.region or "us-east-1",
            cert_check=secret.cert_check if secret.cert_check is not None else True,
        )

    async def get_initiate_multipart_url(self, object_name: str) -> str:
        try:
            return self._client.get_presigned_url(
                "POST",
                bucket_name=self._bucket_name,
                object_name=object_name,
                expires=self._url_expire,
                extra_query_params={"uploads": ""},
            )
        except Exception as error:
            raise BucketConnectionError(
                f"Failed to generate initiate URL: {error}"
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
                    expires=self._url_expire,
                    extra_query_params={
                        "partNumber": str(part_number),
                        "uploadId": upload_id,
                    },
                )
                urls.append(url)
            return urls
        except Exception as error:
            raise BucketConnectionError(f"Failed to generate URL: {error}") from error

    @property
    def _write_headers(self) -> dict[str, str]:
        return {"If-None-Match": "*"} if self._create_only else {}

    def _presign_create(
        self,
        object_name: str,
        upload_id: str | None = None,
        expires: timedelta | None = None,
    ) -> str:
        # MinIO's presigner signs only Host. The bucket must also require If-None-Match.
        secret = self._secret
        if not secret.access_key or not secret.secret_key:
            raise ValueError("Create-only uploads require signing credentials")
        scheme = "http" if secret.secure is False else "https"
        region = secret.region or "us-east-1"
        endpoint = BaseURL(f"{scheme}://{secret.endpoint}", region)
        check_bucket_name(self._bucket_name, s3_check=endpoint.is_aws_host)
        check_object_name(object_name)
        method = "POST" if upload_id is not None else "PUT"
        url = endpoint.build(
            method=method,
            region=region,
            bucket_name=self._bucket_name,
            object_name=object_name,
            query_params={"uploadId": upload_id} if upload_id is not None else None,
        )
        request = AWSRequest(
            method=method, url=url.geturl(), headers=self._write_headers
        )
        signer = S3SigV4QueryAuth(
            Credentials(secret.access_key, secret.secret_key, secret.session_token),
            "s3",
            region,
            expires=int(self._lifetime(expires).total_seconds()),
        )
        signer.add_auth(request)
        assert request.url is not None
        return request.url

    async def get_upload_url(
        self, object_name: str, expires: timedelta | None = None
    ) -> str:
        try:
            if self._create_only:
                return self._presign_create(object_name, expires=expires)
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
            if self._create_only:
                return self._presign_create(object_name, upload_id)
            return self._client.get_presigned_url(
                "POST",
                self._bucket_name,
                object_name,
                expires=self._url_expire,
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
                expires=self._url_expire,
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
                expires=self._url_expire,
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
            complete_headers=self._write_headers,
        )

    async def create_upload(self, bucket_location: str, size: int) -> S3UploadDetails:
        if self._bucket_id is None:
            raise ValueError("Bucket secret ID is required for creating upload URLs")

        self.validate_size(size)

        if self.should_use_multipart(size):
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
            headers=self._write_headers,
            bucket_location=bucket_location,
            bucket_secret_id=self._bucket_id,
        )
