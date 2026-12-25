import asyncio
import io
import json
import os
import subprocess
import sys
import tarfile
import zipfile
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx2
import pandas as pd
import pytest
from fnnx.runtime import Runtime

from luml_express.prompt_optimization import (
    AnthropicProvider,
    Field,
    Gate,
    Graph,
    InputNode,
    OpenAIProvider,
    OutputNode,
    Processor,
    PromptOptimizationModel,
)
from luml_express.worker import Store, invoke


def processor_graph(text_type: str = "string", result_type: str = "string") -> Graph:
    graph = Graph()
    text, result = Field("text", text_type), Field("result", result_type)
    entry = InputNode([text])
    processor = Processor([text], [result])
    processor.hint = "Reply ok"
    exit_node = OutputNode([result])
    graph.add_node(entry, "in")
    graph.add_node(processor, "process")
    graph.add_node(exit_node, "out")
    graph.connect(entry, "text", processor, "text")
    graph.connect(processor, "result", exit_node, "result")
    return graph


def contents(artifact: bytes) -> dict[str, Any]:
    with tarfile.open(fileobj=io.BytesIO(artifact)) as archive:
        files = {}
        for member in archive:
            if member.isfile():
                stream = archive.extractfile(member)
                assert stream is not None
                files[member.name] = stream.read()
    # The SDK generates new metadata and attachment IDs on every export.
    (meta_name,) = [name for name in files if name.startswith("meta-")]
    (entry,) = json.loads(files.pop(meta_name))
    assert entry["producer_tags"] == ["dataforce.studio::model_card:v1"]
    card = files[f"meta_artifacts/{entry['id']}/model_card.zip"]
    with zipfile.ZipFile(io.BytesIO(card)) as bundle:
        html = bundle.read("index.html").decode()
    assert 'data-luml-theme="auto"' in html
    assert "Prompt optimization" in html and "<script src=" not in html
    assert "teacher-key" not in html and "student-key" not in html
    layout = json.loads(files["meta.json"])[0]["payload"]
    assert html.count('class="node"') == len(layout["nodes"])
    assert html.count('class="edge"') == len(layout["edges"])
    assert [name for name in files if name.endswith(".py")] == [
        "variant_artifacts/__pyfunc__.py"
    ]
    assert b"class Graph:" not in files["variant_artifacts/__pyfunc__.py"]
    assert not any(name.endswith((".pkl", ".pickle")) for name in files)
    result = {
        name: json.loads(data) for name, data in files.items() if name.endswith(".json")
    }
    result["index.html"] = html
    return result


@pytest.fixture
def requests(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, str | None]]:
    monkeypatch.delenv("LUML_LLM_BASE_URL", raising=False)
    calls = []

    async def post(
        self: httpx2.AsyncClient,
        url: str,
        *,
        json: dict[str, Any],
        headers: dict[str, str],
        **kwargs: Any,
    ) -> httpx2.Response:
        auth = headers.get("Authorization") or headers.get("x-api-key")
        calls.append((url, json["model"], auth))
        response_format = json.get("response_format")
        if response_format:
            fields = response_format["json_schema"]["schema"]["properties"]
        else:
            output_format = json.get("output_config", {}).get("format", {})
            fields = output_format.get("schema", {}).get("properties", {})
        if not fields:
            content = "Answer briefly"
        elif "score" in fields:
            content = '{"score":5}'
        elif "classification" in fields:
            content = '{"classification":"pass"}'
        else:
            content = '{"result":"ok"}'
        if url.endswith("/messages"):
            assert headers["anthropic-version"] == "2023-06-01"
            assert "anthropic-dangerous-direct-browser-access" not in headers
            assert "Authorization" not in headers
            assert json["max_tokens"] > 0 and "n" not in json
            assert all(m["role"] != "system" for m in json["messages"])
            if "result" in fields:
                assert json["system"]
            response = {"content": [{"type": "text", "text": content}]}
        else:
            assert url.endswith("/chat/completions")
            assert "x-api-key" not in headers
            choice = {"message": {"content": content}}
            response = {"choices": [choice] * json.get("n", 1)}
        return httpx2.Response(200, json=response, request=httpx2.Request("POST", url))

    monkeypatch.setattr(httpx2.AsyncClient, "post", post)
    return calls


