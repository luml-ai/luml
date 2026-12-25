import uuid

from pydantic import BaseModel, Field

from luml.constants import MAX_FILE_SIZE_BYTES
from luml.schemas.bucket_secrets import BucketType


class PartDetails(BaseModel):
    part_number: int
    url: str
    start_byte: int
    end_byte: int
    part_size: int


class S3UploadDetails(BaseModel):
    type: BucketType = BucketType.S3
    url: str
    headers: dict[str, str] = Field(default_factory=dict, exclude_if=lambda h: not h)
    multipart: bool = False
    bucket_location: str
    bucket_secret_id: uuid.UUID


class AzureUploadDetails(BaseModel):
    type: BucketType = BucketType.AZURE
    url: str | None = None
    multipart: bool = False
    bucket_location: str
    bucket_secret_id: uuid.UUID


class S3MultiPartUploadDetails(BaseModel):
    type: BucketType = BucketType.S3
    upload_id: str
    parts: list[PartDetails]
    complete_url: str
    complete_headers: dict[str, str] = Field(
        default_factory=dict, exclude_if=lambda h: not h
    )


class AzureMultiPartUploadDetails(BaseModel):
    type: BucketType = BucketType.AZURE
    parts: list[PartDetails]
    complete_url: str


class BucketMultipartUpload(BaseModel):
    bucket_id: uuid.UUID
    bucket_location: str
    size: int = Field(gt=0, le=MAX_FILE_SIZE_BYTES)
    upload_id: str | None = None
