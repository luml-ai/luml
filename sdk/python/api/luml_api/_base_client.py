import asyncio
import random
import time
from abc import ABC, abstractmethod
from collections.abc import Mapping
from types import TracebackType
from typing import Any, Self

import httpx2
from httpx2 import URL

from luml_api._exceptions import (
    APIStatusError,
    AuthenticationError,
    BadRequestError,
    ConflictError,
    InternalServerError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    UnprocessableEntityError,
)
from luml_api._http_compat import compatible_http_errors


class BaseClient(ABC):
    _longest_retry_after = 60.0
    _first_retry_delay = 0.5
    _retry_delay_doublings = 4

    def __init__(
        self,
        base_url: str | URL,
        timeout: float = 30.0,
        max_retries: int = 2,
    ) -> None:
        self._base_url: URL = URL(base_url) if isinstance(base_url, str) else base_url
        self._timeout: float = timeout
        self._max_retries = max_retries

    @property
    def base_url(self) -> URL:
        return self._base_url

    @base_url.setter
    def base_url(self, url: URL) -> None:
        self._base_url = url

    @property
    def timeout(self) -> float:
        return self._timeout

    @timeout.setter
    def timeout(self, timeout: float) -> None:
        self._timeout = timeout

    @property
    def auth_headers(self) -> dict[str, str]:
        return {}

    @property
    def default_headers(self) -> dict[str, str]:
        return {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "luml-sdk/0.1.0",
            **self.auth_headers,
        }

    @staticmethod
    def _make_status_error(
        err_msg: str,
        *,
        body: object,
        response: httpx2.Response,
    ) -> APIStatusError:
        if response.status_code == 400:
            return BadRequestError(err_msg, response=response, body=body)

        if response.status_code == 401:
            return AuthenticationError(err_msg, response=response, body=body)

        if response.status_code == 403:
            return PermissionDeniedError(err_msg, response=response, body=body)

        if response.status_code == 404:
            return NotFoundError(err_msg, response=response, body=body)

        if response.status_code == 409:
            return ConflictError(err_msg, response=response, body=body)

        if response.status_code == 422:
            return UnprocessableEntityError(err_msg, response=response, body=body)

        if response.status_code == 429:
            return RateLimitError(err_msg, response=response, body=body)

        if response.status_code >= 500:
            return InternalServerError(err_msg, response=response, body=body)
        return APIStatusError(err_msg, response=response, body=body)

    def _retry_wait(
        self,
        method: str,
        attempt: int,
        max_retries: int,
        response: httpx2.Response | None = None,
    ) -> float | None:
        if response is None:
            retried = method.upper() == "GET"
        elif response.status_code == 429:
            retried = True
        else:
            retried = method.upper() == "GET" and response.status_code in (502, 503)
        if not retried or attempt >= max_retries:
            return None
        retry_after = self._retry_after(response)
        if retry_after is None:
            doublings = min(attempt, self._retry_delay_doublings)
            delay = self._first_retry_delay * 2**doublings
            return delay * (1 - random.random() / 4)
        return retry_after if retry_after <= self._longest_retry_after else None

    @staticmethod
    def _retry_after(response: httpx2.Response | None) -> float | None:
        if response is None:
            return None
        try:
            seconds = float(response.headers.get("Retry-After", ""))
        except ValueError:
            return None
        return seconds if seconds >= 0 else None

    @staticmethod
    def _body_can_be_sent_again(kwargs: dict[str, Any]) -> bool:
        return all(
            isinstance(body, bytes | str | bytearray | memoryview | Mapping | None)
            for body in (kwargs.get("content"), kwargs.get("data"))
        )

    @abstractmethod
    def _process_response(self, response: httpx2.Response) -> Any:  # noqa: ANN401
        raise NotImplementedError()

    @abstractmethod
    def request(
        self,
        method: str,
        url: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        **kwargs: Any,  # noqa: ANN401
    ) -> Any:  # noqa: ANN401
        raise NotImplementedError()

    def get(self, url: str, **kwargs) -> Any:  # noqa: ANN401
        raise NotImplementedError()

    def post(self, url: str, **kwargs) -> Any:  # noqa: ANN401
        raise NotImplementedError()

    def patch(self, url: str, **kwargs) -> Any:  # noqa: ANN401
        raise NotImplementedError()

    def delete(self, url: str, **kwargs) -> Any:  # noqa: ANN401
        raise NotImplementedError()

    def put(self, url: str, **kwargs) -> Any:  # noqa: ANN401
        raise NotImplementedError()

    @staticmethod
    def filter_none(data: dict[str, Any]) -> dict[str, Any]:  # noqa: ANN401
        return {key: value for key, value in data.items() if value is not None}


