from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request

from luml.handlers.bucket_secrets import BucketSecretHandler
from luml.infra.dependencies import UserAuthentication
from luml.infra.endpoint_responses import endpoint_responses
from luml.infra.exceptions import InsufficientPermissionsError
from luml.models.auth import AuthAgent
from luml.schemas.bucket_secrets import (
    BucketSecretCreateIn,
    BucketSecretUrls,
)
from luml.schemas.storage import (
    AzureMultiPartUploadDetails,
    BucketMultipartUpload,
    S3MultiPartUploadDetails,
)

bucket_secret_urls_router = APIRouter(
    prefix="/bucket-secrets",
    tags=["bucket-secrets"],
)

bucket_secret_handler = BucketSecretHandler()


@bucket_secret_urls_router.post(
    "/urls",
    dependencies=[Depends(UserAuthentication(["jwt", "api_key"]))],
    responses=endpoint_responses,
    response_model=BucketSecretUrls,
)
async def get_bucket_secret_connection_urls(
    secret: BucketSecretCreateIn,
) -> BucketSecretUrls:
    return await bucket_secret_handler.generate_bucket_urls(secret)


@bucket_secret_urls_router.post(
    "/upload/multipart",
    dependencies=[Depends(UserAuthentication(["jwt", "api_key", "agent"]))],
    responses=endpoint_responses,
    response_model=S3MultiPartUploadDetails | AzureMultiPartUploadDetails,
)
async def get_bucket_multipart_urls(
    request: Request,
    data: BucketMultipartUpload,
    work_id: Annotated[UUID | None, Header(alias="X-Agent-Work-ID")] = None,
) -> S3MultiPartUploadDetails | AzureMultiPartUploadDetails:
    if isinstance(request.user, AuthAgent):
        if work_id is None:
            raise InsufficientPermissionsError()
        return await bucket_secret_handler.get_bucket_multipart_urls(
            request.user.id, data, agent_work=(work_id, request.user.key_hash)
        )
    return await bucket_secret_handler.get_bucket_multipart_urls(request.user.id, data)
