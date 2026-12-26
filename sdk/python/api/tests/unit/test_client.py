import pytest
from respx import MockResponse, MockRouter

from luml_api._client import AsyncLumlClient, LumlClient
from luml_api._exceptions import InternalServerError, NotFoundError, RateLimitError
from luml_api._types import Organization
from tests.conftest import TEST_API_KEY, TEST_BASE_URL


@pytest.mark.httpx2(base_url=TEST_BASE_URL)
def test_client_initialization_with_params(mock_initialization_requests: dict) -> None:
    data = mock_initialization_requests
    organization_id = data["organization"].id
    orbit_id = data["orbit"].id
    collection_oid = data["collection"].id

    client = LumlClient(
        base_url=TEST_BASE_URL,
        api_key=TEST_API_KEY,
        organization=organization_id,
        orbit=orbit_id,
        collection=collection_oid,
    )
    assert client._api_key == TEST_API_KEY
    assert client._base_url == TEST_BASE_URL
    assert client.organization == organization_id
    assert client.orbit == orbit_id
    assert client.collection == collection_oid


@pytest.mark.httpx2(base_url=TEST_BASE_URL)
def test_organization_validation_single_org(mock_initialization_requests: dict) -> None:
    data = mock_initialization_requests
    client = LumlClient(api_key=TEST_API_KEY, base_url=TEST_BASE_URL)
    assert client.organization == data["organization"].id


@pytest.mark.httpx2(base_url=TEST_BASE_URL)
def test_organization_validation_multiple_orgs_no_default(
    httpx2_mock: MockRouter,
) -> None:
    httpx2_mock.get("/v1/users/me/organizations").mock(
        return_value=MockResponse(
            200,
            json=[
                {
                    "id": "0199c455-21ec-7c74-8efe-41470e29bae1",
                    "name": "Org 1",
                    "created_at": "2024-01-01T00:00:00Z",
                },
                {
                    "id": "0199c455-21ec-7c74-8efe-41470e29bae2",
                    "name": "Org 2",
                    "created_at": "2024-01-01T00:00:00Z",
                },
            ],
        )
    )

    client = LumlClient(api_key=TEST_API_KEY, base_url=TEST_BASE_URL)
    assert client.organization is None


def test_async_client_initialization() -> None:
    client = AsyncLumlClient(base_url=TEST_BASE_URL, api_key=TEST_API_KEY)
    assert client._api_key == TEST_API_KEY
    assert client._base_url == TEST_BASE_URL


@pytest.mark.asyncio
@pytest.mark.httpx2(base_url=TEST_BASE_URL)
async def test_async_organization_list(
    async_client_with_mocks: AsyncLumlClient,
) -> None:
    organizations = await async_client_with_mocks.organizations.list()

    assert len(organizations) == 1
    assert organizations[0].id
    assert organizations[0].name


@pytest.mark.httpx2(base_url=TEST_BASE_URL)
def test_error_handling(client_with_mocks: LumlClient, httpx2_mock: MockRouter) -> None:
    organization_id = client_with_mocks.organization
    bucket_id = "b8b26bca-09f6-45bc-8b9f-c5ba3e47d89d"

    httpx2_mock.get(
        f"/v1/organizations/{organization_id}/bucket-secrets/{bucket_id}"
    ).mock(return_value=MockResponse(404, json={"error": "Not found"}))

    with pytest.raises(NotFoundError):
        client_with_mocks.bucket_secrets.get(bucket_id)


@pytest.mark.httpx2(base_url=TEST_BASE_URL)
def test_client_retries_an_unavailable_platform_twice_by_default(
    httpx2_mock: MockRouter,
    sample_organization: Organization,
    retry_waits: list[float],
) -> None:
    route = httpx2_mock.get("/v1/users/me/organizations").mock(
        side_effect=[
            MockResponse(503),
            MockResponse(503),
            MockResponse(200, json=[sample_organization.model_dump()]),
        ]
    )
    httpx2_mock.get(f"/v1/organizations/{sample_organization.id}/orbits").mock(
        return_value=MockResponse(200, json=[])
    )

    with LumlClient(api_key=TEST_API_KEY, base_url=TEST_BASE_URL) as client:
        assert client.organization == sample_organization.id

    assert route.call_count == 3
    assert len(retry_waits) == 2


@pytest.mark.httpx2(base_url=TEST_BASE_URL)
def test_client_retries_as_often_as_max_retries_allows(
    httpx2_mock: MockRouter, retry_waits: list[float]
) -> None:
    route = httpx2_mock.get("/v1/users/me/organizations").mock(
        return_value=MockResponse(503)
    )

    with pytest.raises(InternalServerError):
        LumlClient(api_key=TEST_API_KEY, base_url=TEST_BASE_URL, max_retries=1)

    assert route.call_count == 2
    assert len(retry_waits) == 1


@pytest.mark.asyncio
@pytest.mark.httpx2(base_url=TEST_BASE_URL)
async def test_async_client_takes_max_retries(
    httpx2_mock: MockRouter, retry_waits: list[float]
) -> None:
    route = httpx2_mock.get("/v1/users/me/organizations").mock(
        return_value=MockResponse(429, headers={"Retry-After": "1"})
    )

    async with AsyncLumlClient(
        api_key=TEST_API_KEY, base_url=TEST_BASE_URL, max_retries=0
    ) as client:
        with pytest.raises(RateLimitError):
            await client.organizations.list()

    assert route.call_count == 1
    assert retry_waits == []


@pytest.mark.parametrize(
    "resource_name",
    [
        "organizations",
        "orbits",
        "collections",
        "bucket_secrets",
        "artifacts",
        "tracks",
        "satellites",
        "live_sessions",
    ],
)
@pytest.mark.httpx2(base_url=TEST_BASE_URL)
def test_all_resources_accessible(
    resource_name: str, mock_initialization_requests: dict
) -> None:
    sync_client = LumlClient(api_key=TEST_API_KEY, base_url=TEST_BASE_URL)
    assert hasattr(sync_client, resource_name)

    async_client = AsyncLumlClient(api_key=TEST_API_KEY, base_url=TEST_BASE_URL)
    assert hasattr(async_client, resource_name)
