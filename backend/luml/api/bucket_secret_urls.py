from fastapi import APIRouter, Depends, Request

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
    dependencies=[
        Depends(UserAuthentication(["jwt", "api_key", "agent", "agent_work"]))
    ],
    responses=endpoint_responses,
    response_model=S3MultiPartUploadDetails | AzureMultiPartUploadDetails,
)
async def get_bucket_multipart_urls(
    request: Request,
    data: BucketMultipartUpload,
) -> S3MultiPartUploadDetails | AzureMultiPartUploadDetails:
    if isinstance(request.user, AuthAgent):
        if request.user.work_id is None:
            raise InsufficientPermissionsError()
        return await bucket_secret_handler.get_bucket_multipart_urls(
            request.user.id,
            data,
            agent_work=(request.user.work_id, request.user.key_hash),
        )
    return await bucket_secret_handler.get_bucket_multipart_urls(request.user.id, data)
