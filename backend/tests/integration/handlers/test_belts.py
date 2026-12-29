import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs, urlsplit

import pytest
from luml.clients.s3_storage_client import S3Client
from luml.handlers.belts import BeltHandler
from luml.infra.db import engine as shared_engine
from luml.infra.exceptions import (
    ApplicationError,
    BucketConnectionError,
    BucketSecretNotFoundError,
    ChunkNameTakenError,
    NotFoundError,
    OrbitError,
    OrbitNotFoundError,
    OrganizationLimitReachedError,
)
from luml.models import BeltOrm, ChartedChunkOrm
from luml.repositories.bucket_secrets import BucketSecretRepository
from luml.repositories.orbits import OrbitRepository
from luml.repositories.platform_admin import PlatformAdminRepository
from luml.repositories.users import UserRepository
from luml.schemas.belts import Belt, BeltKind, CreatedBelt
from luml.schemas.bucket_secrets import BucketSecretUpdate, S3BucketSecretCreate
from luml.schemas.orbit import OrbitUpdate
from luml.schemas.platform_admin import OrganizationLimitsUpdate
from minio import Minio
from sqlalchemy import select, update

from tests.support.builders import create_sibling_orbit, create_sibling_organization
from tests.support.ids import OTHER_ORBIT_ID
from tests.support.seeds import OrbitFixtureData


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Mock:
    clock = Mock()
    clock.now.return_value = datetime(2026, 1, 1, tzinfo=UTC)
    monkeypatch.setattr("luml.handlers.belts.datetime", clock)
    return clock


