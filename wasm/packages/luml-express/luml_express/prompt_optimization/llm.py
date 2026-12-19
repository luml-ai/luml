import asyncio
import json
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

    async def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        temperature: float = 1.0,
        response_format: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        raise NotImplementedError()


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


class OpenAIProvider(LLM):
    provider_name: str = "openai"
    base_url: str = "https://api.openai.com"

    def __init__(
        self,
        api_key: str,
        model: str = "gpt-4o-mini",
        max_parallel_requests: int = 16,
    ) -> None:
        if not isinstance(api_key, str) or not api_key.strip():
            raise ValueError("API key is required for OpenAI provider")
        if not isinstance(model, str) or not model.strip():
            raise ValueError("A model is required")
        if max_parallel_requests < 1:
            raise ValueError("max_parallel_requests must be positive")
        self.api_key = api_key
        self.model = model
        self._semaphore = asyncio.Semaphore(max_parallel_requests)

    async def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        temperature: float = 0.0,
        response_format: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        url = f"{self.base_url}/v1/chat/completions"

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        }

        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "response_format": response_format,
            "stream": False,
            **kwargs,
        }

        async with self._semaphore:
            async with httpx2.AsyncClient() as client:
                retries = 3
                for attempt in range(retries):
                    try:
                        response = await client.post(
                            url, json=payload, headers=headers, timeout=60.0
                        )
                        response.raise_for_status()
                        return response.json()
                    except httpx2.HTTPStatusError:
                        if attempt >= retries - 1:
                            raise
                        await asyncio.sleep(delay=2**attempt)
        raise RuntimeError("Failed to get a valid response after multiple attempts.")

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


class OllamaProvider(LLM):
    provider_name: str = "ollama"
    default_base_url: str = "http://localhost:11434"

    def __init__(
        self, base_url: str = default_base_url, model: str = "llama3.2:1b"
    ) -> None:
        if not isinstance(model, str) or not model.strip():
            raise ValueError("A model is required")
        url = httpx2.URL(base_url)
        if (
            url.scheme not in {"http", "https"}
            or not url.host
            or url.userinfo
            or url.query
            or url.fragment
        ):
            raise ValueError(
                "Expected an HTTP(S) base URL without credentials, query or fragment"
            )
        self.base_url = base_url.rstrip("/")
        self.model = model

    async def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        temperature: float = 0.0,
        response_format: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        url = f"{self.base_url}/api/chat"

        headers = {"Content-Type": "application/json", "Accept": "application/json"}

        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "format": response_format,
            "options": {
                "temperature": temperature,
                **kwargs,
            },
        }

        async with httpx2.AsyncClient(timeout=300.0) as client:
            response = await client.post(url, json=payload, headers=headers)
            response.raise_for_status()
            return response.json()

    async def generate(
        self, messages: list[dict[str, str]], out_schema: JsonModel
    ) -> str:
        out = await self.chat(
            model=self.model,
            messages=messages,
            response_format=out_schema.model_json_schema(),
        )

        return out["message"]["content"]

    async def batch_generate(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.0,
        n_responses: int = 1,
    ) -> list[str]:
        tasks = []
        for _ in range(n_responses):
            task = self.chat(
                model=self.model, messages=messages, temperature=temperature
            )
            tasks.append(task)

        responses = await asyncio.gather(*tasks)
        return [resp["message"]["content"] for resp in responses]


def init_llm(
    api_format: str, model: str, *, api_key: str = "", base_url: str | None = None
) -> OpenAIProvider | OllamaProvider:
    if api_format == "openai":
        return OpenAIProvider(model=model, api_key=api_key)
    if api_format == "ollama":
        return OllamaProvider(
            model=model, base_url=base_url or OllamaProvider.default_base_url
        )
    raise ValueError(f"Unknown provider: {api_format}")