class SyncBaseClient(BaseClient):
    _client: httpx2.Client

    def __init__(
        self,
        base_url: str | URL,
        timeout: float = 30.0,
        max_retries: int = 2,
    ) -> None:
        self._client = httpx2.Client(base_url=base_url, timeout=timeout)
        super().__init__(base_url=base_url, timeout=timeout, max_retries=max_retries)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def _process_response(self, response: httpx2.Response) -> dict | None:
        if response.status_code >= 400:
            try:
                body = response.json()
            except Exception:
                body = response.text if response.content else None

            error_detail = ""
            if isinstance(body, dict) and "detail" in body:
                error_detail = f": {body['detail']}"

            raise self._make_status_error(
                f"\nError response {response.status_code} "
                f"while requesting {response.request.method} "
                f"{response.url}\n{error_detail}",
                body=body,
                response=response,
            )

        if response.status_code == 204 or not response.content:
            return None
        try:
            return response.json()
        except Exception as e:
            raise InternalServerError(
                f"Failed to parse response from "
                f"{response.request.method} {response.url}: {e}",
                response=response,
                body=response.text,
            ) from e

    def request(
        self,
        method: str,
        url: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        **kwargs: Any,  # noqa: ANN401
    ) -> Any:  # noqa: ANN401
        final_headers = {**self.default_headers}
        if headers:
            final_headers.update(headers)
        max_retries = self._max_retries if self._body_can_be_sent_again(kwargs) else 0

        attempt = 0
        while True:
            try:
                with compatible_http_errors():
                    response = self._client.request(
                        method=method,
                        url=url,
                        headers=final_headers,
                        json=json,
                        params=params,
                        **kwargs,
                    )
            except httpx2.ConnectError:
                wait = self._retry_wait(method, attempt, max_retries)
                if wait is None:
                    raise
            else:
                wait = self._retry_wait(method, attempt, max_retries, response)
                if wait is None:
                    return self._process_response(response)
            time.sleep(wait)
            attempt += 1

    def get(self, url: str, **kwargs) -> Any:  # noqa: ANN401
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs) -> Any:  # noqa: ANN401
        return self.request("POST", url, **kwargs)

    def patch(self, url: str, **kwargs) -> Any:  # noqa: ANN401
        return self.request("PATCH", url, **kwargs)

    def delete(self, url: str, **kwargs) -> Any:  # noqa: ANN401
        return self.request("DELETE", url, **kwargs)

    def put(self, url: str, **kwargs) -> Any:  # noqa: ANN401
        return self.request("PUT", url, **kwargs)


class AsyncBaseClient(BaseClient):
    _client: httpx2.AsyncClient

    def __init__(
        self,
        base_url: str | URL,
        timeout: float = 30.0,
        max_retries: int = 2,
    ) -> None:
        self._client = httpx2.AsyncClient(base_url=base_url, timeout=timeout)
        super().__init__(base_url=base_url, timeout=timeout, max_retries=max_retries)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def _process_response(self, response: httpx2.Response) -> dict | None:
        if response.status_code >= 400:
            try:
                body = response.json()
            except Exception:
                body = response.text if response.content else None

            error_detail = ""
            if isinstance(body, dict) and "detail" in body:
                error_detail = f": {body['detail']}"

            raise self._make_status_error(
                f"\nError response {response.status_code} "
                f"while requesting {response.request.method} "
                f"{response.url}\n{error_detail}",
                body=body,
                response=response,
            )

        if response.status_code == 204 or not response.content:
            return None
        try:
            return response.json()
        except Exception as e:
            raise InternalServerError(
                f"Failed to parse response from "
                f"{response.request.method} {response.url}: {e}",
                response=response,
                body=response.text,
            ) from e

    async def request(
        self,
        method: str,
        url: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        **kwargs: Any,  # noqa: ANN401
    ) -> Any:  # noqa: ANN401
        final_headers = {**self.default_headers}
        if headers:
            final_headers.update(headers)
        max_retries = self._max_retries if self._body_can_be_sent_again(kwargs) else 0

        attempt = 0
        while True:
            try:
                with compatible_http_errors():
                    response = await self._client.request(
                        method=method,
                        url=url,
                        headers=final_headers,
                        json=json,
                        params=params,
                        **kwargs,
                    )
            except httpx2.ConnectError:
                wait = self._retry_wait(method, attempt, max_retries)
                if wait is None:
                    raise
            else:
                wait = self._retry_wait(method, attempt, max_retries, response)
                if wait is None:
                    return await self._process_response(response)
            await asyncio.sleep(wait)
            attempt += 1

    async def get(self, url: str, **kwargs) -> Any:  # noqa: ANN401
        return await self.request("GET", url, **kwargs)

    async def post(self, url: str, **kwargs) -> Any:  # noqa: ANN401
        return await self.request("POST", url, **kwargs)

    async def patch(self, url: str, **kwargs) -> Any:  # noqa: ANN401
        return await self.request("PATCH", url, **kwargs)

    async def delete(self, url: str, **kwargs) -> Any:  # noqa: ANN401
        return await self.request("DELETE", url, **kwargs)

    async def put(self, url: str, **kwargs) -> Any:  # noqa: ANN401
        return await self.request("PUT", url, **kwargs)
