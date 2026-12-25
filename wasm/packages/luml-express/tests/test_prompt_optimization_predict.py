import asyncio
import json
from collections.abc import Callable, Coroutine, Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, create_autospec

import httpx2
import pytest

from luml_express.prompt_optimization import (
    Field,
    Graph,
    InputNode,
    OutputNode,
    Processor,
    PromptOptimizationModel,
)
from luml_express.prompt_optimization.dataclasses import JsonModel
from luml_express.prompt_optimization.llm import LLM, InvalidLLMResponseError, init_llm
from luml_express.worker import Store, invoke

type Predict = tuple[
    AsyncMock, Callable[[list[str]], Coroutine[Any, Any, dict[str, Any]]]
]


async def _predict(model_id: str, rows: list[str]) -> dict[str, Any]:
    payload = {"model_id": model_id, "data": {"text": rows}}
    result = await invoke(
        "/prompt_optimization/predict", SimpleNamespace(to_py=lambda: payload)
    )
    assert result is not None
    return result


def test_unknown_provider_is_rejected() -> None:
    with pytest.raises(ValueError, match="Unknown provider"):
        init_llm("unknown", "model")


@pytest.mark.parametrize("api_format", [None, "", "unsupported"])
def test_custom_requires_a_supported_api_format(api_format: str | None) -> None:
    with pytest.raises(ValueError, match="API format"):
        init_llm(
            "custom", "model", api_format=api_format, base_url="https://example.test"
        )


def test_custom_requires_a_base_url() -> None:
    with pytest.raises(ValueError, match="base URL"):
        init_llm("custom", "model", api_format="openai", api_key="key")


@pytest.fixture
def predict() -> Iterator[Predict]:
    graph = create_autospec(Graph, instance=True)
    model = PromptOptimizationModel(graph, create_autospec(LLM, instance=True))
    model_id = Store.save(model)
    yield graph.run, lambda rows: _predict(model_id, rows)
    Store.delete(model_id)


def test_partial_failure_keeps_predictions_in_input_order(predict: Predict) -> None:
    run, call = predict

    async def row(inputs: dict[str, str], llm: LLM) -> dict[str, str]:
        if inputs["text"] in {"bad", "also bad"}:
            raise InvalidLLMResponseError("Invalid structured response")
        if inputs["text"] == "first":
            await asyncio.sleep(0.01)
        return {"result": inputs["text"]}

    run.side_effect = row
    result = asyncio.run(call(["first", "bad", "last", "also bad"]))

    assert result == {
        "status": "success",
        "predictions": [{"result": "first"}, None, {"result": "last"}, None],
        "prediction_errors": [
            None,
            "Invalid structured response",
            None,
            "Invalid structured response",
        ],
    }


@pytest.mark.parametrize("rows", [["bad"], ["bad", "also bad"]])
def test_all_rows_failing_returns_route_error(
    predict: Predict, rows: list[str]
) -> None:
    run, call = predict
    run.side_effect = InvalidLLMResponseError("Invalid structured response")

    result = asyncio.run(call(rows))

    assert result["status"] == "error"
    assert result["error_type"] == "InvalidLLMResponseError"
    assert result["error_message"] == "Invalid structured response"
    assert "predictions" not in result


@pytest.mark.parametrize(
    "error",
    [
        httpx2.HTTPStatusError(
            "Unauthorized",
            request=httpx2.Request("POST", "https://example.com"),
            response=httpx2.Response(401),
        ),
        httpx2.ReadTimeout("Timed out"),
        ValueError("Unexpected graph failure"),
    ],
)
def test_provider_error_aborts_and_cancels_pending_rows(
    predict: Predict, error: Exception
) -> None:
    run, call = predict
    cancelled = []

    async def scenario() -> dict[str, Any]:
        started = asyncio.Event()

        async def row(inputs: dict[str, str], llm: LLM) -> None:
            if inputs["text"] == "provider error":
                await started.wait()
                raise error
            if inputs["text"] == "bad":
                raise InvalidLLMResponseError("Invalid structured response")
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.append(inputs["text"])

        run.side_effect = row
        result = await asyncio.wait_for(call(["slow", "bad", "provider error"]), 1)
        assert cancelled == ["slow"]
        return result

    result = asyncio.run(scenario())

    assert result["status"] == "error"
    assert result["error_type"] == type(error).__name__
    assert result["error_message"] == str(error)
    assert cancelled == ["slow"]
    assert "predictions" not in result


def test_success_keeps_existing_response_shape(predict: Predict) -> None:
    run, call = predict
    run.side_effect = [{"result": "first"}, {"result": "second"}]

    assert asyncio.run(call(["first", "second"])) == {
        "status": "success",
        "predictions": [{"result": "first"}, {"result": "second"}],
    }


