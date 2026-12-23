import asyncio
import json
import logging
import math
import re
import sys
import time
from abc import ABC, abstractmethod
from collections.abc import Coroutine, Generator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Any

import httpx2

from luml_express.prompt_optimization.dataclasses import JsonModel

logger = logging.getLogger(__name__)

DEFAULT_CALL_BUDGET = 512


class InvalidLLMResponseError(ValueError):
    pass


class CallBudgetExceeded(ValueError):
    pass


@dataclass
class CallBudget:
    remaining: int
    semaphore: asyncio.Semaphore
    reserved: int = 0

    def spend(self, count: int = 1) -> None:
        if self.remaining - self.reserved < count:
            raise CallBudgetExceeded("LLM call budget exhausted")
        self.remaining -= count


# Graph and judge tasks inherit one budget without changing the caller's clients.
current_budget: ContextVar[CallBudget | None] = ContextVar("training", default=None)


class LLM(ABC):
    provider_name: str
    max_parallel_requests: int = 16

    @abstractmethod
    async def generate(
        self, messages: list[dict[str, str]], out_schema: JsonModel
    ) -> str:
        pass

    @abstractmethod
    async def batch_generate(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.0,
        n_responses: int = 1,
    ) -> list[str]:
        pass


@contextmanager
def training_budget(student: LLM, teacher: LLM, calls: int) -> Generator[CallBudget]:
    if type(calls) is not int or calls < 1:
        raise ValueError("call_budget must be a positive integer")
    limit = min(student.max_parallel_requests, teacher.max_parallel_requests)
    budget = CallBudget(calls, asyncio.Semaphore(limit))
    token = current_budget.set(budget)
    try:
        yield budget
    finally:
        current_budget.reset(token)


async def gather[T](*operations: Coroutine[Any, Any, T]) -> list[T]:
    tasks = [asyncio.create_task(operation) for operation in operations]
    try:
        return await asyncio.gather(*tasks)
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise


async def generate_validated(
    llm: LLM, messages: list[dict[str, str]], out_schema: JsonModel
) -> tuple[str, dict[str, Any]]:
    for _ in range(3):
        if budget := current_budget.get():
            budget.spend()
        output_str = await llm.generate(messages, out_schema=out_schema)
        try:
            if not isinstance(output_str, str):
                raise ValueError("Expected a JSON string.")
            output = json.loads(output_str)
            if not isinstance(output, dict):
                raise ValueError("Expected a JSON object.")
            out_schema.validate(output)
            return output_str, output
        except ValueError as error:
            last_error = error
    raise InvalidLLMResponseError(
        "Failed to get a valid structured response after 3 attempts."
    ) from last_error


