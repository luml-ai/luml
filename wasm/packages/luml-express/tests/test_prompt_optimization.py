import asyncio
import io
import json
import os
import subprocess
import sys
import tarfile
from importlib.metadata import version
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx2
import pandas as pd
import pytest
from fnnx.runtime import Runtime

from luml_express.prompt_optimization import (
    Field,
    Gate,
    Graph,
    InputNode,
    OllamaProvider,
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
    assert [name for name in files if name.endswith(".py")] == [
        "variant_artifacts/__pyfunc__.py"
    ]
    assert b"class Graph:" not in files["variant_artifacts/__pyfunc__.py"]
    assert not any(name.endswith((".pkl", ".pickle")) for name in files)
    return {
        name: json.loads(data) for name, data in files.items() if name.endswith(".json")
    }


@pytest.fixture
def requests(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, str | None]]:
    calls = []

    async def post(
        self: httpx2.AsyncClient,
        url: str,
        *,
        json: dict[str, Any],
        headers: dict[str, str],
        **kwargs: Any,
    ) -> httpx2.Response:
        calls.append((url, json["model"], headers.get("Authorization")))
        response_format = json.get("response_format")
        if response_format:
            fields = response_format["json_schema"]["schema"]["properties"]
        else:
            fields = (json.get("format") or {}).get("properties", {})
        if not fields:
            content = "Answer briefly"
        elif "score" in fields:
            content = '{"score":5}'
        elif "classification" in fields:
            content = '{"classification":"pass"}'
        else:
            content = '{"result":"ok"}'
        message = {"content": content}
        response = {"message": message}
        if url.endswith("/v1/chat/completions"):
            response = {"choices": [response] * json.get("n", 1)}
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
    assert [call[1] for call in requests] == ["teacher", "student"]
    inputs = {"text": "test"}
    assert asyncio.run(model.predict(inputs)) == {"result": "ok"}
    path = tmp_path / "prompt.luml"
    artifact = model.save(path)
    assert artifact == path.read_bytes()
    assert b"teacher-key" not in artifact and b"student-key" not in artifact
    files = contents(artifact)
    manifest = files["manifest.json"]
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
    subprocess.run(
        [
            "uv",
            "run",
            "--frozen",
            "--no-dev",
            "--no-editable",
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
for name in ("falcon", "optuna", "pandas", "luml"):
    assert name not in sys.modules and find_spec(name) is None, name
assert "luml_express.worker" not in sys.modules
""",
            str(path),
        ],
        env={**os.environ, "UV_PROJECT_ENVIRONMENT": str(tmp_path / "runtime")},
        cwd=Path(__file__).resolve().parents[1],
        check=True,
    )


def test_ollama_zero_shot_roundtrip(
    requests: list[tuple[str, str, str | None]], tmp_path: Path
) -> None:
    student = OllamaProvider(base_url="http://example.test", model="local")
    model = asyncio.run(
        PromptOptimizationModel.fit(
            None, processor_graph(), student=student, teacher=student
        )
    )
    path = tmp_path / "ollama.luml"
    config = contents(model.save(path))["variant_config.json"]["extra_values"]
    assert config["api_format"] == "ollama"
    assert config["base_url"] == "http://example.test"
    assert requests == [("http://example.test/api/chat", "local", None)]
    runtime = Runtime(str(path))
    result = runtime.compute(
        {"in": {"text": "hello"}}, {"base_url": "http://other.test"}
    )
    assert result == {"out": {"result": "ok"}}
    assert requests[-1] == ("http://other.test/api/chat", "local", None)


def test_training_with_judge_and_different_providers(
    requests: list[tuple[str, str, str | None]], tmp_path: Path
) -> None:
    data = pd.DataFrame({"text": ["row"] * 64, "result": ["ok"] * 64})
    graph = processor_graph()
    model = asyncio.run(
        PromptOptimizationModel.fit(
            data,
            graph,
            student=OllamaProvider(model="local"),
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
    assert requests[-1] == ("http://localhost:11434/api/chat", "local", None)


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


def test_worker_training_matches_python_and_keeps_layout(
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
    provider = {"providerId": "openAi", "providerSettings": {"apiKey": "test-key"}}
    task_spec = {
        "data": layout,
        "settings": {
            "teacher": {**provider, "modelId": "teacher"},
            "student": {**provider, "modelId": "student"},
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
        native = contents(fit_model().save(graph_layout=layout))
        assert worker == native
        assert worker["meta.json"][0]["payload"] == layout
        assert b"test-key" not in reply["model"]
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


def test_invalid_openai_settings_are_rejected() -> None:
    with pytest.raises(ValueError, match="API key"):
        OpenAIProvider(api_key=" ")
    with pytest.raises(ValueError, match="model"):
        OpenAIProvider(api_key="key", model="")
    with pytest.raises(ValueError, match="max_parallel_requests"):
        OpenAIProvider(api_key="key", max_parallel_requests=0)


@pytest.mark.parametrize(
    "base_url",
    ["file:///tmp", "https://user:pass@example.com", "https://example.com?token=abc"],
)
def test_ollama_rejects_non_http_or_credential_urls(base_url: str) -> None:
    with pytest.raises(ValueError, match="base URL"):
        OllamaProvider(base_url=base_url)
