from datetime import datetime

import pytest
from luml.infra.exceptions import ApplicationError
from luml.schemas.belts import (
    MAX_CHUNKS_PER_CALL,
    Belt,
    BeltKind,
    belt_location,
    check_chunk_names,
)

from tests.support.ids import ARTIFACT_ID, ORBIT_ID, ORGANIZATION_ID

BELT_ID = ARTIFACT_ID


def _belt(location: str) -> Belt:
    return Belt(
        id=BELT_ID,
        orbit_id=ORBIT_ID,
        parent_id=None,
        kind=BeltKind.UNCHARTED,
        bucket_location=location,
        locked_at=None,
        deleting_at=None,
        created_at=datetime.now(),
    )


def test_belt_folder_lies_under_the_organization_and_the_orbit() -> None:
    location = belt_location(ORGANIZATION_ID, ORBIT_ID, BELT_ID)

    assert location == (
        f"organization-{ORGANIZATION_ID}/orbit-{ORBIT_ID}/belt-{BELT_ID}"
    )


def test_belt_folder_of_an_inner_belt_lies_inside_the_outer_belt() -> None:
    outer = belt_location(ORGANIZATION_ID, ORBIT_ID, BELT_ID)

    inner = belt_location(ORGANIZATION_ID, ORBIT_ID, ORBIT_ID, outer)

    assert inner == f"{outer}/belt-{ORBIT_ID}"


def test_index_and_chunks_lie_inside_the_belt_folder() -> None:
    belt = _belt(belt_location(ORGANIZATION_ID, ORBIT_ID, BELT_ID))

    assert belt.index_location == f"{belt.bucket_location}/index"
    assert belt.chunk_location("part-1") == f"{belt.bucket_location}/chunks/part-1"


def test_nested_folders_must_leave_room_for_a_chunk() -> None:
    parent = "a" * 1000
    with pytest.raises(ApplicationError, match="deep"):
        belt_location(ORGANIZATION_ID, ORBIT_ID, BELT_ID, parent)


def test_chunk_name_must_fit_the_remaining_object_key() -> None:
    belt = _belt("a" * 1000)
    assert len(belt.chunk_location("x" * 16)) == 1024
    with pytest.raises(ApplicationError, match="long"):
        belt.chunk_location("x" * 17)


@pytest.mark.parametrize(
    "name",
    ["part-1", "0", "telemetry.2026-12-15.ndjson", "a_b-c.d", "x" * 255],
)
def test_check_chunk_names_accepts_a_name_the_client_chose(name: str) -> None:
    check_chunk_names([name])


@pytest.mark.parametrize(
    "name",
    [
        "../index",
        "chunks/../../index",
        "folder/part-1",
        "part\\..\\index",
        "%2e%2e%2findex",
        "part?key",
        "part#key",
        "/part-1",
        "..",
        ".hidden",
        "-part",
        "part 1",
        "part\n1",
        "",
        "x" * 256,
    ],
)
def test_check_chunk_names_refuses_a_name_that_could_leave_the_belt(
    name: str,
) -> None:
    with pytest.raises(ApplicationError) as refused:
        check_chunk_names([name])

    assert refused.value.status_code == 400


def test_check_chunk_names_refuses_an_empty_batch() -> None:
    with pytest.raises(ApplicationError, match="at least one chunk"):
        check_chunk_names([])


def test_check_chunk_names_refuses_a_string_instead_of_a_batch() -> None:
    with pytest.raises(ApplicationError):
        check_chunk_names("part")


def test_check_chunk_names_refuses_a_repeated_name() -> None:
    with pytest.raises(ApplicationError, match="once"):
        check_chunk_names(["part-1", "part-2", "part-1"])


def test_check_chunk_names_refuses_more_names_than_one_call_takes() -> None:
    names = [f"part-{number}" for number in range(MAX_CHUNKS_PER_CALL + 1)]

    with pytest.raises(ApplicationError, match=str(MAX_CHUNKS_PER_CALL)):
        check_chunk_names(names)

    check_chunk_names(names[:-1])