def fit_model() -> PromptOptimizationModel:
    return asyncio.run(
        PromptOptimizationModel.fit(
            pd.DataFrame({"text": ["train"], "result": ["ok"]}),
            processor_graph(),
            teacher=OpenAIProvider(api_key="teacher-key", model="teacher"),
            student=OpenAIProvider(api_key="student-key", model="student"),
            task_description="Reply ok",
            evaluation_mode="Exact match",
        )
    )


def test_trained_graph_and_rotating_secret(
    requests: list[tuple[str, str, str | None]], tmp_path: Path
) -> None:
    model = fit_model()
    assert [call[1] for call in requests] == ["teacher", "teacher"]
    inputs = {"text": "test"}
    assert asyncio.run(model.predict(inputs)) == {"result": "ok"}
    assert requests[-1][1] == "student"
    path = tmp_path / "prompt.luml"
    artifact = model.save(path)
    assert artifact == path.read_bytes()
    assert b"teacher-key" not in artifact and b"student-key" not in artifact
    files = contents(artifact)
    manifest = files["manifest.json"]
    assert "schema" not in manifest
    assert manifest["env_vars"] == []
    assert manifest["producer_tags"] == ["dataforce.studio::prompt_optimization:v1"]
    (secret,) = manifest["dynamic_attributes"]
    assert secret["name"] == "api_key" and "default_value" not in secret
    assert "dataforce.studio::runtime_secret:v1" in secret["tags"]
    deps = files["env.json"]["python3::conda_pip"]["dependencies"]
    assert {dep["package"] for dep in deps} == {
        f"fnnx=={version('fnnx')}",
        f"luml-express[prompt-opt]=={version('luml-express')}",
    }
    config = files["variant_config.json"]["extra_values"]
    assert config["api_format"] == "openai"
    assert config["model"] == "student"
    assert config["base_url"] == "https://api.openai.com"
    process = config["graph"]["nodes"][1]["kwargs"]
    assert process["instruction"] == "Answer briefly"
    assert json.loads(process["examples"][0]["input"]) == {"text": "train"}
    (entry,) = files["meta.json"]
    assert "dataforce.studio/prompt-fusion::graph_fe_def:v1" in entry["producer_tags"]
    assert entry["model"] == "student" and entry["provider"] == "openai"
    assert [node["data"]["type"] for node in entry["payload"]["nodes"]] == [
        "input",
        "processor",
        "output",
    ]
    assert len(entry["payload"]["edges"]) == 2

    runtime = Runtime(str(path))
    with pytest.raises(ValueError, match="API key"):
        runtime.compute({"in": inputs}, {})
    for key in ("first", "rotated"):
        out = asyncio.run(
            runtime.compute_async({"in": inputs}, {"api_key": key, "model": "other"})
        )
        assert out == {"out": {"result": "ok"}}
        assert requests[-1] == (
            "https://api.openai.com/v1/chat/completions",
            "student",
            f"Bearer {key}",
        )


def test_default_card_uses_ui_field_types_for_python_aliases(
    requests: list[tuple[str, str, str | None]],
) -> None:
    provider = OpenAIProvider(api_key="test-key")
    model = asyncio.run(
        PromptOptimizationModel.fit(
            None, processor_graph("str", "int"), teacher=provider, student=provider
        )
    )
    layout = contents(model.save())["meta.json"][0]["payload"]
    assert [
        [field["type"] for field in node["data"]["fields"]] for node in layout["nodes"]
    ] == [["string"], ["string", "integer"], ["integer"]]


