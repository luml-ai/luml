import sys
from collections.abc import Iterable, Iterator
from unittest.mock import Mock

import pytest
from luml.schemas.belts import belt_location
from minio import Minio
from minio.datatypes import Object
from minio.deleteobjects import DeleteError, DeleteObject
from utils import cleanup_s3_belts

from tests.support.ids import (
    ARTIFACT_ID,
    COLLECTION_ID,
    ORBIT_ID,
    ORGANIZATION_ID,
    OTHER_ORBIT_ID,
)

BUCKET = "test-bucket"
OUTER = belt_location(ORGANIZATION_ID, ORBIT_ID, ARTIFACT_ID)
INNER = belt_location(ORGANIZATION_ID, ORBIT_ID, OTHER_ORBIT_ID, OUTER)


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Mock:
    client = Mock(spec=Minio)
    monkeypatch.setattr(cleanup_s3_belts, "Minio", Mock(return_value=client))
    monkeypatch.setattr(sys, "argv", ["cleanup_s3_belts.py", BUCKET])
    return client


@pytest.fixture
def keys(client: Mock) -> set[str]:
    keys: set[str] = set()

    def list_objects(
        bucket: str, prefix: str = "", *, recursive: bool
    ) -> Iterator[Object]:
        assert bucket == BUCKET
        assert recursive
        return (Object(bucket, key) for key in sorted(keys) if key.startswith(prefix))

    def remove_objects(
        bucket: str, objects: Iterable[DeleteObject]
    ) -> Iterator[DeleteError]:
        assert bucket == BUCKET
        for obj in objects:
            keys.remove(obj.name)
        return iter(())

    client.list_objects.side_effect = list_objects
    client.remove_objects.side_effect = remove_objects
    return keys


def test_deleted_inner_belt_and_late_uploads_leave_outer_belt_alone(
    keys: set[str],
) -> None:
    live = {f"{OUTER}/index", f"{OUTER}/chunks/log", f"{OUTER}/chunks/belt-{ORBIT_ID}"}
    keys.update(live, {f"{INNER}/chunks/first", f"{INNER}/chunks/index"})

    cleanup_s3_belts.main()
    assert keys == live

    keys.add(f"{INNER}/chunks/late")
    cleanup_s3_belts.main()
    assert keys == live


def test_deleted_outer_belt_keeps_an_indexed_child(keys: set[str]) -> None:
    live = {f"{INNER}/index", f"{INNER}/chunks/part"}
    keys.update(
        live,
        {
            f"{OUTER}/",
            f"{OUTER}/chunks/log",
            f"{OUTER}/index.bak",
            f"{OUTER}/other/index",
            f"{INNER}/belt-{ORBIT_ID}/chunks/log",
        },
    )

    cleanup_s3_belts.main()

    assert keys == live


def test_only_exact_belt_folders_count_regardless_of_parent(keys: set[str]) -> None:
    unrelated = {
        "index",
        "belt-logs/chunks/part",
        f"archive/not-belt-{ARTIFACT_ID}/chunks/part",
        f"archive/belt-{ARTIFACT_ID}-old/chunks/part",
        f"archive/belt-{ARTIFACT_ID}",
        f"archive/belt-{ARTIFACT_ID.hex}/chunks/part",
    }
    keys.update(
        unrelated, {f"archive/belt-{ARTIFACT_ID}/data", f"belt-{ORBIT_ID}/data"}
    )

    cleanup_s3_belts.main()

    assert keys == unrelated


def test_belt_folders_in_artifact_filenames_are_preserved(keys: set[str]) -> None:
    filename = f"{ARTIFACT_ID.hex}-archive/belt-{OTHER_ORBIT_ID}/file.luml"
    artifacts = {
        f"orbit-{ORBIT_ID}/collection-{COLLECTION_ID}/{filename}",
        f"organization-{ORGANIZATION_ID}/skills/{filename}",
        f"organization-{ORGANIZATION_ID}/agents/{ORBIT_ID}/skills/{filename}",
    }
    keys.update(artifacts, {f"{INNER}/chunks/part"})

    cleanup_s3_belts.main()

    assert keys == artifacts


def test_first_chunk_uploaded_between_listing_pages_survives(
    client: Mock, keys: set[str]
) -> None:
    keys.add(f"{OUTER}/")
    index = f"{OUTER}/index"
    chunk = f"{OUTER}/chunks/first"
    list_objects = client.list_objects.side_effect

    def list_with_upload(
        bucket: str, prefix: str = "", *, recursive: bool
    ) -> Iterator[Object]:
        yield from list_objects(bucket, prefix, recursive=recursive)
        if not prefix:
            keys.add(index)
            keys.add(chunk)
            yield Object(bucket, chunk)
            yield Object(bucket, index)

    client.list_objects.side_effect = list_with_upload
    cleanup_s3_belts.main()

    assert {index, chunk} <= keys


def test_removing_all_indexes_cleans_the_whole_tree(keys: set[str]) -> None:
    indexes = {f"{OUTER}/index", f"{INNER}/index"}
    chunks = {f"{OUTER}/chunks/a", f"{INNER}/chunks/b"}
    keys.update(indexes, chunks)

    cleanup_s3_belts.main()
    assert keys == indexes | chunks

    keys.difference_update(indexes)
    cleanup_s3_belts.main()
    assert not keys


def test_failed_index_lookup_does_not_authorize_deletion(
    client: Mock, keys: set[str]
) -> None:
    chunk = f"{OUTER}/chunks/part"
    keys.add(chunk)
    client.list_objects.side_effect = [[Object(BUCKET, chunk)], PermissionError]

    with pytest.raises(PermissionError):
        cleanup_s3_belts.main()

    assert keys == {chunk}


def test_per_object_deletion_failure_is_reported(client: Mock, keys: set[str]) -> None:
    chunk = f"{OUTER}/chunks/part"
    keys.add(chunk)

    def deny_deletion(
        bucket: str, objects: Iterable[DeleteObject]
    ) -> Iterator[DeleteError]:
        for obj in objects:
            yield DeleteError("AccessDenied", "Access denied", obj.name, None)

    client.remove_objects.side_effect = deny_deletion

    with pytest.raises(RuntimeError, match="AccessDenied"):
        cleanup_s3_belts.main()