class _HTTPProvider(LLM):
    api_format: str
    default_model: str
    default_base_url: str
    base_url: str
    model: str
    api_key: str
    _semaphore: asyncio.Semaphore

    def __init__(
        self,
        api_key: str = "",
        model: str | None = None,
        max_parallel_requests: int = 16,
        *,
        base_url: str | None = None,
    ) -> None:
        """Supply a base URL and model for a Custom endpoint with an optional key.

        A bare host uses /v1. An explicit path is the API root.
        """
        if not isinstance(api_key, str) or "\r" in api_key or "\n" in api_key:
            raise ValueError("Invalid API key")
        if base_url is None:
            if not api_key.strip():
                raise ValueError(f"API key is required for {self.api_format}")
            self.provider_name = self.api_format
            self.base_url = self.default_base_url
            if model is None:
                model = self.default_model
        else:
            self.provider_name = "custom"
            invalid_url = (
                "Expected an HTTP(S) base URL without credentials, query or fragment"
            )
            try:
                url = httpx2.URL(base_url)
            except (httpx2.InvalidURL, TypeError):
                raise ValueError(invalid_url) from None
            if (
                url.scheme not in {"http", "https"}
                or not url.host
                or url.userinfo
                or any(c.isspace() or c in "?#\\" for c in base_url)
            ):
                raise ValueError(invalid_url)
            self.base_url = base_url.rstrip("/")
        if not isinstance(model, str) or not model.strip():
            raise ValueError("A model is required")
        if type(max_parallel_requests) is not int or max_parallel_requests < 1:
            raise ValueError("max_parallel_requests must be positive")
        self.api_key = api_key.strip()
        self.model = model.strip()
        self.max_parallel_requests = max_parallel_requests
        self._semaphore = asyncio.Semaphore(max_parallel_requests)

    async def _post(
        self, endpoint: str, payload: dict[str, Any], headers: dict[str, str]
    ) -> dict[str, Any]:
        base = self.base_url
        if httpx2.URL(base).path == "/":
            base += "/v1"
        budget = current_budget.get()
        semaphore = budget.semaphore if budget else self._semaphore
        for attempt in range(3):
            retry_after = None
            try:
                async with semaphore, httpx2.AsyncClient() as client:
                    response = await client.post(
                        f"{base}/{endpoint}",
                        json=payload,
                        headers=headers,
                        timeout=180.0,
                    )
                response.raise_for_status()
                break
            except httpx2.HTTPStatusError as error:
                status = error.response.status_code
                transient = status in (408, 429) or 500 <= status < 600
                if not transient or attempt == 2:
                    raise
                retry_after = error.response.headers.get("Retry-After")
            except (httpx2.TransportError, TimeoutError) as error:
                if attempt == 2:
                    if (
                        isinstance(error, httpx2.ConnectError)
                        and sys.platform == "emscripten"
                        and self.provider_name == "custom"
                    ):
                        import js

                        origin = getattr(js, "origin", "")
                        raise RuntimeError(
                            "Could not reach the Custom endpoint. Check the URL and allow "
                            f"the app origin {origin} in your server's CORS settings."
                        ) from error
                    raise
            if budget:
                budget.spend(payload.get("n", 1))
            delay: float = 2**attempt
            if retry_after:
                try:
                    seconds = float(retry_after)
                    if math.isfinite(seconds) and seconds >= 0:
                        delay = seconds
                except ValueError:
                    with suppress(ValueError, OverflowError, OSError):
                        until = parsedate_to_datetime(retry_after)
                        delay = max(0, until.timestamp() - time.time())
            logger.info("Retrying LLM request in %g seconds", delay)
            await asyncio.sleep(delay)
        try:
            data = response.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise InvalidLLMResponseError("Expected a JSON object from the provider.")
        return data


class OpenAIProvider(_HTTPProvider):
    api_format: str = "openai"
    default_model: str = "gpt-6-luna"
    default_base_url: str = "https://api.openai.com"

    @staticmethod
    def _reasoning_model(model: str) -> bool:
        return bool(re.match(r"(gpt-[56]|o[134])([.-]|$)", model.rsplit("/", 1)[-1]))

    async def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        temperature: float = 0.0,
        response_format: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
            **kwargs,
        }
        if self._reasoning_model(model):
            payload["messages"] = [
                {**message, "role": "developer"}
                if message["role"] == "system"
                else message
                for message in messages
            ]
        else:
            payload["temperature"] = temperature
        if response_format:
            payload["response_format"] = response_format
        response = await self._post("chat/completions", payload, headers)
        choices = response.get("choices")
        if not isinstance(choices, list) or not choices:
            raise InvalidLLMResponseError("Expected OpenAI chat completion choices.")
        for choice in choices:
            match choice:
                case {"finish_reason": "length"}:
                    raise InvalidLLMResponseError(
                        "OpenAI reached its output token limit."
                    )
                case {"message": {"refusal": str()}}:
                    raise InvalidLLMResponseError("OpenAI declined the request.")
                case {"message": {"content": str(text)}} if text.strip():
                    continue
            raise InvalidLLMResponseError("Expected OpenAI message text.")
        return response

    async def generate(
        self, messages: list[dict[str, str]], out_schema: JsonModel
    ) -> str:
        response_format = {
            "type": "json_schema",
            "json_schema": {
                "name": "OutputSchema",
                "schema": out_schema.model_json_schema(),
                "strict": True,
            },
        }

        out = await self.chat(
            model=self.model, messages=messages, response_format=response_format
        )

        return out["choices"][0]["message"]["content"]

    async def batch_generate(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0,
        n_responses: int = 1,
    ) -> list[str]:
        if self._reasoning_model(self.model):
            # Reasoning models may only produce a single completion per request.
            responses = await gather(
                *(self.chat(self.model, messages) for _ in range(n_responses))
            )
            return [out["choices"][0]["message"]["content"] for out in responses]

        out = await self.chat(
            model=self.model,
            messages=messages,
            temperature=temperature,
            n=n_responses,
        )

        return [choice["message"]["content"] for choice in out["choices"]]


