import asyncio
import json
from typing import Any

import httpx2
import pytest

from luml_express.prompt_optimization.dataclasses import Field, Socket, StateDescriptor
from luml_express.prompt_optimization.llm import (
    LLM,
    AnthropicProvider,
    InvalidLLMResponseError,
    OpenAIProvider,
)
from luml_express.prompt_optimization.nodes.gate import Gate
from luml_express.prompt_optimization.nodes.processor import Processor
from luml_express.prompt_optimization.optimizers._eval import LLMJudge
from luml_express.prompt_optimization.trace import Trace


class SequenceLLM(LLM):
    def __init__(self, responses: list[str]) -> None:
        self.responses = iter(responses)
        self.calls = 0

    async def generate(self, messages: list[dict[str, str]], out_schema: Any) -> str:
        self.calls += 1
        return next(self.responses)

    async def batch_generate(
        self,
        messages: list[dict[str, str]],
        temperature: float = 0.0,
        n_responses: int = 1,
    ) -> list[str]:
        return ["instruction"] * n_responses


@pytest.mark.parametrize("provider", [OpenAIProvider, AnthropicProvider])
@pytest.mark.parametrize(
    "body", ["not JSON", "[]", "{}", '{"content":[],"choices":[]}']
)
def test_custom_rejects_malformed_provider_responses(
    provider: type[OpenAIProvider] | type[AnthropicProvider],
    body: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def post(
        self: httpx2.AsyncClient, url: str, **kwargs: Any
    ) -> httpx2.Response:
        return httpx2.Response(200, text=body, request=httpx2.Request("POST", url))

    monkeypatch.setattr(httpx2.AsyncClient, "post", post)
    client = provider(base_url="https://gateway.test", model="model")
    with pytest.raises(InvalidLLMResponseError):
        asyncio.run(client.batch_generate([{"role": "user", "content": "Hello"}]))


@pytest.mark.parametrize("kind", ["processor", "gate"])
@pytest.mark.parametrize(
    "malformed",
    [
        'Sure! Here is the JSON: {"classification": "yes"}',
        "{",
        "null",
        "[]",
        "{}",
        '{"classification": 1}',
        '{"classification": "yes", "extra": true}',
        '{"classification": "unknown"}',
    ],
)
def test_nodes_retry_malformed_responses_without_tracing_them(
    kind: str, malformed: str
) -> None:
    if kind == "processor":
        node = Processor(
            [Field("text", "str")],
            [Field("classification", "str", allowed_values=["yes", "no"])],
        )
    else:
        node = Gate(Field("text", "str"), ["yes", "no"])
    socket = Socket("destination")
    state = StateDescriptor("destination", "str")
    node.add_output_connection(
        "classification" if kind == "processor" else "yes", [socket], [state]
    )
    valid = '{"classification": "yes"}'
    llm = SequenceLLM([malformed, valid])
    trace = Trace()

    result = asyncio.run(node.generate({"text": "example"}, llm, trace))

    assert llm.calls == 2
    assert result.writes == {state: "yes" if kind == "processor" else "example"}
    assert result.triggers == [socket]
    assert [example.output for example in trace._examples[id(node)]] == [valid]


@pytest.mark.parametrize("kind", ["processor", "gate"])
def test_nodes_bound_retries_and_do_not_trace_exhausted_responses(kind: str) -> None:
    if kind == "processor":
        node = Processor([Field("text", "str")], [Field("result", "str")])
    else:
        node = Gate(Field("text", "str"), ["yes", "no"])
    llm = SequenceLLM(["malformed"] * 3)
    trace = Trace()

    with pytest.raises(ValueError, match="valid structured response"):
        asyncio.run(node.generate({"text": "example"}, llm, trace))

    assert llm.calls == 3
    assert trace._examples == {}


def test_llm_judge_retries_malformed_scores() -> None:
    llm = SequenceLLM(["malformed", '{"score": 4}'])

    score = asyncio.run(LLMJudge("accuracy").score([{}], [{}], llm=llm))

    assert score == 4
    assert llm.calls == 2


@pytest.mark.parametrize("score", [1, 2, 3, 4, 5])
def test_llm_judge_accepts_scores_in_range(score: int) -> None:
    llm = SequenceLLM([json.dumps({"score": score})])

    result = asyncio.run(LLMJudge("accuracy").score([{}], [{}], llm=llm))

    assert result == score
    assert llm.calls == 1


@pytest.mark.parametrize("provider_kind", ["openai", "anthropic"])
@pytest.mark.parametrize("score", [100, 0, -5])
def test_llm_judge_providers_constrain_and_retry_out_of_range_scores(
    provider_kind: str, score: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    if provider_kind == "openai":
        llm = OpenAIProvider(api_key="test-key")
    else:
        llm = AnthropicProvider(api_key="test-key")
    responses = iter([json.dumps({"score": score}), '{"score": 4}'])
    schemas = []

    async def post(
        self: httpx2.AsyncClient, url: str, *, json: dict[str, Any], **kwargs: Any
    ) -> httpx2.Response:
        if provider_kind == "openai":
            response_format = json["response_format"]
            assert response_format["type"] == "json_schema"
            assert response_format["json_schema"]["strict"] is True
            schemas.append(response_format["json_schema"]["schema"])
            result = {"choices": [{"message": {"content": next(responses)}}]}
        else:
            response_format = json["output_config"]["format"]
            assert response_format["type"] == "json_schema"
            schemas.append(response_format["schema"])
            result = {"content": [{"type": "text", "text": next(responses)}]}
        return httpx2.Response(200, json=result, request=httpx2.Request("POST", url))

    monkeypatch.setattr(httpx2.AsyncClient, "post", post)

    result = asyncio.run(LLMJudge("accuracy").score([{}], [{}], llm=llm))

    assert result == 4
    assert len(schemas) == 2
    for schema in schemas:
        assert schema["properties"]["score"] == {
            "type": "integer",
            "enum": [1, 2, 3, 4, 5],
        }


def test_anthropic_generates_multiple_instructions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    messages = [
        {"role": "system", "content": "Instructions"},
        {"role": "user", "content": "Request"},
    ]
    calls = []

    async def post(
        self: httpx2.AsyncClient, url: str, *, json: dict[str, Any], **kwargs: Any
    ) -> httpx2.Response:
        assert json["system"] == "Instructions"
        assert json["messages"] == [{"role": "user", "content": "Request"}]
        assert "n" not in json and "output_config" not in json
        assert "temperature" not in json
        calls.append(url)
        blocks = [
            {"type": "thinking", "thinking": "ignored"},
            {"type": "text", "text": "Answer "},
            {"type": "text", "text": str(len(calls))},
        ]
        return httpx2.Response(
            200, json={"content": blocks}, request=httpx2.Request("POST", url)
        )

    monkeypatch.setattr(httpx2.AsyncClient, "post", post)
    llm = AnthropicProvider(api_key="test-key")
    assert asyncio.run(llm.batch_generate(messages, n_responses=2)) == [
        "Answer 1",
        "Answer 2",
    ]
    assert calls == ["https://api.anthropic.com/v1/messages"] * 2
    assert messages[0]["role"] == "system"


@pytest.mark.parametrize("score", [100, 0, -5, True, 2.5, "4", None])
def test_llm_judge_rejects_invalid_scores_after_three_attempts(score: Any) -> None:
    llm = SequenceLLM([json.dumps({"score": score})] * 3)

    with pytest.raises(InvalidLLMResponseError, match="after 3 attempts"):
        asyncio.run(LLMJudge("accuracy").score([{}], [{}], llm=llm))

    assert llm.calls == 3


def test_llm_judge_averages_only_valid_scores() -> None:
    llm = SequenceLLM(
        ['{"score": 1}', '{"score": 1}', '{"score": 100}', '{"score": 2}']
    )

    result = asyncio.run(LLMJudge("accuracy").score([{}] * 3, [{}] * 3, llm=llm))

    assert result == pytest.approx(4 / 3)
    assert llm.calls == 4


@pytest.mark.parametrize(
    ("failure", "retry_after", "delay"),
    [
        (429, "7", 7),
        (503, "Thu, 01 Jan 1970 00:01:40 GMT", 10),
        (500, "invalid", 1),
        (408, None, 1),
        (httpx2.ReadTimeout("timeout"), None, 1),
        (httpx2.ConnectError("unavailable"), None, 1),
        (httpx2.RemoteProtocolError("disconnected"), None, 1),
    ],
)
def test_retry_transient_provider_errors(
    failure: int | httpx2.TransportError,
    retry_after: str | None,
    delay: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    delays: list[float] = []

    async def sleep(seconds: float) -> None:
        delays.append(seconds)

    async def post(
        self: httpx2.AsyncClient, url: str, **kwargs: Any
    ) -> httpx2.Response:
        request = httpx2.Request("POST", url)
        if not delays:
            if isinstance(failure, httpx2.TransportError):
                raise failure
            headers = {"Retry-After": retry_after} if retry_after else {}
            return httpx2.Response(failure, request=request, headers=headers)
        return httpx2.Response(
            200, request=request, json={"content": [{"type": "text", "text": "ok"}]}
        )

    monkeypatch.setattr("time.time", lambda: 90)
    monkeypatch.setattr(asyncio, "sleep", sleep)
    monkeypatch.setattr(httpx2.AsyncClient, "post", post)
    assert asyncio.run(AnthropicProvider("key").batch_generate([])) == ["ok"]
    assert delays == [delay]


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422, 429, 502])
def test_provider_limits_retries_to_transient_errors(
    status: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    delays: list[float] = []
    calls = 0

    async def sleep(seconds: float) -> None:
        delays.append(seconds)

    async def post(
        self: httpx2.AsyncClient, url: str, **kwargs: Any
    ) -> httpx2.Response:
        nonlocal calls
        calls += 1
        return httpx2.Response(status, request=httpx2.Request("POST", url))

    monkeypatch.setattr(asyncio, "sleep", sleep)
    monkeypatch.setattr(httpx2.AsyncClient, "post", post)
    with pytest.raises(httpx2.HTTPStatusError) as error:
        asyncio.run(OpenAIProvider("key").batch_generate([]))
    assert error.value.response.status_code == status
    assert delays == ([1, 2] if status in {429, 502} else [])
    assert calls == len(delays) + 1


@pytest.mark.parametrize(
    "model", ["gpt-6-luna", "gpt-5.4-mini", "o3", "openai/o4-mini"]
)
def test_reasoning_model_proposals_and_judging(
    model: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[dict[str, Any]] = []

    async def post(
        self: httpx2.AsyncClient, url: str, *, json: dict[str, Any], **kwargs: Any
    ) -> httpx2.Response:
        calls.append(json)
        assert "temperature" not in json and "n" not in json
        text = '{"score":4}' if "response_format" in json else f"Proposal {len(calls)}"
        message = {"content": text, "reasoning_content": "ignored"}
        return httpx2.Response(
            200,
            json={"choices": [{"message": message}]},
            request=httpx2.Request("POST", url),
        )

    monkeypatch.setattr(httpx2.AsyncClient, "post", post)
    llm = OpenAIProvider(
        "key", model, base_url="https://gateway.test" if "/" in model else None
    )
    messages = [{"role": "system", "content": "Propose"}]
    assert asyncio.run(llm.batch_generate(messages, 0.7, 2)) == [
        "Proposal 1",
        "Proposal 2",
    ]
    assert messages[0]["role"] == "system"
    assert asyncio.run(LLMJudge("accuracy").score([{}], [{}], llm=llm)) == 4
    assert calls[-1]["response_format"]["json_schema"]["strict"]


@pytest.mark.parametrize("provider", [OpenAIProvider, AnthropicProvider])
def test_incomplete_reasoning_response_is_not_an_instruction(
    provider: type[OpenAIProvider] | type[AnthropicProvider],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def post(
        self: httpx2.AsyncClient, url: str, **kwargs: Any
    ) -> httpx2.Response:
        data = {
            "choices": [{"finish_reason": "length", "message": {"content": "partial"}}],
            "content": [{"type": "text", "text": "partial"}],
            "stop_reason": "max_tokens",
        }
        return httpx2.Response(200, json=data, request=httpx2.Request("POST", url))

    monkeypatch.setattr(httpx2.AsyncClient, "post", post)
    with pytest.raises(InvalidLLMResponseError, match="token"):
        asyncio.run(provider("key").batch_generate([]))