def test_runtime_extra_alone_runs_saved_graph(
    requests: list[tuple[str, str, str | None]], tmp_path: Path
) -> None:
    path = tmp_path / "prompt.luml"
    fit_model().save(path)
    custom_path = tmp_path / "custom.luml"
    PromptOptimizationModel(
        processor_graph(),
        AnthropicProvider(model="test", base_url="https://example.test"),
    ).save(custom_path)
    subprocess.run(
        [
            "uv",
            "run",
            "--frozen",
            "--no-dev",
            "--no-editable",
            "--reinstall-package",
            "luml-express",
            "--extra",
            "prompt-opt",
            "--python",
            sys.executable,
            "python",
            "-I",
            "-c",
            """
import sys
from importlib.util import find_spec
from unittest.mock import patch

from fnnx.runtime import Runtime

runtime = Runtime(sys.argv[1])
with patch("httpx2.AsyncClient.post") as post:
    from httpx2 import Request, Response
    post.return_value = Response(200, request=Request("POST", "https://example.com"),
        json={"choices": [{"message": {"content": '{"result":"ok"}'}}]})
    result = runtime.compute({"in": {"text": "hi"}}, {"api_key": "test"})
    assert result == {"out": {"result": "ok"}}
    post.return_value = Response(200, request=Request("POST", "https://example.test"),
        json={"content": [{"type": "text", "text": '{"result":"ok"}'}]})
    result = Runtime(sys.argv[2]).compute({"in": {"text": "hi"}}, {})
    assert result == {"out": {"result": "ok"}}
for name in ("falcon", "optuna", "pandas", "luml"):
    assert name not in sys.modules and find_spec(name) is None, name
assert "luml_express.worker" not in sys.modules
""",
            str(path),
            str(custom_path),
        ],
        env={**os.environ, "UV_PROJECT_ENVIRONMENT": str(tmp_path / "runtime")},
        cwd=Path(__file__).resolve().parents[1],
        check=True,
    )


