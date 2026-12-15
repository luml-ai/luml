from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import cast
from unittest.mock import AsyncMock
from uuid import UUID

import pytest
from luml.handlers.belts import UPLOAD_URL_EXPIRY, BeltHandler
from luml.infra.exceptions import ApplicationError, BucketConnectionError
from luml.models import BeltOrm
from luml.schemas.belts import MAX_CHUNKS_PER_CALL, Belt, BeltKind, belt_location

from tests.support.ids import ORBIT_ID, ORGANIZATION_ID
from tests.support.mocks import CollaboratorMocks, mock_collaborators

BELT_ID = UUID("0199c337-0a20-7a3b-8c1d-2e3f4a5b6c7d")
INNER_BELT_ID = UUID("0199c337-0a21-7a3b-8c1d-2e3f4a5b6c7e")


@pytest.fixture
def mocks() -> CollaboratorMocks[BeltHandler]:
    return mock_collaborators(BeltHandler())


@pytest.fixture
def storage(
    mocks: CollaboratorMocks[BeltHandler], monkeypatch: pytest.MonkeyPatch
) -> AsyncMock:
    storage = AsyncMock()
    storage.get_upload_url.return_value = "https://bucket/upload"
    storage.get_download_url.return_value = "https://bucket/download"
    storage.get_delete_url.return_value = "https://bucket/delete"
    monkeypatch.setattr(mocks.handler, "_storage", AsyncMock(return_value=storage))
    return storage


def _belt(
    belt_id: UUID = BELT_ID,
    *,
    parent: Belt | None = None,
    locked: bool = False,
    deleting: bool = False,
) -> Belt:
    now = datetime.now(UTC)
    return Belt(
        id=belt_id,
        orbit_id=ORBIT_ID,
        parent_id=parent.id if parent else None,
        kind=BeltKind.UNCHARTED,
        bucket_location=belt_location(
            ORGANIZATION_ID,
            ORBIT_ID,
            belt_id,
            parent.bucket_location if parent else None,
        ),
        locked_at=now if locked else None,
        deleting_at=now if deleting else None,
        created_at=now - timedelta(hours=1),
    )


class TestBeltCreation:
    async def test_create_belt_signs_a_short_lived_url_for_the_index(
        self, mocks: CollaboratorMocks[BeltHandler], storage: AsyncMock
    ) -> None:
        belt = _belt()
        mocks.repository.create_belt.return_value = BeltOrm(**belt.model_dump())

        created = await mocks.handler.create_belt(ORBIT_ID)

        assert created.belt.id == belt.id
        assert created.index_url == "https://bucket/upload"
        storage.get_upload_url.assert_awaited_once_with(
            belt.index_location, UPLOAD_URL_EXPIRY
        )

    async def test_create_belt_inside_another_belt_passes_the_outer_belt_on(
        self, mocks: CollaboratorMocks[BeltHandler], storage: AsyncMock
    ) -> None:
        outer = _belt()
        inner = _belt(INNER_BELT_ID, parent=outer)
        mocks.repository.create_belt.return_value = BeltOrm(**inner.model_dump())

        created = await mocks.handler.create_belt(ORBIT_ID, outer.id)

        assert created.belt.bucket_location.startswith(f"{outer.bucket_location}/")
        mocks.repository.create_belt.assert_awaited_once_with(
            mocks.session, ORBIT_ID, outer.id, kind=BeltKind.UNCHARTED
        )

    async def test_unsupported_kind_does_not_create_a_belt(
        self, mocks: CollaboratorMocks[BeltHandler]
    ) -> None:
        with pytest.raises(ApplicationError, match="kind"):
            await mocks.handler.create_belt(ORBIT_ID, kind=cast(BeltKind, "unknown"))
        mocks.repository.create_belt.assert_not_awaited()

    async def test_create_belt_keeps_no_row_when_the_index_url_cannot_be_signed(
        self, mocks: CollaboratorMocks[BeltHandler], storage: AsyncMock
    ) -> None:
        belt = _belt()
        mocks.repository.create_belt.return_value = BeltOrm(**belt.model_dump())
        storage.get_upload_url.side_effect = BucketConnectionError("no bucket")

        with pytest.raises(BucketConnectionError) as error:
            await mocks.handler.create_belt(ORBIT_ID)

        assert mocks.transaction_errors == [error.value]