def test_empty_batch_keeps_existing_response_shape(predict: Predict) -> None:
    run, call = predict

    assert asyncio.run(call([])) == {"status": "success", "predictions": []}
    run.assert_not_called()


def test_unequal_columns_do_not_silently_drop_rows() -> None:
    model = PromptOptimizationModel(
        create_autospec(Graph, instance=True), create_autospec(LLM, instance=True)
    )
    model_id = Store.save(model)
    payload = {"model_id": model_id, "data": {"text": ["a", "b"], "other": ["x"]}}
    try:
        result = asyncio.run(
            invoke(
                "/prompt_optimization/predict", SimpleNamespace(to_py=lambda: payload)
            )
        )
        assert result is not None and result["status"] == "error"
        assert result["error_type"] == "ValueError"
    finally:
        Store.delete(model_id)


def test_malformed_response_exhausts_retries_without_losing_valid_rows() -> None:
    graph = Graph()
    input_node = InputNode([Field("text", "str")])
    processor = Processor([Field("text", "str")], [Field("result", "str")])
    output_node = OutputNode([Field("result", "str")])
    graph.add_node(input_node, "input")
    graph.add_node(processor, "processor")
    graph.add_node(output_node, "output")
    graph.connect(input_node, "text", processor, "text")
    graph.connect(processor, "result", output_node, "result")

    async def generate(messages: list[dict[str, str]], out_schema: JsonModel) -> str:
        text = json.loads(messages[-1]["content"])["text"]
        return "malformed" if text == "bad" else json.dumps({"result": text})

    llm = create_autospec(LLM, instance=True)
    llm.generate.side_effect = generate
    model_id = Store.save(PromptOptimizationModel(graph, llm))
    try:
        result = asyncio.run(
            _predict(model_id, ["first", "second", "bad", "fourth", "last"])
        )
    finally:
        Store.delete(model_id)

    assert result is not None
    assert result["status"] == "success"
    assert result["predictions"] == [
        {"result": "first"},
        {"result": "second"},
        None,
        {"result": "fourth"},
        {"result": "last"},
    ]
    assert result["prediction_errors"] == [
        None,
        None,
        "Failed to get a valid structured response after 3 attempts.",
        None,
        None,
    ]
    assert llm.generate.await_count == 7


@pytest.mark.parametrize("sibling_result", ["success", "timeout", "unauthorized"])
def test_malformed_processor_does_not_hide_sibling_provider_error(
    sibling_result: str,
) -> None:
    graph = Graph()
    input_node = InputNode([Field("text", "str")])
    output_node = OutputNode([Field("a", "str"), Field("b", "str")])
    graph.add_node(input_node, "input")
    graph.add_node(output_node, "output")
    for field in ["a", "b"]:
        processor = Processor([Field("text", "str")], [Field(field, "str")])
        graph.add_node(processor, field)
        graph.connect(input_node, "text", processor, "text")
        graph.connect(processor, field, output_node, field)

    cancelled = []
    attempts = []

    async def scenario() -> dict[str, Any]:
        malformed = asyncio.Event()

        async def generate(
            messages: list[dict[str, str]], out_schema: JsonModel
        ) -> str:
            text = json.loads(messages[-1]["content"])["text"]
            field = out_schema.fields[0].name
            if text == "bad" and field == "a":
                attempts.append(field)
                if len(attempts) == 3:
                    malformed.set()
                return "malformed"
            if text == "bad":
                await malformed.wait()
                await asyncio.sleep(0)
                if sibling_result == "timeout":
                    raise httpx2.ReadTimeout("Timed out")
                if sibling_result == "unauthorized":
                    raise httpx2.HTTPStatusError(
                        "Unauthorized",
                        request=httpx2.Request("POST", "https://example.com"),
                        response=httpx2.Response(401),
                    )
            else:
                try:
                    await asyncio.sleep(0.05)
                except asyncio.CancelledError:
                    cancelled.append(field)
                    raise
            return json.dumps({field: text})

        llm = create_autospec(LLM, instance=True)
        llm.generate.side_effect = generate
        model_id = Store.save(PromptOptimizationModel(graph, llm))
        try:
            result = await _predict(model_id, ["bad", "good"])
            if sibling_result != "success":
                assert sorted(cancelled) == ["a", "b"]
            return result
        finally:
            Store.delete(model_id)

    result = asyncio.run(scenario())

    assert len(attempts) == 3
    if sibling_result == "success":
        assert result["status"] == "success"
        assert result["predictions"] == [None, {"a": "good", "b": "good"}]
        assert result["prediction_errors"] == [
            "Failed to get a valid structured response after 3 attempts.",
            None,
        ]
        assert cancelled == []
    else:
        assert result["status"] == "error"
        assert result["error_type"] == (
            "ReadTimeout" if sibling_result == "timeout" else "HTTPStatusError"
        )
        assert "predictions" not in result
        assert sorted(cancelled) == ["a", "b"]