@pytest.fixture
async def handler(
    seeded_orbit: OrbitFixtureData, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[BeltHandler]:
    data = seeded_orbit
    await BucketSecretRepository(data.engine).update_bucket_secret(
        BucketSecretUpdate(
            id=data.bucket_secret.id, access_key="test-key", secret_key="test-secret"
        ),
        data.organization.id,
    )
    request = Mock(side_effect=AssertionError("Storage must not be contacted"))
    monkeypatch.setattr(Minio, "_url_open", request)
    await shared_engine.dispose()
    yield BeltHandler()
    await shared_engine.dispose()
    request.assert_not_called()


async def test_chunk_urls_are_scoped_to_the_belt_across_lock_and_unlock(
    handler: BeltHandler, seeded_orbit: OrbitFixtureData
) -> None:
    data = seeded_orbit
    orbit_id = data.orbit.id
    created = await handler.create_belt(orbit_id)
    belt = created.belt
    assert belt.kind == BeltKind.UNCHARTED
    prefix = f"organization-{data.organization.id}/orbit-{orbit_id}/belt-{belt.id}"
    assert urlsplit(created.index_url).path == f"/test-bucket/{prefix}/index"
    index_query = parse_qs(urlsplit(created.index_url).query)
    assert "X-Amz-Signature" in index_query
    assert index_query["X-Amz-Expires"] == ["900"]

    names = ["run.log", "part-2"]
    uploads = await handler.chunk_upload_urls(orbit_id, belt.id, names)
    assert [item.name for item in uploads] == names
    for item in uploads:
        url = urlsplit(item.url)
        assert url.path == f"/test-bucket/{prefix}/chunks/{item.name}"
        assert parse_qs(url.query)["X-Amz-Expires"] == ["900"]

    locked = await handler.lock_belt(orbit_id, belt.id)
    assert locked.locked_at is not None
    with pytest.raises(ApplicationError, match="locked"):
        await handler.chunk_upload_urls(orbit_id, belt.id, ["next"])
    downloads = await handler.chunk_download_urls(orbit_id, belt.id, names)
    assert [urlsplit(item.url).path for item in downloads] == [
        urlsplit(item.url).path for item in uploads
    ]
    assert all("X-Amz-Signature" in item.url for item in downloads)
    unlocked = await handler.unlock_belt(orbit_id, belt.id)
    assert unlocked.locked_at is None
    assert await handler.chunk_upload_urls(orbit_id, belt.id, ["next"])


async def test_counted_belt_tolerates_holes_and_appends_after_unlock(
    handler: BeltHandler, seeded_orbit: OrbitFixtureData
) -> None:
    orbit_id = seeded_orbit.orbit.id
    created = await handler.create_belt(orbit_id, kind=BeltKind.COUNTED)
    belt = created.belt
    assert belt.kind == BeltKind.COUNTED
    assert belt.highest_chunk_number is None
    assert urlsplit(created.index_url).path == f"/test-bucket/{belt.index_location}"
    with pytest.raises(ApplicationError):
        await handler.counted_chunk_download_urls(orbit_id, belt.id, [0])

    uploads = await handler.counted_chunk_upload_urls(orbit_id, belt.id, 10)
    assert [item.number for item in uploads] == list(range(10))
    for item in uploads:
        url = urlsplit(item.url)
        assert (
            url.path == f"/test-bucket/{belt.bucket_location}/chunks/{item.number:019d}"
        )
        assert parse_qs(url.query)["X-Amz-Expires"] == ["900"]

    uploaded_paths = {
        urlsplit(item.url).path for item in uploads if item.number not in {3, 7}
    }
    locked = await handler.lock_belt(orbit_id, belt.id)
    assert locked.locked_at is not None
    with pytest.raises(ApplicationError, match="locked"):
        await handler.counted_chunk_upload_urls(orbit_id, belt.id, 1)

    reader = await handler.get_belt(orbit_id, belt.id)
    assert reader.highest_chunk_number == 9
    downloads = await handler.counted_chunk_download_urls(
        orbit_id, belt.id, range(reader.highest_chunk_number + 1)
    )
    assert [item.number for item in downloads] == list(range(10))
    assert all("X-Amz-Signature" in item.url for item in downloads)
    assert [
        item.number
        for item in downloads
        if urlsplit(item.url).path not in uploaded_paths
    ] == [3, 7]
    with pytest.raises(ApplicationError):
        await handler.counted_chunk_download_urls(orbit_id, belt.id, [0, 10])

    await handler.unlock_belt(orbit_id, belt.id)
    more = await handler.counted_chunk_upload_urls(orbit_id, belt.id, 2)
    assert [item.number for item in more] == [10, 11]
    paths = [urlsplit(item.url).path for item in uploads + more]
    assert paths == sorted(paths)


async def test_concurrent_counted_batches_share_one_row_at_the_plan_limit(
    handler: BeltHandler, seeded_orbit: OrbitFixtureData
) -> None:
    data = seeded_orbit
    orbit_id = data.orbit.id
    admin = PlatformAdminRepository(data.engine)
    await admin.update_organization_limits(
        data.organization.id, OrganizationLimitsUpdate(registered_limits={"belts": 1})
    )
    belt = (await handler.create_belt(orbit_id, kind=BeltKind.COUNTED)).belt
    with pytest.raises(OrganizationLimitReachedError):
        await handler.create_belt(orbit_id, kind=BeltKind.COUNTED)

    batches = await asyncio.gather(
        handler.counted_chunk_upload_urls(orbit_id, belt.id, 2),
        handler.counted_chunk_upload_urls(orbit_id, belt.id, 3),
    )
    assert [len(batch) for batch in batches] == [2, 3]
    numbers = sorted([item.number for item in batch] for batch in batches)
    assert numbers in ([[0, 1], [2, 3, 4]], [[0, 1, 2], [3, 4]])
    assert (await handler.get_belt(orbit_id, belt.id)).highest_chunk_number == 4
    details = await admin.get_organization_details(data.organization.id)
    assert details is not None
    limit = next(row for row in details.registered_limits if row.name == "belts")
    assert limit.used == 1


async def test_counted_chunks_are_scoped_to_their_belt_kind_and_orbit(
    handler: BeltHandler, seeded_orbit: OrbitFixtureData, clock: Mock
) -> None:
    orbit_id = seeded_orbit.orbit.id
    outer = (await handler.create_belt(orbit_id)).belt
    inner = (await handler.create_belt(orbit_id, outer.id, kind=BeltKind.COUNTED)).belt
    assert inner.bucket_location == f"{outer.bucket_location}/belt-{inner.id}"
    with pytest.raises(ApplicationError):
        await handler.counted_chunk_upload_urls(orbit_id, outer.id, 1)
    with pytest.raises(ApplicationError):
        await handler.counted_chunk_download_urls(orbit_id, outer.id, [0])
    with pytest.raises(NotFoundError):
        await handler.get_belt(OTHER_ORBIT_ID, inner.id)
    with pytest.raises(NotFoundError):
        await handler.counted_chunk_upload_urls(OTHER_ORBIT_ID, inner.id, 1)

    await handler.counted_chunk_upload_urls(orbit_id, inner.id, 1)
    with pytest.raises(NotFoundError):
        await handler.counted_chunk_download_urls(OTHER_ORBIT_ID, inner.id, [0])
    with pytest.raises(ApplicationError):
        await handler.chunk_upload_urls(orbit_id, inner.id, ["0000000000000000000"])
    with pytest.raises(ApplicationError):
        await handler.chunk_download_urls(orbit_id, inner.id, ["arbitrary"])

    clock.now.return_value += timedelta(hours=1)
    indexes = await handler.request_delete_urls(orbit_id, outer.id)
    assert {item.belt_id for item in indexes} == {outer.id, inner.id}
    with pytest.raises(ApplicationError, match="deleted"):
        await handler.counted_chunk_upload_urls(orbit_id, inner.id, 1)
    await handler.confirm_delete(orbit_id, outer.id)
    with pytest.raises(NotFoundError):
        await handler.get_belt(orbit_id, inner.id)


async def test_counted_batch_signing_failure_does_not_consume_numbers(
    handler: BeltHandler,
    seeded_orbit: OrbitFixtureData,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    orbit_id = seeded_orbit.orbit.id
    belt = (await handler.create_belt(orbit_id, kind=BeltKind.COUNTED)).belt
    await handler.counted_chunk_upload_urls(orbit_id, belt.id, 1)
    with monkeypatch.context() as patch:
        patch.setattr(
            S3Client,
            "get_upload_url",
            AsyncMock(side_effect=["first", BucketConnectionError()]),
        )
        with pytest.raises(BucketConnectionError):
            await handler.counted_chunk_upload_urls(orbit_id, belt.id, 2)
    assert (await handler.get_belt(orbit_id, belt.id)).highest_chunk_number == 0
    retry = await handler.counted_chunk_upload_urls(orbit_id, belt.id, 2)
    assert [item.number for item in retry] == [1, 2]


async def test_counted_batch_cannot_overflow_the_persisted_number(
    handler: BeltHandler, seeded_orbit: OrbitFixtureData
) -> None:
    orbit_id = seeded_orbit.orbit.id
    belt = (await handler.create_belt(orbit_id, kind=BeltKind.COUNTED)).belt
    maximum = 2**63 - 1
    async with seeded_orbit.engine.begin() as connection:
        await connection.execute(
            update(BeltOrm)
            .where(BeltOrm.id == belt.id)
            .values(highest_chunk_number=maximum - 1)
        )
    with pytest.raises(ApplicationError):
        await handler.counted_chunk_upload_urls(orbit_id, belt.id, 2)
    last = await handler.counted_chunk_upload_urls(orbit_id, belt.id, 1)
    assert last[0].number == maximum
    assert urlsplit(last[0].url).path.endswith(f"/chunks/{maximum}")


async def test_charted_belt_locks_only_after_every_chunk_is_resolved(
    handler: BeltHandler, seeded_orbit: OrbitFixtureData
) -> None:
    orbit_id = seeded_orbit.orbit.id
    created = await handler.create_belt(orbit_id, kind=BeltKind.CHARTED)
    belt = created.belt
    assert belt.kind == BeltKind.CHARTED
    assert urlsplit(created.index_url).path == f"/test-bucket/{belt.index_location}"
    assert await handler.list_charted_chunks(orbit_id, belt.id) == []

    names = [f"part-{number}" for number in range(10)]
    uploads = await handler.charted_chunk_upload_urls(orbit_id, belt.id, names)
    assert [item.name for item in uploads] == names
    for item in uploads:
        url = urlsplit(item.url)
        assert url.path == f"/test-bucket/{belt.bucket_location}/chunks/{item.name}"
        assert parse_qs(url.query)["X-Amz-Expires"] == ["900"]

    for number in reversed(range(8)):
        await handler.confirm_charted_chunk(
            orbit_id, belt.id, names[number], size=number, checksum=f"hash-{number}"
        )
    chunks = await handler.list_charted_chunks(orbit_id, belt.id)
    assert [(chunk.name, chunk.size, chunk.checksum) for chunk in chunks] == [
        (name, number, f"hash-{number}") for number, name in enumerate(names[:8])
    ]
    with pytest.raises(NotFoundError):
        await handler.charted_chunk_download_urls(orbit_id, belt.id, names)
    with pytest.raises(ApplicationError, match="unconfirmed") as refused:
        await handler.lock_belt(orbit_id, belt.id)
    assert refused.value.status_code == 409
    assert (await handler.get_belt(orbit_id, belt.id)).locked_at is None

    await handler.confirm_charted_chunk(
        orbit_id, belt.id, names[8], size=8, checksum="hash-8"
    )
    with pytest.raises(ApplicationError, match="unconfirmed"):
        await handler.lock_belt(orbit_id, belt.id)
    await handler.withdraw_charted_chunk(orbit_id, belt.id, names[9])
    assert (await handler.lock_belt(orbit_id, belt.id)).locked_at is not None
    with pytest.raises(ApplicationError, match="locked"):
        await handler.charted_chunk_upload_urls(orbit_id, belt.id, ["next"])
    downloads = await handler.charted_chunk_download_urls(
        orbit_id, belt.id, [names[8], names[0]]
    )
    assert [item.name for item in downloads] == [names[8], names[0]]
    assert [urlsplit(item.url).path for item in downloads] == [
        urlsplit(uploads[index].url).path for index in (8, 0)
    ]
    assert all("X-Amz-Signature" in item.url for item in downloads)
    with pytest.raises(NotFoundError):
        await handler.charted_chunk_download_urls(orbit_id, belt.id, [names[9]])

    await handler.unlock_belt(orbit_id, belt.id)
    assert await handler.charted_chunk_upload_urls(orbit_id, belt.id, [names[9]])
    with pytest.raises(ApplicationError, match="confirmed"):
        await handler.charted_chunk_upload_urls(
            orbit_id, belt.id, [names[0]], take_over=True
        )


async def test_charted_chunk_takeover_is_explicit_and_only_for_pending_names(
    handler: BeltHandler, seeded_orbit: OrbitFixtureData
) -> None:
    orbit_id = seeded_orbit.orbit.id
    belt = (await handler.create_belt(orbit_id, kind=BeltKind.CHARTED)).belt
    await handler.charted_chunk_upload_urls(orbit_id, belt.id, ["part"])
    with pytest.raises(
        ChunkNameTakenError, match="requested but not uploaded"
    ) as error:
        await handler.charted_chunk_upload_urls(orbit_id, belt.id, ["new", "part"])
    assert error.value.status_code == 409
    assert error.value.name == "part"
    assert not error.value.confirmed
    with pytest.raises(NotFoundError):
        await handler.withdraw_charted_chunk(orbit_id, belt.id, "new")

    retry = await handler.charted_chunk_upload_urls(
        orbit_id, belt.id, ["part"], take_over=True
    )
    assert retry[0].name == "part"
    assert "X-Amz-Signature" in retry[0].url
    await handler.confirm_charted_chunk(
        orbit_id, belt.id, "part", size=0, checksum="original"
    )
    for take_over in (False, True):
        with pytest.raises(ChunkNameTakenError, match="confirmed") as confirmed:
            await handler.charted_chunk_upload_urls(
                orbit_id, belt.id, ["part"], take_over=take_over
            )
        assert confirmed.value.status_code == 409
        assert confirmed.value.name == "part"
        assert confirmed.value.confirmed
    with pytest.raises(ApplicationError, match="confirmed"):
        await handler.withdraw_charted_chunk(orbit_id, belt.id, "part")
    with pytest.raises(ApplicationError, match="confirmed"):
        await handler.confirm_charted_chunk(
            orbit_id, belt.id, "part", size=1, checksum="replacement"
        )
    with pytest.raises(NotFoundError):
        await handler.confirm_charted_chunk(
            orbit_id, belt.id, "missing", size=1, checksum="unknown"
        )
    (chunk,) = await handler.list_charted_chunks(orbit_id, belt.id)
    assert (chunk.name, chunk.size, chunk.checksum) == ("part", 0, "original")


async def test_charted_batches_reserve_only_new_rows_against_the_organization_limit(
    handler: BeltHandler, seeded_orbit: OrbitFixtureData
) -> None:
    data = seeded_orbit
    orbit_id = data.orbit.id
    admin = PlatformAdminRepository(data.engine)
    await admin.update_organization_limits(
        data.organization.id, OrganizationLimitsUpdate(registered_limits={"belts": 4})
    )
    belt = (await handler.create_belt(orbit_id, kind=BeltKind.CHARTED)).belt
    counted = (await handler.create_belt(orbit_id, kind=BeltKind.COUNTED)).belt
    with pytest.raises(OrganizationLimitReachedError):
        await handler.charted_chunk_upload_urls(orbit_id, belt.id, ["a", "b", "c"])
    await handler.charted_chunk_upload_urls(orbit_id, belt.id, ["a"])
    await handler.charted_chunk_upload_urls(
        orbit_id, belt.id, ["a", "b"], take_over=True
    )
    await handler.confirm_charted_chunk(orbit_id, belt.id, "a", size=1, checksum="x")
    details = await admin.get_organization_details(data.organization.id)
    assert details is not None
    limit = next(row for row in details.registered_limits if row.name == "belts")
    assert (limit.used, limit.limit) == (4, 4)
    assert details.usage.artifacts == 0
    with pytest.raises(OrganizationLimitReachedError):
        await handler.create_belt(orbit_id)
    with pytest.raises(OrganizationLimitReachedError):
        await handler.charted_chunk_upload_urls(orbit_id, belt.id, ["c"])
    assert await handler.counted_chunk_upload_urls(orbit_id, counted.id, 2)
    assert await handler.charted_chunk_upload_urls(
        orbit_id, belt.id, ["b"], take_over=True
    )
    await handler.withdraw_charted_chunk(orbit_id, belt.id, "b")
    assert await handler.charted_chunk_upload_urls(orbit_id, belt.id, ["c"])


async def test_charted_batches_in_different_orbits_compete_for_the_last_slots(
    handler: BeltHandler, seeded_orbit: OrbitFixtureData
) -> None:
    data = seeded_orbit
    org_id = data.organization.id
    other = await create_sibling_orbit(data.engine, org_id, data.bucket_secret.id)
    await PlatformAdminRepository(data.engine).update_organization_limits(
        org_id, OrganizationLimitsUpdate(registered_limits={"belts": 4})
    )
    first = (await handler.create_belt(data.orbit.id, kind=BeltKind.CHARTED)).belt
    second = (await handler.create_belt(other.id, kind=BeltKind.CHARTED)).belt
    results = await asyncio.gather(
        handler.charted_chunk_upload_urls(first.orbit_id, first.id, ["a", "b"]),
        handler.charted_chunk_upload_urls(second.orbit_id, second.id, ["a", "b"]),
        return_exceptions=True,
    )
    assert sum(isinstance(result, list) for result in results) == 1
    assert sum(isinstance(item, OrganizationLimitReachedError) for item in results) == 1


async def test_concurrent_charted_registration_cannot_bypass_a_lock_or_claim(
    handler: BeltHandler, seeded_orbit: OrbitFixtureData
) -> None:
    orbit_id = seeded_orbit.orbit.id
    belt = (await handler.create_belt(orbit_id, kind=BeltKind.CHARTED)).belt
    results = await asyncio.gather(
        handler.charted_chunk_upload_urls(orbit_id, belt.id, ["same"]),
        handler.charted_chunk_upload_urls(orbit_id, belt.id, ["same"]),
        return_exceptions=True,
    )
    assert sum(isinstance(result, list) for result in results) == 1
    assert sum(isinstance(result, ChunkNameTakenError) for result in results) == 1

    await handler.withdraw_charted_chunk(orbit_id, belt.id, "same")
    uploads, locked = await asyncio.gather(
        handler.charted_chunk_upload_urls(orbit_id, belt.id, ["new"]),
        handler.lock_belt(orbit_id, belt.id),
        return_exceptions=True,
    )
    if isinstance(uploads, list):
        assert isinstance(locked, ApplicationError)
        assert locked.status_code == 409
        assert (await handler.get_belt(orbit_id, belt.id)).locked_at is None
    else:
        assert isinstance(uploads, ApplicationError)
        assert uploads.status_code == 409
        assert isinstance(locked, Belt)
        assert locked.locked_at is not None


async def test_charted_batch_signing_failure_leaves_no_registration(
    handler: BeltHandler,
    seeded_orbit: OrbitFixtureData,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    orbit_id = seeded_orbit.orbit.id
    belt = (await handler.create_belt(orbit_id, kind=BeltKind.CHARTED)).belt
    with monkeypatch.context() as patch:
        patch.setattr(
            S3Client,
            "get_upload_url",
            AsyncMock(side_effect=["first", BucketConnectionError()]),
        )
        with pytest.raises(BucketConnectionError):
            await handler.charted_chunk_upload_urls(orbit_id, belt.id, ["a", "b"])
    assert await handler.charted_chunk_upload_urls(orbit_id, belt.id, ["a", "b"])


async def test_charted_operations_require_the_correct_orbit_and_belt_kind(
    handler: BeltHandler, seeded_orbit: OrbitFixtureData
) -> None:
    orbit_id = seeded_orbit.orbit.id
    plain = (await handler.create_belt(orbit_id)).belt
    belt = (await handler.create_belt(orbit_id, kind=BeltKind.CHARTED)).belt
    with pytest.raises(ApplicationError, match="charted"):
        await handler.charted_chunk_upload_urls(orbit_id, plain.id, ["part"])
    with pytest.raises(ApplicationError, match="charted"):
        await handler.list_charted_chunks(orbit_id, plain.id)
    with pytest.raises(ApplicationError, match="uncharted"):
        await handler.chunk_upload_urls(orbit_id, belt.id, ["part"])
    with pytest.raises(ApplicationError, match="uncharted"):
        await handler.chunk_download_urls(orbit_id, belt.id, ["part"])
    with pytest.raises(NotFoundError):
        await handler.charted_chunk_upload_urls(OTHER_ORBIT_ID, belt.id, ["part"])
    await handler.charted_chunk_upload_urls(orbit_id, belt.id, ["part"])
    with pytest.raises(NotFoundError):
        await handler.withdraw_charted_chunk(OTHER_ORBIT_ID, belt.id, "part")
    with pytest.raises(NotFoundError):
        await handler.confirm_charted_chunk(
            OTHER_ORBIT_ID, belt.id, "part", size=1, checksum="x"
        )
    await handler.confirm_charted_chunk(
        orbit_id, belt.id, "part", size=2**63 - 1, checksum="x" * 255
    )
    (chunk,) = await handler.list_charted_chunks(orbit_id, belt.id)
    assert (chunk.size, chunk.checksum) == (2**63 - 1, "x" * 255)
    with pytest.raises(NotFoundError):
        await handler.list_charted_chunks(OTHER_ORBIT_ID, belt.id)
    with pytest.raises(NotFoundError):
        await handler.charted_chunk_download_urls(OTHER_ORBIT_ID, belt.id, ["part"])


async def test_nested_charted_belts_have_independent_names_and_cascade_on_delete(
    handler: BeltHandler, seeded_orbit: OrbitFixtureData, clock: Mock
) -> None:
    orbit_id = seeded_orbit.orbit.id
    outer = (await handler.create_belt(orbit_id, kind=BeltKind.CHARTED)).belt
    inner = (await handler.create_belt(orbit_id, outer.id, kind=BeltKind.CHARTED)).belt
    for belt in (outer, inner):
        await handler.charted_chunk_upload_urls(orbit_id, belt.id, ["same"])
    await handler.confirm_charted_chunk(
        orbit_id, outer.id, "same", size=1, checksum="x"
    )
    assert await handler.lock_belt(orbit_id, outer.id)
    assert await handler.list_charted_chunks(orbit_id, inner.id) == []

    clock.now.return_value += timedelta(hours=1)
    indexes = await handler.request_delete_urls(orbit_id, outer.id)
    assert {item.belt_id for item in indexes} == {outer.id, inner.id}
    with pytest.raises(ApplicationError, match="deleted"):
        await handler.charted_chunk_upload_urls(
            orbit_id, inner.id, ["same"], take_over=True
        )
    with pytest.raises(ApplicationError, match="deleted"):
        await handler.withdraw_charted_chunk(orbit_id, inner.id, "same")
    with pytest.raises(ApplicationError, match="deleted"):
        await handler.confirm_charted_chunk(
            orbit_id, inner.id, "same", size=1, checksum="y"
        )
    await handler.confirm_delete(orbit_id, outer.id)
    async with seeded_orbit.engine.connect() as connection:
        assert await connection.scalar(select(ChartedChunkOrm.name)) is None


async def test_delete_only_removes_the_requested_subtree_after_confirmation(
    handler: BeltHandler, seeded_orbit: OrbitFixtureData, clock: Mock
) -> None:
    orbit_id = seeded_orbit.orbit.id
    outer = (await handler.create_belt(orbit_id)).belt
    inner = (await handler.create_belt(orbit_id, outer.id)).belt
    nested = (await handler.create_belt(orbit_id, inner.id)).belt
    clock.now.return_value += timedelta(hours=1)
    sibling = (await handler.create_belt(orbit_id, outer.id)).belt
    assert inner.bucket_location == f"{outer.bucket_location}/belt-{inner.id}"
    assert nested.bucket_location == f"{inner.bucket_location}/belt-{nested.id}"
    uploads = await handler.chunk_upload_urls(orbit_id, inner.id, ["late"])
    with pytest.raises(ApplicationError, match="delete URLs") as refused:
        await handler.confirm_delete(orbit_id, inner.id)
    assert refused.value.status_code == 409

    for _ in range(2):
        indexes = await handler.request_delete_urls(orbit_id, inner.id)
        assert {item.belt_id: urlsplit(item.url).path for item in indexes} == {
            belt.id: f"/test-bucket/{belt.bucket_location}/index"
            for belt in (inner, nested)
        }
        assert all("X-Amz-Signature" in item.url for item in indexes)
    with pytest.raises(ApplicationError, match="deleted"):
        await handler.create_belt(orbit_id, nested.id)
    with pytest.raises(ApplicationError, match="deleted"):
        await handler.chunk_upload_urls(orbit_id, nested.id, ["next"])
    with pytest.raises(ApplicationError, match="deleted"):
        await handler.unlock_belt(orbit_id, nested.id)
    await handler.confirm_delete(orbit_id, inner.id)
    for belt in (inner, nested):
        with pytest.raises(NotFoundError):
            await handler.chunk_download_urls(orbit_id, belt.id, ["late"])
    assert await handler.chunk_upload_urls(orbit_id, outer.id, ["late"])
    replacement = (await handler.create_belt(orbit_id, outer.id)).belt
    assert replacement.id != inner.id
    assert replacement.bucket_location not in uploads[0].url
    clock.now.return_value += timedelta(hours=1)
    remaining = await handler.request_delete_urls(orbit_id, outer.id)
    assert {item.belt_id for item in remaining} == {
        outer.id,
        sibling.id,
        replacement.id,
    }
    await handler.confirm_delete(orbit_id, outer.id)
    with pytest.raises(NotFoundError):
        await handler.lock_belt(orbit_id, sibling.id)


async def test_deletion_waits_for_the_last_index_upload_to_settle(
    handler: BeltHandler, seeded_orbit: OrbitFixtureData, clock: Mock
) -> None:
    orbit_id = seeded_orbit.orbit.id
    outer = (await handler.create_belt(orbit_id)).belt
    clock.now.return_value += timedelta(hours=1)
    inner = (await handler.create_belt(orbit_id, outer.id)).belt

    for belt in (inner, outer):
        with pytest.raises(ApplicationError, match="index") as refused:
            await handler.request_delete_urls(orbit_id, belt.id)
        assert refused.value.status_code == 409
        with pytest.raises(ApplicationError, match="delete URLs"):
            await handler.confirm_delete(orbit_id, belt.id)

    clock.now.return_value += timedelta(minutes=15, seconds=1)
    with pytest.raises(ApplicationError, match="index"):
        await handler.request_delete_urls(orbit_id, outer.id)

    clock.now.return_value += timedelta(minutes=5)
    assert await handler.chunk_upload_urls(orbit_id, inner.id, ["late"])
    indexes = await handler.request_delete_urls(orbit_id, outer.id)
    assert {item.belt_id for item in indexes} == {outer.id, inner.id}
    await handler.confirm_delete(orbit_id, outer.id)
    with pytest.raises(NotFoundError):
        await handler.chunk_download_urls(orbit_id, inner.id, ["late"])


async def test_belt_ids_cannot_be_used_in_another_orbit(
    handler: BeltHandler, seeded_orbit: OrbitFixtureData
) -> None:
    data = seeded_orbit
    other = await create_sibling_orbit(
        data.engine, data.organization.id, data.bucket_secret.id
    )
    belt = (await handler.create_belt(data.orbit.id)).belt
    with pytest.raises(NotFoundError):
        await handler.create_belt(other.id, belt.id)
    with pytest.raises(NotFoundError):
        await handler.chunk_download_urls(other.id, belt.id, ["part"])
    with pytest.raises(NotFoundError):
        await handler.request_delete_urls(other.id, belt.id)
    with pytest.raises(NotFoundError):
        await handler.lock_belt(other.id, belt.id)
    assert await handler.chunk_upload_urls(data.orbit.id, belt.id, ["part"])


async def test_creation_requires_an_orbit_and_its_own_organizations_bucket(
    handler: BeltHandler, seeded_orbit: OrbitFixtureData
) -> None:
    data = seeded_orbit
    with pytest.raises(OrbitNotFoundError):
        await handler.create_belt(OTHER_ORBIT_ID)

    other = await create_sibling_organization(data.engine, data.user.id)
    orbit = await create_sibling_orbit(data.engine, other.id, data.bucket_secret.id)
    with pytest.raises(BucketSecretNotFoundError):
        await handler.create_belt(orbit.id)


async def test_concurrent_deletion_includes_every_accepted_descendant(
    handler: BeltHandler, seeded_orbit: OrbitFixtureData, clock: Mock
) -> None:
    orbit_id = seeded_orbit.orbit.id
    outer = (await handler.create_belt(orbit_id)).belt
    inner = (await handler.create_belt(orbit_id, outer.id)).belt
    clock.now.return_value += timedelta(hours=1)
    created, indexes = await asyncio.gather(
        handler.create_belt(orbit_id, inner.id),
        handler.request_delete_urls(orbit_id, outer.id),
        return_exceptions=True,
    )
    expected = {outer.id, inner.id}
    if isinstance(created, CreatedBelt):
        expected.add(created.belt.id)
        assert isinstance(indexes, ApplicationError)
        assert indexes.status_code == 409
        clock.now.return_value += timedelta(hours=1)
        indexes = await handler.request_delete_urls(orbit_id, outer.id)
    else:
        assert isinstance(created, ApplicationError)
        assert created.status_code == 409
    assert isinstance(indexes, list)
    assert {item.belt_id for item in indexes} == expected


async def test_belt_limit_counts_rows_across_orbits_until_confirmed_deletion(
    handler: BeltHandler, seeded_orbit: OrbitFixtureData, clock: Mock
) -> None:
    data = seeded_orbit
    admin = PlatformAdminRepository(data.engine)
    org_id = data.organization.id
    orbit_id = data.orbit.id
    other = await create_sibling_orbit(data.engine, org_id, data.bucket_secret.id)
    details = await admin.get_organization_details(org_id)
    assert details is not None
    limit = next(row for row in details.registered_limits if row.name == "belts")
    assert (limit.used, limit.limit) == (0, 500)
    await admin.update_organization_limits(
        org_id,
        OrganizationLimitsUpdate(artifacts_limit=0, registered_limits={"belts": 2}),
    )
    belt = (await handler.create_belt(orbit_id)).belt
    results = await asyncio.gather(
        handler.create_belt(orbit_id, belt.id),
        handler.create_belt(other.id),
        return_exceptions=True,
    )
    assert sum(isinstance(item, CreatedBelt) for item in results) == 1
    assert sum(isinstance(item, OrganizationLimitReachedError) for item in results) == 1
    clock.now.return_value += timedelta(hours=1)
    assert await handler.chunk_upload_urls(orbit_id, belt.id, ["a", "b", "c"])
    await handler.request_delete_urls(orbit_id, belt.id)
    with pytest.raises(OrganizationLimitReachedError):
        await handler.create_belt(other.id)
    details = await admin.update_organization_limits(
        org_id, OrganizationLimitsUpdate(registered_limits={"belts": 3})
    )
    assert details is not None
    assert details.usage.artifacts == 0
    limit = next(row for row in details.registered_limits if row.name == "belts")
    assert (limit.used, limit.limit) == (2, 3)
    await handler.create_belt(other.id)
    await handler.confirm_delete(orbit_id, belt.id)
    await handler.create_belt(orbit_id)


async def test_signing_failure_leaves_no_new_or_pending_rows(
    handler: BeltHandler,
    seeded_orbit: OrbitFixtureData,
    monkeypatch: pytest.MonkeyPatch,
    clock: Mock,
) -> None:
    data = seeded_orbit
    orbit_id = data.orbit.id
    await PlatformAdminRepository(data.engine).update_organization_limits(
        data.organization.id, OrganizationLimitsUpdate(registered_limits={"belts": 2})
    )
    with monkeypatch.context() as patch:
        patch.setattr(
            S3Client, "get_upload_url", AsyncMock(side_effect=BucketConnectionError())
        )
        with pytest.raises(BucketConnectionError):
            await handler.create_belt(orbit_id)
    outer = (await handler.create_belt(orbit_id)).belt
    inner = (await handler.create_belt(orbit_id, outer.id)).belt
    clock.now.return_value += timedelta(hours=1)
    monkeypatch.setattr(
        S3Client,
        "get_delete_url",
        AsyncMock(side_effect=["first", BucketConnectionError()]),
    )
    with pytest.raises(BucketConnectionError):
        await handler.request_delete_urls(orbit_id, outer.id)
    with pytest.raises(ApplicationError, match="delete URLs"):
        await handler.confirm_delete(orbit_id, outer.id)
    assert await handler.chunk_upload_urls(orbit_id, inner.id, ["part"])


@pytest.mark.parametrize("field", ["region", "access_key", "secret_key"])
async def test_s3_belts_require_local_signing_information(
    handler: BeltHandler, seeded_orbit: OrbitFixtureData, field: str
) -> None:
    data = seeded_orbit
    change = BucketSecretUpdate.model_validate({"id": data.bucket_secret.id, field: ""})
    await BucketSecretRepository(data.engine).update_bucket_secret(
        change, data.organization.id
    )
    with pytest.raises(BucketConnectionError, match="sign"):
        await handler.create_belt(data.orbit.id)


@pytest.mark.parametrize("parent", ["orbit", "organization", "account"])
async def test_parent_deletion_waits_for_confirmed_belt_deletion(
    handler: BeltHandler, seeded_orbit: OrbitFixtureData, clock: Mock, parent: str
) -> None:
    data = seeded_orbit
    orbit_id = data.orbit.id
    org_id = data.organization.id
    orbits = OrbitRepository(data.engine)
    users = UserRepository(data.engine)

    async def delete_parent() -> None:
        if parent == "orbit":
            assert await orbits.delete_orbit(orbit_id, org_id)
        elif parent == "organization":
            assert await users.delete_organization(org_id)
        else:
            await users.delete_user(data.user.id)

    outer = (await handler.create_belt(orbit_id)).belt
    inner = (await handler.create_belt(orbit_id, outer.id)).belt
    with pytest.raises(ApplicationError, match="belt") as refused:
        await delete_parent()
    assert refused.value.status_code == 409

    clock.now.return_value += timedelta(hours=1)
    indexes = await handler.request_delete_urls(orbit_id, outer.id)
    assert {item.belt_id for item in indexes} == {outer.id, inner.id}
    with pytest.raises(ApplicationError, match="belt"):
        await delete_parent()

    await handler.confirm_delete(orbit_id, outer.id)
    await delete_parent()
    assert await orbits.get_orbit_by_id(orbit_id) is None


async def test_orbit_keeps_its_bucket_until_the_last_belt_is_gone(
    handler: BeltHandler, seeded_orbit: OrbitFixtureData, clock: Mock
) -> None:
    data = seeded_orbit
    orbit_id = data.orbit.id
    org_id = data.organization.id
    orbits = OrbitRepository(data.engine)
    other = await BucketSecretRepository(data.engine).create_bucket_secret(
        S3BucketSecretCreate(
            organization_id=org_id,
            endpoint="s3",
            bucket_name="other",
            region="us-east-1",
        )
    )
    change = OrbitUpdate(bucket_secret_id=other.id)
    belt = (await handler.create_belt(orbit_id)).belt
    same = OrbitUpdate(bucket_secret_id=data.bucket_secret.id)
    assert await orbits.update_orbit(orbit_id, org_id, same)
    clock.now.return_value += timedelta(hours=1)
    await handler.request_delete_urls(orbit_id, belt.id)
    with pytest.raises(OrbitError, match="belts"):
        await orbits.update_orbit(orbit_id, org_id, change)
    await handler.confirm_delete(orbit_id, belt.id)
    updated = await orbits.update_orbit(orbit_id, org_id, change)
    assert updated is not None
    assert updated.bucket_secret_id == other.id
