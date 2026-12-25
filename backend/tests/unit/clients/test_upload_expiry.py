from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from luml.clients.azure_storage_client import AzureBlobClient
from luml.clients.s3_storage_client import S3Client
from luml.schemas.bucket_secrets import AzureBucketSecretCreateIn, S3BucketSecret

from tests.support.bucket_secrets import CONNECTION_STRING


async def test_s3_upload_expiry_only_applies_to_one_url(
    bucket_secret: S3BucketSecret,
) -> None:
    client = S3Client(bucket_secret)
    short = await client.get_upload_url("chunks/log", timedelta(minutes=15))
    default = await client.get_upload_url("artifact")

    assert parse_qs(urlsplit(short).query)["X-Amz-Expires"] == ["900"]
    assert parse_qs(urlsplit(default).query)["X-Amz-Expires"] == ["43200"]


async def test_azure_upload_expiry_only_applies_to_one_url() -> None:
    client = AzureBlobClient(
        AzureBucketSecretCreateIn(endpoint=CONNECTION_STRING, bucket_name="container")
    )
    now = datetime(2026, 1, 1, tzinfo=UTC)
    with patch("luml.clients.azure_storage_client.datetime") as clock:
        clock.now.return_value = now
        short = await client.get_upload_url("chunks/log", timedelta(minutes=15))
        default = await client.get_upload_url("artifact")

    assert urlsplit(short).path == "/container/chunks/log"
    query = parse_qs(urlsplit(short).query)
    assert query["sig"]
    assert query["sp"] == ["cw"]
    assert datetime.fromisoformat(query["se"][0]) == now + timedelta(minutes=15)
    expiry = parse_qs(urlsplit(default).query)["se"][0]
    assert datetime.fromisoformat(expiry) == now + timedelta(hours=12)
