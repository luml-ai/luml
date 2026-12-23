"""Sample S3 cleanup for bucket owners using AWS environment credentials."""

import argparse
import os
import re
from collections.abc import Iterator

from minio import Minio
from minio.credentials import EnvAWSProvider
from minio.deleteobjects import DeleteObject

UUID_PATTERN = r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"
ARTIFACT_PREFIX = re.compile(
    rf"orbit-{UUID_PATTERN}/collection-{UUID_PATTERN}/"
    rf"|organization-{UUID_PATTERN}/(?:agents/{UUID_PATTERN}/)?skills/"
)
# The greedy prefix picks the innermost belt. A chunk name has no trailing slash.
BELT_FOLDER = re.compile(rf"(?:.*/)?belt-{UUID_PATTERN}/", re.DOTALL)


def deleted_belt_objects(client: Minio, bucket: str) -> Iterator[DeleteObject]:
    live_indexes: set[str] = set()
    for obj in client.list_objects(bucket, recursive=True):
        key = obj.object_name
        if not key or ARTIFACT_PREFIX.match(key):
            continue
        folder = BELT_FOLDER.match(key)
        if not folder:
            continue
        index = folder.group() + "index"
        if index in live_indexes:
            continue
        # A writer can create the index between listing pages, so never cache a miss.
        if key == index or any(
            item.object_name == index
            for item in client.list_objects(bucket, prefix=index, recursive=True)
        ):
            live_indexes.add(index)
        else:
            yield DeleteObject(key)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Delete objects whose innermost belt-<uuid>/ folder has no index. "
            "This scans the entire S3 bucket using AWS environment credentials."
        ),
    )
    parser.add_argument("bucket")
    args = parser.parse_args()
    s3 = Minio(
        "s3.amazonaws.com", credentials=EnvAWSProvider(), region=os.getenv("AWS_REGION")
    )
    for error in s3.remove_objects(args.bucket, deleted_belt_objects(s3, args.bucket)):
        raise RuntimeError(f"Failed to delete {error.name!r}: {error.code}")


if __name__ == "__main__":
    main()