@pytest.mark.parametrize(
    ("provider", "api_format", "route", "auth"),
    [
        (OpenAIProvider, "openai", "chat/completions", "Bearer rotated"),
        (AnthropicProvider, "anthropic", "messages", "rotated"),
    ],
)
def test_custom_roundtrip(
    provider: type[OpenAIProvider] | type[AnthropicProvider],
    api_format: str,
    route: str,
    auth: str,
    requests: list[tuple[str, str, str | None]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    student = provider(base_url="https://example.test/proxy/v1/", model="local")
    model = asyncio.run(
        PromptOptimizationModel.fit(
            None, processor_graph(), student=student, teacher=student
        )
    )
    path = tmp_path / "custom.luml"
    files = contents(model.save(path))
    config = files["variant_config.json"]["extra_values"]
    assert config["api_format"] == api_format
    assert config["base_url"] == "https://example.test/proxy/v1"
    assert files["meta.json"][0]["provider"] == "custom"
    (secret,) = files["manifest.json"]["dynamic_attributes"]
    assert secret["name"] == "api_key"
    assert "dataforce.studio::runtime_secret:v1" in secret["tags"]
    (env,) = files["manifest.json"]["env_vars"]
    assert env["name"] == "LUML_LLM_BASE_URL"
    assert env["default_value"] == config["base_url"]
    assert "dataforce.studio::runtime_secret:v1" not in (env.get("tags") or [])
    assert requests == [(f"https://example.test/proxy/v1/{route}", "local", None)]
    runtime = Runtime(str(path))
    inputs = {"in": {"text": "hello"}}
    overrides = {"base_url": "https://untrusted.test", "model": "other"}
    assert runtime.compute(inputs, overrides) == {"out": {"result": "ok"}}
    assert requests[-1] == requests[0]
    monkeypatch.setenv("LUML_LLM_BASE_URL", "http://other.test:8080")
    runtime.compute(inputs, {**overrides, "api_key": "rotated"})
    assert requests[-1] == (f"http://other.test:8080/v1/{route}", "local", auth)
    monkeypatch.setenv("LUML_LLM_BASE_URL", "https://gateway.test/api/v2/")
    runtime.compute(inputs, {"api_key": "rotated"})
    assert requests[-1] == (f"https://gateway.test/api/v2/{route}", "local", auth)
    monkeypatch.setenv("LUML_LLM_BASE_URL", "https://user:pass@example.test")
    with pytest.raises(ValueError, match="base URL"):
        runtime.compute(inputs, {"api_key": "rotated"})
    assert len(requests) == 4


@pytest.mark.parametrize(
    ("provider", "endpoint", "prefix"),
    [
        (OpenAIProvider, "https://api.openai.com/v1/chat/completions", "Bearer "),
        (AnthropicProvider, "https://api.anthropic.com/v1/messages", ""),
    ],
)
def test_fixed_provider_ignores_url_overrides(
    provider: type[OpenAIProvider] | type[AnthropicProvider],
    endpoint: str,
    prefix: str,
    requests: list[tuple[str, str, str | None]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LUML_LLM_BASE_URL", "https://override.test")
    client = provider(api_key="training-key", model="fixed")
    model = asyncio.run(
        PromptOptimizationModel.fit(
            None, processor_graph(), student=client, teacher=client
        )
    )
    assert requests == [(endpoint, "fixed", f"{prefix}training-key")]
    path = tmp_path / "fixed.luml"
    artifact = model.save(path)
    assert b"training-key" not in artifact
    manifest = contents(artifact)["manifest.json"]
    assert not manifest["env_vars"]
    (secret,) = manifest["dynamic_attributes"]
    assert secret["name"] == "api_key" and "default_value" not in secret
    assert "dataforce.studio::runtime_secret:v1" in secret["tags"]
    runtime = Runtime(str(path))
    inputs = {"in": {"text": "hello"}}
    with pytest.raises(ValueError, match="API key"):
        runtime.compute(inputs, {})
    for key in ("first", "rotated"):
        runtime.compute(inputs, {"api_key": key, "base_url": "https://other.test"})
        assert requests[-1] == (endpoint, "fixed", f"{prefix}{key}")


def test_training_with_judge_and_different_providers(
    requests: list[tuple[str, str, str | None]], tmp_path: Path
) -> None:
    data = pd.DataFrame({"text": ["row"] * 64, "result": ["ok"] * 64})
    graph = processor_graph()
    model = asyncio.run(
        PromptOptimizationModel.fit(
            data,
            graph,
            student=AnthropicProvider(model="local", base_url="http://localhost:8000"),
            teacher=OpenAIProvider(api_key="teacher-key", model="judge"),
            evaluation_mode="LLM-as-a-judge",
            criteria_list=["Correctness"],
        )
    )
    assert {model_id for _, model_id, _ in requests} == {"local", "judge"}
    assert graph.nodes["process"]._instruction is None
    path = tmp_path / "prompt.luml"
    artifact = model.save(path)
    assert b"teacher-key" not in artifact
    assert Runtime(str(path)).compute({"in": {"text": "test"}}, {}) == {
        "out": {"result": "ok"}
    }
    assert requests[-1] == ("http://localhost:8000/v1/messages", "local", None)


def test_gate_keeps_routes_and_card_handles(
    requests: list[tuple[str, str, str | None]], tmp_path: Path
) -> None:
    graph = Graph()
    text = Field("text", "string")
    entry = InputNode([text])
    gate = Gate(text, ["pass", "rewrite"])
    process = Processor([text], [Field("result", "string")])
    end = OutputNode([Field("result", "string")])
    for node in (entry, gate, process, end):
        graph.add_node(node)
    graph.connect(entry, "text", gate, "text")
    graph.connect(gate, "pass", end, "result")
    graph.connect(gate, "rewrite", process, "text")
    graph.connect(process, "result", end, "result")
    provider = OpenAIProvider(api_key="test-key")
    model = asyncio.run(
        PromptOptimizationModel.fit(None, graph, student=provider, teacher=provider)
    )
    path = tmp_path / "gate.luml"
    layout = contents(model.save(path))["meta.json"][0]["payload"]
    fields = layout["nodes"][1]["data"]["fields"]
    assert [f["value"] for f in fields if f["variant"] == "condition"] == [
        "pass",
        "rewrite",
    ]
    assert layout["edges"][1]["sourceField"] == fields[1]["id"]
    result = Runtime(str(path)).compute(
        {"in": {"text": "unchanged"}}, {"api_key": "test"}
    )
    assert result == {"out": {"result": "unchanged"}}


@pytest.mark.parametrize("provider_id", ["openAi", "anthropic", "custom"])
def test_worker_training_matches_python_and_keeps_layout(
    provider_id: str,
    requests: list[tuple[str, str, str | None]],
) -> None:
    text = {"id": "a", "value": "text", "variant": "input"}
    result = {"id": "b", "value": "result", "variant": "output"}
    layout = {
        "nodes": [
            {"id": "in", "data": {"type": "input", "fields": [text]}},
            {
                "id": "process",
                "position": {"x": 400, "y": 123},
                "data": {
                    "type": "processor",
                    "hint": "Reply ok",
                    "fields": [text, result],
                },
            },
            {"id": "out", "data": {"type": "output", "fields": [result]}},
        ],
        "edges": [
            {
                "id": "1",
                "sourceNode": "in",
                "sourceField": "a",
                "targetNode": "process",
                "targetField": "a",
            },
            {
                "id": "2",
                "sourceNode": "process",
                "sourceField": "b",
                "targetNode": "out",
                "targetField": "b",
            },
        ],
    }
    settings = {"apiKey": "test-key"}
    if provider_id == "custom":
        settings.update(apiBase="https://gateway.test", apiFormat="openai")
        student = OpenAIProvider(
            model="student", api_key="test-key", base_url=settings["apiBase"]
        )
    else:
        settings["apiBase"] = "https://ignored.test"
        provider = OpenAIProvider if provider_id == "openAi" else AnthropicProvider
        student = provider(model="student", api_key="test-key")
    teacher = AnthropicProvider(model="teacher", api_key="teacher-key")
    task_spec = {
        "data": layout,
        "settings": {
            "teacher": {
                "providerId": "anthropic",
                "modelId": "teacher",
                "providerSettings": {"apiKey": "teacher-key"},
            },
            "student": {
                "providerId": provider_id,
                "modelId": "student",
                "providerSettings": settings,
            },
            "evaluationMode": "Exact match",
            "criteriaList": [],
            "taskDescription": "Reply ok",
            "inputs": ["text"],
            "outputs": ["result"],
        },
        "trainingData": {"text": ["train"], "result": ["ok"]},
    }
    reply = asyncio.run(
        invoke(
            "/prompt_optimization/train",
            SimpleNamespace(to_py=lambda: {"task_spec": task_spec}),
            debug=True,
        )
    )
    assert reply is not None
    try:
        worker = contents(reply["model"])
        native = asyncio.run(
            PromptOptimizationModel.fit(
                pd.DataFrame(task_spec["trainingData"]),
                processor_graph(),
                teacher=teacher,
                student=student,
                task_description="Reply ok",
                evaluation_mode="Exact match",
            )
        )
        assert worker == contents(native.save(graph_layout=layout))
        assert worker["meta.json"][0]["payload"] == layout
        assert b"test-key" not in reply["model"]
        assert b"teacher-key" not in reply["model"]
    finally:
        Store.delete(reply["model_id"])


def test_invalid_training_inputs_fail_before_provider_calls(
    requests: list[tuple[str, str, str | None]],
) -> None:
    student = OpenAIProvider(api_key="test-key")
    with pytest.raises(ValueError, match="input"):
        asyncio.run(
            PromptOptimizationModel.fit(None, Graph(), student=student, teacher=student)
        )
    with pytest.raises(ValueError, match="result"):
        asyncio.run(
            PromptOptimizationModel.fit(
                pd.DataFrame({"text": ["hi"]}),
                processor_graph(),
                teacher=student,
                student=student,
                evaluation_mode="Exact match",
            )
        )
    assert not requests


@pytest.mark.parametrize("provider", [OpenAIProvider, AnthropicProvider])
def test_invalid_provider_settings_are_rejected(
    provider: type[OpenAIProvider] | type[AnthropicProvider],
) -> None:
    with pytest.raises(ValueError, match="API key"):
        provider(api_key=" ")
    with pytest.raises(ValueError, match="model"):
        provider(api_key="key", model="")
    with pytest.raises(ValueError, match="model"):
        provider(base_url="https://example.test")
    with pytest.raises(ValueError, match="max_parallel_requests"):
        provider(api_key="key", max_parallel_requests=0)


@pytest.mark.parametrize(
    "base_url",
    [
        "",
        "file:///tmp",
        "https://user:pass@example.com",
        "https://example.com?token=abc",
        "https://example.com#fragment",
        "https://bad host",
        "https://example.com:bad",
    ],
)
def test_custom_rejects_invalid_or_credential_urls(base_url: str) -> None:
    with pytest.raises(ValueError, match="base URL"):
        AnthropicProvider(base_url=base_url, model="test")


def test_both_providers_share_the_lower_limit_during_training_only(
    requests: list[tuple[str, str, str | None]], monkeypatch: pytest.MonkeyPatch
) -> None:
    active = peak = 0
    respond = httpx2.AsyncClient.post

    async def post(
        self: httpx2.AsyncClient, url: str, **kwargs: Any
    ) -> httpx2.Response:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        try:
            await asyncio.sleep(0)
            return await respond(self, url, **kwargs)
        finally:
            active -= 1

    monkeypatch.setattr(httpx2.AsyncClient, "post", post)
    teacher = AnthropicProvider("key", "teacher", max_parallel_requests=1)
    student = OpenAIProvider("key", "student", max_parallel_requests=4)

    async def train_and_predict() -> None:
        model = await PromptOptimizationModel.fit(
            pd.DataFrame({"text": ["row"] * 64, "result": ["ok"] * 64}),
            processor_graph(),
            student=student,
            teacher=teacher,
            evaluation_mode="LLM-as-a-judge",
            criteria_list=["Correctness"],
            call_budget=64,
        )
        assert {model_id for _, model_id, _ in requests} == {"teacher", "student"}
        assert len(requests) <= 64
        assert peak == 1
        await asyncio.gather(*(model.predict({"text": "test"}) for _ in range(4)))
        assert peak == 4

    asyncio.run(train_and_predict())


@pytest.mark.parametrize("call_budget", [0, -1, True, 2.5])
def test_bad_training_budget_fails_before_requests(
    requests: list[tuple[str, str, str | None]], call_budget: Any
) -> None:
    provider = OpenAIProvider("key")
    with pytest.raises(ValueError, match="call_budget"):
        asyncio.run(
            PromptOptimizationModel.fit(
                None,
                processor_graph(),
                student=provider,
                teacher=provider,
                call_budget=call_budget,
            )
        )
    assert not requests


def test_retries_obey_call_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    async def post(
        self: httpx2.AsyncClient, url: str, **kwargs: Any
    ) -> httpx2.Response:
        nonlocal calls
        calls += 1
        return httpx2.Response(
            429, headers={"Retry-After": "0"}, request=httpx2.Request("POST", url)
        )

    monkeypatch.setattr(httpx2.AsyncClient, "post", post)
    client = AnthropicProvider("key")
    with pytest.raises(ValueError, match="call budget"):
        asyncio.run(
            PromptOptimizationModel.fit(
                None, processor_graph(), student=client, teacher=client, call_budget=2
            )
        )
    assert calls == 2


def test_batched_proposal_retry_counts_every_completion(
    requests: list[tuple[str, str, str | None]], monkeypatch: pytest.MonkeyPatch
) -> None:
    respond = httpx2.AsyncClient.post
    completions: list[int] = []

    async def post(
        self: httpx2.AsyncClient, url: str, **kwargs: Any
    ) -> httpx2.Response:
        count = kwargs["json"].get("n", 1)
        completions.append(count)
        if count == 2 and completions.count(2) == 1:
            return httpx2.Response(
                429, headers={"Retry-After": "0"}, request=httpx2.Request("POST", url)
            )
        return await respond(self, url, **kwargs)

    monkeypatch.setattr(httpx2.AsyncClient, "post", post)
    with pytest.raises(ValueError, match="Insufficient call budget"):
        asyncio.run(
            PromptOptimizationModel.fit(
                pd.DataFrame({"text": ["a", "b"], "result": ["ok", "ok"]}),
                processor_graph(),
                teacher=OpenAIProvider("key", "teacher"),
                student=OpenAIProvider("key", "student"),
                evaluation_mode="Exact match",
                call_budget=7,
            )
        )
    assert completions.count(2) == 2
    assert sum(completions) <= 7


def test_small_judged_dataset_requires_criteria(
    requests: list[tuple[str, str, str | None]],
) -> None:
    provider = OpenAIProvider("key")
    with pytest.raises(ValueError, match="evaluation criteria"):
        asyncio.run(
            PromptOptimizationModel.fit(
                pd.DataFrame({"text": ["row"], "result": ["ok"]}),
                processor_graph(),
                teacher=provider,
                student=provider,
                evaluation_mode="LLM-as-a-judge",
            )
        )
    assert not requests


def test_small_training_set_cannot_replace_an_equally_good_graph(
    requests: list[tuple[str, str, str | None]],
) -> None:
    graph = processor_graph()
    graph.nodes["process"].set_instruction("Original")
    model = asyncio.run(
        PromptOptimizationModel.fit(
            pd.DataFrame({"text": ["first", "second"], "result": ["ok", "ok"]}),
            graph,
            teacher=OpenAIProvider("key", "teacher"),
            student=OpenAIProvider("key", "student"),
            evaluation_mode="Exact match",
        )
    )
    assert model.graph.to_dict() == graph.to_dict()
    assert {model_id for _, model_id, _ in requests} == {"teacher", "student"}


def test_search_rejects_an_insufficient_budget_before_billing(
    requests: list[tuple[str, str, str | None]],
) -> None:
    provider = AnthropicProvider("key")
    with pytest.raises(ValueError, match="Insufficient call budget"):
        asyncio.run(
            PromptOptimizationModel.fit(
                pd.DataFrame({"text": ["a", "b"], "result": ["ok", "ok"]}),
                processor_graph(),
                teacher=provider,
                student=provider,
                evaluation_mode="Exact match",
                call_budget=5,
            )
        )
    assert not requests


def test_embedded_graph_preserves_positions_and_escapes_labels() -> None:
    from luml_express.prompt_optimization._card import graph_card
    from luml_express.prompt_optimization.serialization import _graph_layout

    layout = _graph_layout(processor_graph())
    node = layout["nodes"][0]
    node["position"] = {"x": -50, "y": -100}
    node["data"]["label"] = "<input>"
    node["data"]["fields"][0]["value"] = '<b>"text"</b>'
    node["data"]["hint"] = "private hint"
    html = graph_card(layout).build()

    assert "&lt;input&gt;" in html and "<input>" not in html
    assert "&lt;b&gt;&quot;text&quot;&lt;/b&gt;" in html
    assert "private hint" not in html
    assert 'style="left:412px;top:232px"' in html
    assert 'class="edge" d="M272 86' in html
    assert 'data-source="0" data-target="1"' in html
    assert html.count('id="graph-tools"') == 1
    assert 'aria-label="Fit graph"' in html and 'aria-label="Reset layout"' in html
    assert "pointermove" in html and "<script src=" not in html


def test_embedded_graph_keeps_connections_visible_between_stacked_nodes() -> None:
    from luml_express.prompt_optimization._card import graph_card
    from luml_express.prompt_optimization.serialization import _graph_layout

    layout = _graph_layout(processor_graph())
    layout["nodes"][1]["position"] = {"x": 50, "y": 300}
    html = graph_card(layout).build()

    # The input ends at y=112 and the processor starts at y=232.
    assert "H16" in html and "V172" in html
    assert html.count('class="edge"') == 2