class TestBeltChunkURLs:
    async def test_upload_urls_point_at_the_chunks_folder_and_expire_soon(
        self, mocks: CollaboratorMocks[BeltHandler], storage: AsyncMock
    ) -> None:
        belt = _belt()
        mocks.repository.get_belt.return_value = belt

        urls = await mocks.handler.chunk_upload_urls(
            ORBIT_ID, belt.id, ["part-1", "part-2"]
        )

        assert [url.name for url in urls] == ["part-1", "part-2"]
        assert [url.url for url in urls] == ["https://bucket/upload"] * 2
        assert [call.args for call in storage.get_upload_url.await_args_list] == [
            (belt.chunk_location("part-1"), UPLOAD_URL_EXPIRY),
            (belt.chunk_location("part-2"), UPLOAD_URL_EXPIRY),
        ]

    async def test_upload_urls_are_refused_for_a_locked_belt(
        self, mocks: CollaboratorMocks[BeltHandler], storage: AsyncMock
    ) -> None:
        mocks.repository.get_belt.return_value = _belt(locked=True)

        with pytest.raises(ApplicationError, match="locked") as refused:
            await mocks.handler.chunk_upload_urls(ORBIT_ID, BELT_ID, ["part-1"])

        assert refused.value.status_code == 409
        storage.get_upload_url.assert_not_awaited()

    async def test_upload_urls_are_refused_for_a_belt_being_deleted(
        self, mocks: CollaboratorMocks[BeltHandler], storage: AsyncMock
    ) -> None:
        mocks.repository.get_belt.return_value = _belt(deleting=True)

        with pytest.raises(ApplicationError, match="deleted") as refused:
            await mocks.handler.chunk_upload_urls(ORBIT_ID, BELT_ID, ["part-1"])

        assert refused.value.status_code == 409
        storage.get_upload_url.assert_not_awaited()

    async def test_a_name_that_could_leave_the_belt_reaches_no_belt(
        self, mocks: CollaboratorMocks[BeltHandler], storage: AsyncMock
    ) -> None:
        with pytest.raises(ApplicationError):
            await mocks.handler.chunk_upload_urls(ORBIT_ID, BELT_ID, ["../index"])
        with pytest.raises(ApplicationError):
            await mocks.handler.chunk_download_urls(ORBIT_ID, BELT_ID, ["../index"])

        mocks.repository.get_belt.assert_not_awaited()
        storage.get_upload_url.assert_not_awaited()
        storage.get_download_url.assert_not_awaited()

    async def test_only_the_validated_names_are_signed(
        self, mocks: CollaboratorMocks[BeltHandler], storage: AsyncMock
    ) -> None:
        names = ["part"]

        async def change_names(*args: object, **kwargs: object) -> Belt:
            names[0] = "../index"
            return _belt()

        mocks.repository.get_belt.side_effect = change_names
        urls = await mocks.handler.chunk_upload_urls(ORBIT_ID, BELT_ID, names)

        assert [item.name for item in urls] == ["part"]
        storage.get_upload_url.assert_awaited_once_with(
            _belt().chunk_location("part"), UPLOAD_URL_EXPIRY
        )

    async def test_download_urls_are_signed_for_a_locked_belt(
        self, mocks: CollaboratorMocks[BeltHandler], storage: AsyncMock
    ) -> None:
        belt = _belt(locked=True)
        mocks.repository.get_belt.return_value = belt

        urls = await mocks.handler.chunk_download_urls(ORBIT_ID, belt.id, ["part-1"])

        assert [(url.name, url.url) for url in urls] == [
            ("part-1", "https://bucket/download")
        ]
        storage.get_download_url.assert_awaited_once_with(belt.chunk_location("part-1"))


class TestCountedChunkURLs:
    @pytest.mark.parametrize("count", [0, -1, True, 1.5, "1", MAX_CHUNKS_PER_CALL + 1])
    async def test_invalid_upload_count_reserves_nothing(
        self, mocks: CollaboratorMocks[BeltHandler], count: object
    ) -> None:
        with pytest.raises(ApplicationError):
            await mocks.handler.counted_chunk_upload_urls(
                ORBIT_ID, BELT_ID, cast(int, count)
            )
        mocks.repository.allocate_chunk_numbers.assert_not_awaited()

    @pytest.mark.parametrize(
        "numbers",
        [
            [],
            [0, -1],
            [True],
            [1.5],
            ["../index"],
            [1, 1],
            b"0",
            range(MAX_CHUNKS_PER_CALL + 1),
            range(2**63),
        ],
    )
    async def test_invalid_download_numbers_are_not_signed(
        self, mocks: CollaboratorMocks[BeltHandler], numbers: object
    ) -> None:
        with pytest.raises(ApplicationError):
            await mocks.handler.counted_chunk_download_urls(
                ORBIT_ID, BELT_ID, cast(Sequence[int], numbers)
            )
        mocks.repository.get_belt.assert_not_awaited()

    async def test_downloads_keep_the_requested_order_across_awaits(
        self, mocks: CollaboratorMocks[BeltHandler], storage: AsyncMock
    ) -> None:
        numbers = [10, 0, 2]
        belt = _belt()
        belt.kind = BeltKind.COUNTED
        belt.highest_chunk_number = 10

        async def change_numbers(*args: object, **kwargs: object) -> Belt:
            numbers[0] = 11
            return belt

        mocks.repository.get_belt.side_effect = change_numbers
        downloads = await mocks.handler.counted_chunk_download_urls(
            ORBIT_ID, BELT_ID, numbers
        )
        assert [item.number for item in downloads] == [10, 0, 2]
        assert [call.args[0] for call in storage.get_download_url.await_args_list] == [
            f"{belt.bucket_location}/chunks/{number:019d}" for number in (10, 0, 2)
        ]


