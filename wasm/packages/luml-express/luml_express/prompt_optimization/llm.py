import asyncio
import json
import sys
from abc import ABC, abstractmethod
from typing import Any

import httpx2

from luml_express.prompt_optimization.dataclasses import JsonModel


class InvalidLLMResponseError(ValueError):
    pass


class LLM(ABC):
    provider_name: str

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


async def generate_validated(
    llm: LLM, messages: list[dict[str, str]], out_schema: JsonModel
) -> tuple[str, dict[str, Any]]:
    for _ in range(3):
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
        if max_parallel_requests < 1:
            raise ValueError("max_parallel_requests must be positive")
        self.api_key = api_key.strip()
        self.model = model.strip()
        self._semaphore = asyncio.Semaphore(max_parallel_requests)

    async def _post(
        self, endpoint: str, payload: dict[str, Any], headers: dict[str, str]
    ) -> dict[str, Any]:
        base = self.base_url
        if httpx2.URL(base).path == "/":
            base += "/v1"
        async with self._semaphore, httpx2.AsyncClient() as client:
            for attempt in range(3):
                try:
                    response = await client.post(
                        f"{base}/{endpoint}",
                        json=payload,
                        headers=headers,
                        timeout=60.0,
                    )
                    response.raise_for_status()
                    break
                except httpx2.ConnectError as error:
                    if sys.platform != "emscripten" or self.provider_name != "custom":
                        raise
                    import js

                    origin = getattr(js, "origin", "")
                    raise RuntimeError(
                        "Could not reach the Custom endpoint. Check the URL and allow "
                        f"the app origin {origin} in your server's CORS settings."
                    ) from error
                except httpx2.HTTPStatusError:
                    if attempt == 2:
                        raise
                    await asyncio.sleep(2**attempt)
        try:
            data = response.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise InvalidLLMResponseError("Expected a JSON object from the provider.")
        return data


class OpenAIProvider(_HTTPProvider):
    api_format: str = "openai"
    default_model: str = "gpt-4o-mini"
    default_base_url: str = "https://api.openai.com"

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
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "stream": False,
            **kwargs,
        }
        if response_format:
            payload["response_format"] = response_format
        response = await self._post("chat/completions", payload, headers)
        choices = response.get("choices")
        if not isinstance(choices, list) or not choices:
            raise InvalidLLMResponseError("Expected OpenAI chat completion choices.")
        for choice in choices:
            match choice:
                case {"message": {"content": str()}}:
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
        out = await self.chat(
            model=self.model,
            messages=messages,
            temperature=temperature,
            n=n_responses,
        )

        return [choice["message"]["content"] for choice in out["choices"]]


class AnthropicProvider(_HTTPProvider):
    api_format: str = "anthropic"
    default_model: str = "claude-sonnet-4-6"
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
            "temperature": temperature,
        }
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
        blocks = response.get("content")
        if not isinstance(blocks, list):
            raise InvalidLLMResponseError("Expected Anthropic message content.")
        parts = []
        for block in blocks:
            match block:
                case {"type": "text", "text": str(text)}:
                    parts.append(text)
        if not parts:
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
        return await asyncio.gather(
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
