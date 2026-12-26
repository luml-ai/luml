import io
from collections.abc import AsyncIterator, Callable, Iterable, Iterator
from typing import Any

import httpx2
import pytest
from respx import MockResponse, MockRouter

from luml_api import (
    APIConnectionError,
    APIStatusError,
    InternalServerError,
    RateLimitError,
)
from luml_api._base_client import AsyncBaseClient, SyncBaseClient
from tests.conftest import TEST_BASE_URL

PATH = "/v1/users/me/organizations"
WRITES = ["POST", "PATCH", "PUT", "DELETE"]


def rate_limited(retry_after: str | None = None) -> MockResponse:
    headers = {} if retry_after is None else {"Retry-After": retry_after}
    return MockResponse(429, headers=headers, json={"detail": "Too many requests"})


def chunks() -> Iterator[bytes]:
    yield b"model "
    yield b"weights"


async def async_chunks() -> AsyncIterator[bytes]:
    yield b"model "
    yield b"weights"


@pytest.mark.httpx2(base_url=TEST_BASE_URL)
class TestBaseClient:
    @pytest.mark.parametrize("method", ["GET", *WRITES])
    def test_rate_limited_request_is_sent_again_after_retry_after(
        self, method: str, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        route = httpx2_mock.request(method, PATH).mock(
            side_effect=[rate_limited("30"), MockResponse(200, json={"id": "1"})]
        )

        with SyncBaseClient(TEST_BASE_URL) as client:
            assert client.request(method, PATH) == {"id": "1"}

        assert route.call_count == 2
        assert retry_waits == [30.0]

    @pytest.mark.parametrize("retry_after", ["0", "1", "60"])
    def test_retry_after_of_up_to_a_minute_is_waited_for(
        self, retry_after: str, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        httpx2_mock.post(PATH).mock(
            side_effect=[rate_limited(retry_after), MockResponse(204)]
        )

        with SyncBaseClient(TEST_BASE_URL) as client:
            assert client.post(PATH) is None

        assert retry_waits == [float(retry_after)]

    @pytest.mark.parametrize("retry_after", ["61", "1800"])
    def test_longer_retry_after_raises_rate_limit_error_at_once(
        self, retry_after: str, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        route = httpx2_mock.post(PATH).mock(return_value=rate_limited(retry_after))

        with (
            SyncBaseClient(TEST_BASE_URL) as client,
            pytest.raises(APIStatusError) as error,
        ):
            client.post(PATH)

        assert isinstance(error.value, RateLimitError)
        assert error.value.status_code == 429
        assert error.value.response.headers["Retry-After"] == retry_after
        assert route.call_count == 1
        assert retry_waits == []

    def test_rate_limit_error_is_raised_when_retries_run_out(
        self, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        route = httpx2_mock.get(PATH).mock(return_value=rate_limited("1"))

        with (
            SyncBaseClient(TEST_BASE_URL) as client,
            pytest.raises(RateLimitError) as error,
        ):
            client.get(PATH)

        assert error.value.body == {"detail": "Too many requests"}
        assert route.call_count == 3
        assert retry_waits == [1.0, 1.0]

    def test_platform_unavailable_once_retries_a_get_and_not_a_post(
        self, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        get = httpx2_mock.get(PATH).mock(
            side_effect=[MockResponse(503), MockResponse(200, json=[])]
        )
        post = httpx2_mock.post(PATH).mock(
            side_effect=[MockResponse(503), MockResponse(201, json={"id": "1"})]
        )

        with SyncBaseClient(TEST_BASE_URL) as client:
            assert client.get(PATH) == []
            with pytest.raises(InternalServerError):
                client.post(PATH)

        assert get.call_count == 2
        assert post.call_count == 1
        assert len(retry_waits) == 1

    @pytest.mark.parametrize("status", [502, 503])
    def test_bad_gateway_or_unavailable_get_is_sent_again(
        self, status: int, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        route = httpx2_mock.get(PATH).mock(
            side_effect=[MockResponse(status), MockResponse(200, json=[])]
        )

        with SyncBaseClient(TEST_BASE_URL) as client:
            assert client.get(PATH) == []

        assert route.call_count == 2
        assert len(retry_waits) == 1

    @pytest.mark.parametrize("status", [502, 503])
    @pytest.mark.parametrize("method", WRITES)
    def test_bad_gateway_or_unavailable_write_raises_at_once(
        self,
        method: str,
        status: int,
        httpx2_mock: MockRouter,
        retry_waits: list[float],
    ) -> None:
        route = httpx2_mock.request(method, PATH).mock(
            return_value=MockResponse(status)
        )

        with (
            SyncBaseClient(TEST_BASE_URL) as client,
            pytest.raises(InternalServerError),
        ):
            client.request(method, PATH)

        assert route.call_count == 1
        assert retry_waits == []

    @pytest.mark.parametrize("status", [400, 401, 403, 404, 409, 422, 500, 504])
    def test_other_errors_are_raised_at_once(
        self, status: int, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        route = httpx2_mock.get(PATH).mock(return_value=MockResponse(status))

        with (
            SyncBaseClient(TEST_BASE_URL) as client,
            pytest.raises(APIStatusError) as error,
        ):
            client.get(PATH)

        assert error.value.status_code == status
        assert route.call_count == 1
        assert retry_waits == []

    def test_unavailable_get_waits_for_its_retry_after(
        self, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        httpx2_mock.get(PATH).mock(
            side_effect=[
                MockResponse(503, headers={"Retry-After": "5"}),
                MockResponse(200, json=[]),
            ]
        )

        with SyncBaseClient(TEST_BASE_URL) as client:
            assert client.get(PATH) == []

        assert retry_waits == [5.0]

    def test_unavailable_get_with_a_longer_retry_after_raises_at_once(
        self, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        route = httpx2_mock.get(PATH).mock(
            return_value=MockResponse(503, headers={"Retry-After": "120"})
        )

        with (
            SyncBaseClient(TEST_BASE_URL) as client,
            pytest.raises(InternalServerError),
        ):
            client.get(PATH)

        assert route.call_count == 1
        assert retry_waits == []

    def test_failed_connection_of_a_get_is_retried(
        self, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        route = httpx2_mock.get(PATH).mock(
            side_effect=[httpx2.ConnectError("refused"), MockResponse(200, json=[])]
        )

        with SyncBaseClient(TEST_BASE_URL) as client:
            assert client.get(PATH) == []

        assert route.call_count == 2
        assert len(retry_waits) == 1

    @pytest.mark.parametrize("method", WRITES)
    def test_failed_connection_of_a_write_raises_at_once(
        self, method: str, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        route = httpx2_mock.request(method, PATH).mock(
            side_effect=httpx2.ConnectError("refused")
        )

        with (
            SyncBaseClient(TEST_BASE_URL) as client,
            pytest.raises(APIConnectionError),
        ):
            client.request(method, PATH)

        assert route.call_count == 1
        assert retry_waits == []

    def test_connection_error_is_raised_when_retries_run_out(
        self, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        route = httpx2_mock.get(PATH).mock(side_effect=httpx2.ConnectError("refused"))

        with (
            SyncBaseClient(TEST_BASE_URL) as client,
            pytest.raises(APIConnectionError) as error,
        ):
            client.get(PATH)

        assert isinstance(error.value, httpx2.ConnectError)
        assert str(error.value) == "refused"
        assert route.call_count == 3
        assert len(retry_waits) == 2

    @pytest.mark.parametrize(
        "timeout",
        [
            httpx2.ConnectTimeout("timed out"),
            httpx2.ReadTimeout("timed out"),
            httpx2.PoolTimeout("timed out"),
        ],
    )
    def test_timeout_is_not_retried(
        self,
        timeout: httpx2.TimeoutException,
        httpx2_mock: MockRouter,
        retry_waits: list[float],
    ) -> None:
        route = httpx2_mock.get(PATH).mock(side_effect=timeout)

        with (
            SyncBaseClient(TEST_BASE_URL) as client,
            pytest.raises(APIConnectionError),
        ):
            client.get(PATH)

        assert route.call_count == 1
        assert retry_waits == []

    @pytest.mark.parametrize(("method", "status"), [("GET", 503), ("POST", 429)])
    def test_wait_without_retry_after_grows_from_half_a_second_to_eight_seconds(
        self,
        method: str,
        status: int,
        httpx2_mock: MockRouter,
        retry_waits: list[float],
    ) -> None:
        route = httpx2_mock.request(method, PATH).mock(
            return_value=MockResponse(status)
        )

        with (
            SyncBaseClient(TEST_BASE_URL, max_retries=6) as client,
            pytest.raises(APIStatusError),
        ):
            client.request(method, PATH)

        longest = [0.5, 1.0, 2.0, 4.0, 8.0, 8.0]
        assert route.call_count == 7
        assert all(
            delay / 2 < wait <= delay
            for wait, delay in zip(retry_waits, longest, strict=True)
        )
        assert retry_waits != longest

    def test_wait_stays_at_eight_seconds_after_more_than_a_thousand_retries(
        self, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        route = httpx2_mock.get(PATH).mock(return_value=MockResponse(503))

        with (
            SyncBaseClient(TEST_BASE_URL, max_retries=1100) as client,
            pytest.raises(InternalServerError),
        ):
            client.get(PATH)

        assert route.call_count == 1101
        assert len(retry_waits) == 1100
        assert all(6.0 < wait <= 8.0 for wait in retry_waits[4:])

    @pytest.mark.parametrize("retry_after", ["soon", "-5", ""])
    def test_unreadable_retry_after_waits_as_without_one(
        self, retry_after: str, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        httpx2_mock.post(PATH).mock(
            side_effect=[rate_limited(retry_after), MockResponse(204)]
        )

        with SyncBaseClient(TEST_BASE_URL) as client:
            assert client.post(PATH) is None

        assert len(retry_waits) == 1
        assert 0.25 < retry_waits[0] <= 0.5

    def test_max_retries_sets_how_many_times_a_request_is_sent_again(
        self, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        route = httpx2_mock.get(PATH).mock(return_value=MockResponse(503))

        with (
            SyncBaseClient(TEST_BASE_URL, max_retries=4) as client,
            pytest.raises(InternalServerError),
        ):
            client.get(PATH)

        assert route.call_count == 5
        assert len(retry_waits) == 4

    def test_zero_max_retries_turns_retries_off(
        self, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        limited = httpx2_mock.post(PATH).mock(return_value=rate_limited("1"))
        unavailable = httpx2_mock.get(PATH).mock(
            side_effect=[MockResponse(503), httpx2.ConnectError("refused")]
        )

        with SyncBaseClient(TEST_BASE_URL, max_retries=0) as client:
            with pytest.raises(RateLimitError):
                client.post(PATH)
            with pytest.raises(InternalServerError):
                client.get(PATH)
            with pytest.raises(APIConnectionError):
                client.get(PATH)

        assert limited.call_count == 1
        assert unavailable.call_count == 2
        assert retry_waits == []

    @pytest.mark.parametrize(("method", "status"), [("GET", 503), ("POST", 429)])
    @pytest.mark.parametrize(
        "stream",
        [
            chunks,
            lambda: iter([b"model ", b"weights"]),
            lambda: io.BytesIO(b"model weights"),
        ],
        ids=["generator", "iterator", "file"],
    )
    def test_request_with_a_streamed_body_is_not_sent_again(
        self,
        stream: Callable[[], Iterable[bytes]],
        method: str,
        status: int,
        httpx2_mock: MockRouter,
        retry_waits: list[float],
    ) -> None:
        route = httpx2_mock.request(method, PATH).mock(
            side_effect=[MockResponse(status), MockResponse(200, json={"id": "1"})]
        )

        with (
            SyncBaseClient(TEST_BASE_URL) as client,
            pytest.raises(APIStatusError) as error,
        ):
            client.request(method, PATH, content=stream())

        assert error.value.status_code == status
        assert route.call_count == 1
        assert route.calls.last.request.content == b"model weights"
        assert retry_waits == []

    @pytest.mark.parametrize(
        "body",
        [
            {"content": b"weights"},
            {"content": "weights"},
            {"json": {"name": "weights"}},
            {"data": {"name": "weights"}},
            {"files": {"file": io.BytesIO(b"weights")}},
        ],
        ids=["bytes", "str", "json", "form", "files"],
    )
    def test_request_with_a_body_in_memory_is_sent_again_with_its_body(
        self, body: dict[str, Any], httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        route = httpx2_mock.post(PATH).mock(
            side_effect=[rate_limited("1"), MockResponse(200, json={"id": "1"})]
        )

        with SyncBaseClient(TEST_BASE_URL) as client:
            assert client.post(PATH, **body) == {"id": "1"}

        assert route.call_count == 2
        assert all(b"weights" in call.request.content for call in route.calls)
        assert retry_waits == [1.0]

    async def test_async_rate_limited_request_is_sent_again_after_retry_after(
        self, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        route = httpx2_mock.post(PATH).mock(
            side_effect=[rate_limited("30"), MockResponse(200, json={"id": "1"})]
        )

        async with AsyncBaseClient(TEST_BASE_URL) as client:
            assert await client.post(PATH) == {"id": "1"}

        assert route.call_count == 2
        assert retry_waits == [30.0]

    async def test_async_longer_retry_after_raises_rate_limit_error_at_once(
        self, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        route = httpx2_mock.get(PATH).mock(return_value=rate_limited("1800"))

        async with AsyncBaseClient(TEST_BASE_URL) as client:
            with pytest.raises(APIStatusError) as error:
                await client.get(PATH)

        assert isinstance(error.value, RateLimitError)
        assert route.call_count == 1
        assert retry_waits == []

    async def test_async_rate_limit_error_is_raised_when_retries_run_out(
        self, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        route = httpx2_mock.delete(PATH).mock(return_value=rate_limited("1"))

        async with AsyncBaseClient(TEST_BASE_URL, max_retries=1) as client:
            with pytest.raises(RateLimitError):
                await client.delete(PATH)

        assert route.call_count == 2
        assert retry_waits == [1.0]

    async def test_async_platform_unavailable_once_retries_a_get_and_not_a_post(
        self, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        get = httpx2_mock.get(PATH).mock(
            side_effect=[MockResponse(503), MockResponse(200, json=[])]
        )
        post = httpx2_mock.post(PATH).mock(
            side_effect=[MockResponse(503), MockResponse(201, json={"id": "1"})]
        )

        async with AsyncBaseClient(TEST_BASE_URL) as client:
            assert await client.get(PATH) == []
            with pytest.raises(InternalServerError):
                await client.post(PATH)

        assert get.call_count == 2
        assert post.call_count == 1
        assert len(retry_waits) == 1

    async def test_async_failed_connection_retries_a_get_and_not_a_post(
        self, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        get = httpx2_mock.get(PATH).mock(
            side_effect=[httpx2.ConnectError("refused"), MockResponse(200, json=[])]
        )
        post = httpx2_mock.post(PATH).mock(side_effect=httpx2.ConnectError("refused"))

        async with AsyncBaseClient(TEST_BASE_URL) as client:
            assert await client.get(PATH) == []
            with pytest.raises(APIConnectionError):
                await client.post(PATH)

        assert get.call_count == 2
        assert post.call_count == 1
        assert len(retry_waits) == 1

    @pytest.mark.parametrize(("method", "status"), [("GET", 503), ("POST", 429)])
    async def test_async_request_with_a_streamed_body_is_not_sent_again(
        self,
        method: str,
        status: int,
        httpx2_mock: MockRouter,
        retry_waits: list[float],
    ) -> None:
        route = httpx2_mock.request(method, PATH).mock(
            side_effect=[MockResponse(status), MockResponse(200, json={"id": "1"})]
        )

        async with AsyncBaseClient(TEST_BASE_URL) as client:
            with pytest.raises(APIStatusError) as error:
                await client.request(method, PATH, content=async_chunks())

        assert error.value.status_code == status
        assert route.call_count == 1
        assert route.calls.last.request.content == b"model weights"
        assert retry_waits == []

    async def test_async_request_with_a_body_in_memory_is_sent_again_with_its_body(
        self, httpx2_mock: MockRouter, retry_waits: list[float]
    ) -> None:
        route = httpx2_mock.post(PATH).mock(
            side_effect=[rate_limited("1"), MockResponse(200, json={"id": "1"})]
        )

        async with AsyncBaseClient(TEST_BASE_URL) as client:
            assert await client.post(PATH, content=b"weights") == {"id": "1"}

        assert route.call_count == 2
        assert all(call.request.content == b"weights" for call in route.calls)
        assert retry_waits == [1.0]