class AnthropicProvider(_HTTPProvider):
    api_format: str = "anthropic"
    default_model: str = "claude-sonnet-5-5"
    default_base_url: str = "https://api.anthropic.com"

    async def _message(
        self,
        messages: list[dict[str, str]],
        temperature: float,
        out_schema: JsonModel | None = None,
    ) -> str:
        headers = {
            "Content-Type": "application/json",
            "anthropic-version": "2023-06-01",
        }
        if self.api_key:
            headers["x-api-key"] = self.api_key
        if sys.platform == "emscripten":
            headers["anthropic-dangerous-direct-browser-access"] = "true"

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [m for m in messages if m["role"] != "system"],
            "max_tokens": 4096,
        }
        if re.search(r"claude-(?:\w+-5|opus-4-[78])(?:-|$)", self.model):
            payload["max_tokens"] = 16384
        else:
            payload["temperature"] = temperature
        system = [m["content"] for m in messages if m["role"] == "system"]
        if system:
            payload["system"] = "\n\n".join(system)
        if out_schema is not None:
            payload["output_config"] = {
                "format": {
                    "type": "json_schema",
                    "schema": out_schema.model_json_schema(),
                }
            }

        response = await self._post("messages", payload, headers)
        if response.get("stop_reason") == "max_tokens":
            raise InvalidLLMResponseError("Anthropic reached its output token limit.")
        if response.get("stop_reason") == "refusal":
            raise InvalidLLMResponseError("Anthropic declined the request.")
        blocks = response.get("content")
        if not isinstance(blocks, list):
            raise InvalidLLMResponseError("Expected Anthropic message content.")
        parts = []
        for block in blocks:
            match block:
                case {"type": "text", "text": str(text)}:
                    parts.append(text)
        if not "".join(parts).strip():
            raise InvalidLLMResponseError("Expected Anthropic message text.")
        return "".join(parts)

    async def generate(
        self, messages: list[dict[str, str]], out_schema: JsonModel
    ) -> str:
        return await self._message(messages, 0.0, out_schema)

    async def batch_generate(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.0,
        n_responses: int = 1,
    ) -> list[str]:
        return await gather(
            *(self._message(messages, temperature) for _ in range(n_responses))
        )


def init_llm(
    provider: str,
    model: str,
    *,
    api_key: str = "",
    api_format: str | None = None,
    base_url: str | None = None,
) -> OpenAIProvider | AnthropicProvider:
    if provider == "custom":
        if not base_url:
            raise ValueError("A base URL is required for Custom")
        if api_format not in ("openai", "anthropic"):
            raise ValueError("Custom API format must be OpenAI or Anthropic")
    else:
        api_format = provider
        base_url = None
    if api_format == "openai":
        return OpenAIProvider(model=model, api_key=api_key, base_url=base_url)
    if api_format == "anthropic":
        return AnthropicProvider(model=model, api_key=api_key, base_url=base_url)
    raise ValueError(f"Unknown provider: {provider}")