class TestChartedChunks:
    @pytest.mark.parametrize("names", [[], ["a", "a"], ["../index"], "part"])
    async def test_invalid_names_cannot_be_registered_or_read(
        self, mocks: CollaboratorMocks[BeltHandler], names: Sequence[str]
    ) -> None:
        with pytest.raises(ApplicationError):
            await mocks.handler.charted_chunk_upload_urls(ORBIT_ID, BELT_ID, names)
        with pytest.raises(ApplicationError):
            await mocks.handler.charted_chunk_download_urls(ORBIT_ID, BELT_ID, names)
        mocks.repository.register_charted_chunks.assert_not_awaited()
        mocks.repository.get_charted_chunks.assert_not_awaited()

    async def test_truthy_string_cannot_authorize_takeover(
        self, mocks: CollaboratorMocks[BeltHandler]
    ) -> None:
        with pytest.raises(ApplicationError):
            await mocks.handler.charted_chunk_upload_urls(
                ORBIT_ID, BELT_ID, ["part"], take_over=cast(bool, "false")
            )
        mocks.repository.register_charted_chunks.assert_not_awaited()

    @pytest.mark.parametrize(
        ("size", "checksum"),
        [
            (-1, "x"),
            (2**63, "x"),
            (True, "x"),
            (1.5, "x"),
            (1, None),
            (1, ""),
            (1, "   "),
            (1, "abc\x00"),
            (1, "x" * 256),
        ],
    )
    async def test_invalid_confirmation_does_not_change_the_chunk(
        self, mocks: CollaboratorMocks[BeltHandler], size: object, checksum: object
    ) -> None:
        with pytest.raises(ApplicationError):
            await mocks.handler.confirm_charted_chunk(
                ORBIT_ID,
                BELT_ID,
                "part",
                size=cast(int, size),
                checksum=cast(str, checksum),
            )
        mocks.repository.confirm_charted_chunk.assert_not_awaited()


class TestBeltLocking:
    @pytest.mark.parametrize("locked", [True, False])
    async def test_locking_and_unlocking_a_belt(
        self, mocks: CollaboratorMocks[BeltHandler], locked: bool
    ) -> None:
        belt = _belt(locked=locked)
        mocks.repository.set_locked.return_value = belt

        changed = (
            await mocks.handler.lock_belt(ORBIT_ID, belt.id)
            if locked
            else await mocks.handler.unlock_belt(ORBIT_ID, belt.id)
        )

        assert changed == belt
        mocks.repository.set_locked.assert_awaited_once_with(
            ORBIT_ID, belt.id, locked=locked
        )


class TestBeltDeletion:
    async def test_recent_child_prevents_signing_any_delete_url(
        self, mocks: CollaboratorMocks[BeltHandler], storage: AsyncMock
    ) -> None:
        outer = _belt()
        inner = _belt(INNER_BELT_ID, parent=outer)
        mocks.repository.create_belt.return_value = BeltOrm(**inner.model_dump())
        created = await mocks.handler.create_belt(ORBIT_ID, outer.id)
        mocks.repository.request_deletion.return_value = [outer, created.belt]

        with pytest.raises(ApplicationError, match="index"):
            await mocks.handler.request_delete_urls(ORBIT_ID, outer.id)

        storage.get_delete_url.assert_not_awaited()

    async def test_delete_urls_cover_the_index_of_every_belt_inside(
        self, mocks: CollaboratorMocks[BeltHandler], storage: AsyncMock
    ) -> None:
        outer = _belt(deleting=True)
        inner = _belt(INNER_BELT_ID, parent=outer, deleting=True)
        mocks.repository.request_deletion.return_value = [outer, inner]

        urls = await mocks.handler.request_delete_urls(ORBIT_ID, outer.id)

        assert [url.belt_id for url in urls] == [outer.id, inner.id]
        assert [call.args for call in storage.get_delete_url.await_args_list] == [
            (outer.index_location,),
            (inner.index_location,),
        ]

    async def test_confirming_a_requested_deletion_drops_the_row(
        self, mocks: CollaboratorMocks[BeltHandler]
    ) -> None:
        await mocks.handler.confirm_delete(ORBIT_ID, BELT_ID)

        mocks.repository.delete_belt.assert_awaited_once_with(ORBIT_ID, BELT_ID)
