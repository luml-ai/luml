import copy
import json
import tarfile
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import numpy as np
import pytest

transformers = pytest.importorskip("transformers")
torch = pytest.importorskip("torch")
from concurrent.futures import ThreadPoolExecutor  # noqa: E402

from fnnx.runtime import Runtime  # noqa: E402
from fnnx.variants.pyfunc import Context  # noqa: E402

from luml.integrations.transformers import save_transformers  # noqa: E402
from luml.integrations.transformers.packaging._templates.pyfunc import (  # noqa: E402
    TransformersFunc,
    load_pipeline,
    resolve_device,  # noqa: E402
)
from tests.conftest import LocalProject  # noqa: E402
from tests.integrations._utils import _run  # noqa: E402

pytest_plugins = ["tests.integrations._transformers_fixtures"]


@pytest.mark.parametrize(
    "task",
    [
        "text-classification",
        "zero-shot-classification",
        "text-generation",
        "summarization",
        "translation",
        "feature-extraction",
        "token-classification",
        "question-answering",
        "fill-mask",
    ],
)
def test_families_offline_fresh_environment(
    tiny_pipeline: Callable[..., Any], tmp_path: Path, task: str
) -> None:
    pipe = tiny_pipeline(task)
    text = "hello [MASK]" if task == "fill-mask" else "hello world"
    inputs = (
        {"payload": {"question": "hello", "context": "hello world"}}
        if task == "question-answering"
        else {"payload": [text]}
        if task in ("token-classification", "fill-mask")
        else {"text": np.array([text])}
    )
    parameters = (
        {"max_new_tokens": 2, "do_sample": False}
        if task in ("text-generation", "summarization", "translation")
        else {"candidate_labels": ["good", "bad"]}
        if task == "zero-shot-classification"
        else {}
    )
    raw_input = inputs.get("payload", [text])
    expected = pipe(raw_input, **parameters)
    ref = save_transformers(
        pipe,
        inputs=inputs,
        inference_parameters=parameters,
        path=str(tmp_path / "model.luml"),
        extra_code_modules=None,
    )
    # the fresh worker must not reach a hub, even with no caller environment/cache
    with patch.dict(
        "os.environ",
        {
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "HF_ENDPOINT": "http://127.0.0.1:9",
            "HF_HOME": str(tmp_path / "empty-cache"),
        },
    ):
        actual = _run(ref.path, inputs)
    if task in ("text-classification", "zero-shot-classification"):
        item = expected[0]
        label = item["label"] if task == "text-classification" else item["labels"][0]
        score = item["score"] if task == "text-classification" else item["scores"][0]
        assert actual["y"][0] == label
        np.testing.assert_allclose(actual["y_score"], [score], rtol=1e-5)
    elif task in ("text-generation", "summarization", "translation"):
        item = expected[0][0] if task == "text-generation" else expected[0]
        assert actual["generated_text"] == [next(iter(item.values()))]
    elif task == "feature-extraction":
        np.testing.assert_allclose(
            actual["embedding"], np.mean(expected, axis=(1, 2)), atol=1e-6
        )
    else:
        assert actual["result"] == expected


@pytest.mark.parametrize("task", ["translation", "translation_en_to_fr"])
def test_task_specific_prefix_preserved(
    tiny_pipeline: Callable[..., Any], tmp_path: Path, task: str
) -> None:
    original = tiny_pipeline("translation")
    torch.manual_seed(2)
    original.model = transformers.T5ForConditionalGeneration(
        original.model.config
    ).eval()
    plain = original(["hello"], max_new_tokens=5, do_sample=False)[0][
        "translation_text"
    ]
    original.model.config.task_specific_params = {task: {"prefix": "good good "}}
    pipe = transformers.pipeline(
        task,
        model=original.model,
        tokenizer=original.tokenizer,
        device="cpu",
        max_new_tokens=5,
        do_sample=False,
    )
    assert pipe.prefix == "good good "
    assert "prefix" not in pipe.model.config.task_specific_params[task]
    expected = pipe(["hello"])[0]["translation_text"]
    assert expected != plain
    ref = save_transformers(pipe, inputs=["hello"], path=str(tmp_path / "prefix.luml"))
    runtime = Runtime(ref.path)
    assert runtime.compute({"text": ["hello"]}, {})["generated_text"] == [expected]
    with tarfile.open(ref.path) as archive:
        settings = json.load(archive.extractfile("variant_config.json"))[
            "extra_values"
        ]["settings"]
    assert settings["prefix"] == pipe.prefix
    assert pipe.prefix == "good good "


@pytest.mark.parametrize("task", ["translation", "translation_en_to_fr"])
def test_bare_model_task_specific_config_preserved(
    tiny_pipeline: Callable[..., Any], tmp_path: Path, task: str
) -> None:
    original = tiny_pipeline("translation")
    model = original.model
    model.config.task_specific_params = {task: {"prefix": "good good "}}
    config = model.config
    before = copy.deepcopy(config.to_dict())
    generation_before = copy.deepcopy(model.generation_config.to_dict())
    ref = save_transformers(
        model,
        tokenizer=original.tokenizer,
        task=task,
        inputs=["hello"],
        inference_parameters={"max_new_tokens": 5, "do_sample": False},
        path=str(tmp_path / "bare-prefix.luml"),
    )
    assert model.config is config
    assert model.config.to_dict() == before
    assert model.generation_config.to_dict() == generation_before
    expected = transformers.pipeline(
        task, model=model, tokenizer=original.tokenizer, device="cpu"
    )
    assert expected.prefix == "good good "
    assert Runtime(ref.path).compute({"text": ["hello"]}, {})["generated_text"] == [
        expected(["hello"], max_new_tokens=5, do_sample=False)[0]["translation_text"]
    ]


@pytest.mark.parametrize("source", ["pipeline", "model"])
def test_generation_warning_settings_preserved(
    tiny_pipeline: Callable[..., Any], tmp_path: Path, source: str
) -> None:
    original = tiny_pipeline("text-generation")
    if source == "model":
        original.model.generation_config.temperature = 0.7
        original.model.generation_config.do_sample = False
    pipe = transformers.pipeline(
        "text-generation",
        model=original.model,
        tokenizer=original.tokenizer,
        device="cpu",
        max_new_tokens=2,
        do_sample=False,
    )
    assert pipe.generation_config.temperature == 0.7
    model_before = copy.deepcopy(pipe.model.generation_config.to_dict())
    pipeline_before = copy.deepcopy(pipe.generation_config.to_dict())
    expected = pipe(["hello"])[0][0]["generated_text"]
    ref = save_transformers(
        pipe, inputs=["hello"], path=str(tmp_path / "generation.luml")
    )
    actual = Runtime(ref.path).compute({"text": ["hello"]}, {})
    assert actual["generated_text"] == [expected]
    assert pipe.model.generation_config.to_dict() == model_before
    assert pipe.generation_config.to_dict() == pipeline_before
    with tarfile.open(ref.path) as archive:
        saved = json.load(
            archive.extractfile(
                "variant_artifacts/extra_files/model/generation_config.json"
            )
        )
    saved_config = transformers.GenerationConfig.from_dict(saved)
    assert saved_config.temperature == 0.7
    assert saved_config.do_sample is False


@pytest.mark.parametrize(
    ("task", "parameters"),
    [
        ("text-generation", {"return_full_text": False, "temperature": 1.0}),
        ("translation", {"return_tensors": False}),
    ],
)
def test_generation_return_type_defaults(
    tiny_pipeline: Callable[..., Any], tmp_path: Path, task: str, parameters: dict
) -> None:
    original = tiny_pipeline(task)
    pipe = transformers.pipeline(
        task,
        model=original.model,
        tokenizer=original.tokenizer,
        device="cpu",
        max_new_tokens=2,
        do_sample=False,
        **parameters,
    )
    defaults = copy.deepcopy(pipe._postprocess_params)
    expected = pipe(["hello"])[0]
    expected = (
        expected[0]["generated_text"]
        if task == "text-generation"
        else expected["translation_text"]
    )
    ref = save_transformers(
        pipe, inputs=["hello"], path=str(tmp_path / "defaults.luml")
    )
    assert Runtime(ref.path).compute({"text": ["hello"]}, {})["generated_text"] == [
        expected
    ]
    assert pipe._postprocess_params == defaults


@pytest.mark.parametrize(
    "parameters", [{"return_all_scores": True}, {"top_k": None}, {"top_k": 2}]
)
def test_classification_returns_highest_score(
    tiny_pipeline: Callable[..., Any], tmp_path: Path, parameters: dict
) -> None:
    original = tiny_pipeline("text-classification")
    with torch.no_grad():
        original.model.classifier.weight.zero_()
        original.model.classifier.bias.copy_(torch.tensor([0.0, 5.0]))
    pipe = transformers.pipeline(
        "text-classification",
        model=original.model,
        tokenizer=original.tokenizer,
        device="cpu",
        **parameters,
    )
    expected = max(pipe(["hello"])[0], key=lambda item: item["score"])
    assert expected["label"] == "LABEL_1"
    ref = save_transformers(pipe, inputs=["hello"], path=str(tmp_path / "scores.luml"))
    actual = Runtime(ref.path).compute({"text": ["hello"]}, {})
    assert actual["y"].tolist() == [expected["label"]]
    np.testing.assert_allclose(actual["y_score"], [expected["score"]], rtol=1e-5)


def test_slow_t5_tokenizer_preserved_offline_fresh_environment(
    tiny_t5_pipeline: Any,  # noqa: ANN401
    tmp_path: Path,
) -> None:
    from importlib.metadata import version

    pipe = tiny_t5_pipeline
    texts = ["hello world"]
    expected = pipe(texts)[0]["translation_text"]
    tokenizer_before = copy.deepcopy(pipe.tokenizer.init_kwargs)
    with patch.dict(
        "os.environ",
        {
            "HF_HUB_OFFLINE": "1",
            "TRANSFORMERS_OFFLINE": "1",
            "HF_ENDPOINT": "http://127.0.0.1:9",
            "HF_HOME": str(tmp_path / "empty-cache"),
        },
    ):
        ref = save_transformers(
            pipe,
            inputs=texts,
            path=str(tmp_path / "t5.luml"),
            extra_code_modules=None,
        )
        assert _run(ref.path, {"text": texts})["generated_text"] == [expected]
        extracted = tmp_path / "extracted"
        with tarfile.open(ref.path) as archive:
            archive.extractall(extracted, filter="data")
            env = json.load(archive.extractfile("env.json"))
        settings = json.loads((extracted / "variant_config.json").read_text())[
            "extra_values"
        ]["settings"]
        loaded = load_pipeline(
            str(extracted / "variant_artifacts/extra_files/model"), settings, "cpu"
        )
    assert type(loaded.tokenizer) is transformers.T5Tokenizer
    assert loaded.tokenizer.legacy is True
    assert loaded.tokenizer.model_max_length == 48
    assert loaded.tokenizer.padding_side == "left"
    assert loaded.tokenizer.clean_up_tokenization_spaces is False
    assert loaded.tokenizer._extra_ids == 0
    assert loaded.tokenizer(texts) == pipe.tokenizer(texts)
    assert pipe.tokenizer.init_kwargs == tokenizer_before
    assert f"sentencepiece=={version('sentencepiece')}" in json.dumps(env)
    assert "protobuf" not in json.dumps(env)


def test_marian_tokenizer_dependencies_fresh_environment(
    tiny_marian_pipeline: Any,  # noqa: ANN401
    tmp_path: Path,
) -> None:
    from importlib.metadata import version

    pipe = tiny_marian_pipeline
    expected = pipe(["hello world"])[0]["translation_text"]
    ref = save_transformers(
        pipe,
        inputs=["hello world"],
        path=str(tmp_path / "marian.luml"),
        extra_code_modules=None,
    )
    with tarfile.open(ref.path) as archive:
        env = json.load(archive.extractfile("env.json"))
    for package in ("sentencepiece", "sacremoses"):
        assert f"{package}=={version(package)}" in json.dumps(env)
    assert _run(ref.path, {"text": ["hello world"]})["generated_text"] == [expected]


def test_biogpt_tokenizer_dependencies_fresh_environment(
    tiny_biogpt_pipeline: Any,  # noqa: ANN401
    tmp_path: Path,
) -> None:
    from importlib.metadata import version

    pipe = tiny_biogpt_pipeline
    expected = pipe(["hello world"])[0][0]["generated_text"]
    ref = save_transformers(
        pipe,
        inputs=["hello world"],
        path=str(tmp_path / "biogpt.luml"),
        extra_code_modules=None,
    )
    with tarfile.open(ref.path) as archive:
        env = json.load(archive.extractfile("env.json"))
    assert f"sacremoses=={version('sacremoses')}" in json.dumps(env)
    assert _run(ref.path, {"text": ["hello world"]})["generated_text"] == [expected]


@pytest.mark.parametrize("value", [object(), float("nan")])
def test_non_json_inference_defaults_rejected(
    tiny_pipeline: Callable[..., Any], tmp_path: Path, value: object
) -> None:
    pipe = tiny_pipeline("text-classification")
    path = tmp_path / "invalid-defaults.luml"
    with pytest.raises(ValueError, match="must be JSON serializable"):
        save_transformers(
            pipe,
            inputs=["hello"],
            path=str(path),
            inference_parameters={"value": value},
        )
    assert not path.exists()


def test_chat_and_request_defaults(
    tiny_pipeline: Callable[..., Any], tmp_path: Path
) -> None:
    pipe = tiny_pipeline("text-generation")
    pipe._forward_params["max_new_tokens"] = 1
    pipe._forward_params["do_sample"] = False
    defaults = copy.deepcopy(pipe._forward_params)
    messages = [{"role": "user", "content": "world"}]
    ref = save_transformers(
        pipe, inputs={"messages": messages}, path=str(tmp_path / "chat.luml")
    )
    runtime = Runtime(ref.path)
    first = runtime.compute({"messages": messages}, {})
    overridden = runtime.compute({"messages": messages}, {"max_new_tokens": "3"})
    assert runtime.compute({"messages": messages}, {}) == first
    assert overridden["message"] != first["message"]
    assert first["message"] == pipe(messages)[0]["generated_text"][-1]
    assert (
        overridden["message"]
        == pipe(messages, max_new_tokens=3)[0]["generated_text"][-1]
    )
    with patch.dict("os.environ", {"HF_ENDPOINT": "http://127.0.0.1:9"}):
        assert _run(ref.path, {"messages": messages})["message"] == first["message"]
    assert pipe._forward_params == defaults
    with tarfile.open(ref.path) as archive:
        manifest = json.load(archive.extractfile("manifest.json"))
    assert "luml.ai::kind_llm:v1" in manifest["producer_tags"]
    assert "max_new_tokens" in [item["name"] for item in manifest["dynamic_attributes"]]


@pytest.mark.parametrize("half", [False, True])
def test_precision_and_caller_preserved(
    tiny_pipeline: Callable[..., Any], tmp_path: Path, half: bool
) -> None:
    pipe = tiny_pipeline("feature-extraction", half=half)
    dtype, device = pipe.model.dtype, pipe.device
    config_before = copy.deepcopy(pipe.model.config.to_dict())
    ref = save_transformers(
        pipe, inputs=["hello world"], path=str(tmp_path / "half.luml")
    )
    runtime = Runtime(ref.path)
    result = runtime.compute({"text": np.array(["hello world"])}, {})
    np.testing.assert_allclose(
        result["embedding"], np.mean(pipe(["hello world"]), axis=(1, 2)), atol=1e-3
    )
    assert pipe.model.dtype == dtype
    assert pipe.device == device
    assert pipe.model.config.to_dict() == config_before
    with tarfile.open(ref.path) as archive:
        config = json.load(
            archive.extractfile("variant_artifacts/extra_files/model/config.json")
        )
        env = json.load(archive.extractfile("env.json"))
        manifest = json.load(archive.extractfile("manifest.json"))
        assert any(n.endswith(".safetensors") for n in archive.getnames())
        assert not any(n.endswith((".pkl", ".pt", ".bin")) for n in archive.getnames())
    assert config["dtype"] == str(dtype).removeprefix("torch.")
    extracted = tmp_path / "extracted"
    with tarfile.open(ref.path) as archive:
        archive.extractall(extracted, filter="data")
    with ThreadPoolExecutor() as executor:
        variant = json.loads((extracted / "variant_config.json").read_text())
        instance = TransformersFunc(
            Context(str(extracted), {}, executor, "cpu", values=variant["extra_values"])
        )
        instance.warmup()
        assert instance.pipeline.model.dtype == dtype
    assert f"torch=={torch.__version__.split('+')[0]}" in json.dumps(env)
    assert "+cpu" not in json.dumps(env)
    assert not any("accelerator_" in tag for tag in manifest["producer_tags"])


@pytest.mark.parametrize("kind", ["bnb", "remote", "tokenizer_remote"])
def test_refused_models(
    tiny_pipeline: Callable[..., Any], tmp_path: Path, kind: str
) -> None:
    pipe = tiny_pipeline("text-classification")
    if kind == "bnb":
        pipe.model.is_loaded_in_4bit = True
    elif kind == "remote":
        pipe.model.config.auto_map = {
            "AutoModelForSequenceClassification": "private.Custom"
        }
    else:
        pipe.tokenizer.init_kwargs["auto_map"] = {
            "AutoTokenizer": ["private.Custom", None]
        }
    with pytest.raises(ValueError, match="bitsandbytes|trust_remote_code"):
        save_transformers(pipe, inputs=["hello"], path=str(tmp_path / "bad.luml"))


def test_unknown_task_explicit_signature(
    tiny_pipeline: Callable[..., Any], tmp_path: Path
) -> None:
    pipe = tiny_pipeline("text-classification")
    pipe.task = "custom-text"
    with pytest.raises(ValueError, match="explicit signature"):
        save_transformers(pipe, inputs={"payload": ["hello"]})
    signature = {
        "inputs": {"type": "array", "items": {"type": "string"}},
        "outputs": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["label", "score"],
                "properties": {
                    "label": {"type": "string"},
                    "score": {"type": "number"},
                },
            },
        },
    }
    ref = save_transformers(
        pipe,
        inputs={"payload": ["hello"]},
        signature=signature,
        path=str(tmp_path / "custom.luml"),
    )
    assert Runtime(ref.path).compute({"payload": ["hello"]}, {})["result"] == pipe(
        ["hello"]
    )
    signature["outputs"] = {"type": "string"}
    with pytest.raises(ValueError, match="schema"):
        save_transformers(pipe, inputs={"payload": ["hello"]}, signature=signature)


@pytest.mark.parametrize("device_map", [None, {"": "cpu"}])
def test_model_and_tokenizer(
    tiny_pipeline: Callable[..., Any], tmp_path: Path, device_map: dict | None
) -> None:
    pipe = tiny_pipeline("text-classification")
    if device_map is not None:
        pipe.model.hf_device_map = device_map
    with pytest.raises(ValueError, match="task|signature"):
        save_transformers(pipe.model, tokenizer=pipe.tokenizer)
    ref = save_transformers(
        pipe.model,
        tokenizer=pipe.tokenizer,
        task=pipe.task,
        inputs=["hello"],
        path=str(tmp_path / "model.luml"),
    )
    assert (
        Runtime(ref.path).compute({"text": np.array(["hello"])}, {})["y"][0]
        == pipe("hello")[0]["label"]
    )
    assert getattr(pipe.model, "hf_device_map", None) == device_map


@pytest.mark.parametrize("accelerator", ["cpu", SimpleNamespace(accelerator="cpu")])
def test_device_context(accelerator: object) -> None:
    assert resolve_device(SimpleNamespace(accelerator=accelerator)) == "cpu"


@pytest.mark.parametrize("accelerator", ["cuda:0", "gpu", None, "CPU"])
def test_invalid_device(accelerator: object) -> None:
    with pytest.raises(ValueError, match="cpu.*cuda"):
        resolve_device(SimpleNamespace(accelerator=accelerator))


def test_cuda_environment_errors() -> None:
    with (
        patch.object(torch.version, "cuda", None),
        pytest.raises(ValueError, match="environment.*torch.*CUDA"),
    ):
        resolve_device(SimpleNamespace(accelerator="cuda"))
    with (
        patch.object(torch.version, "cuda", "12.4"),
        patch.object(torch.cuda, "is_available", return_value=False),
        pytest.raises(ValueError, match="environment.*GPU"),
    ):
        resolve_device(SimpleNamespace(accelerator="cuda"))


@pytest.mark.gpu
@pytest.mark.skipif(not torch.cuda.is_available(), reason="requires a CUDA host")
@pytest.mark.parametrize("half", [False, True])
def test_all_device_combinations(
    tiny_pipeline: Callable[..., Any], tmp_path: Path, half: bool
) -> None:
    for source in ("cpu", "cuda"):
        pipe = tiny_pipeline("feature-extraction", half=half, device=source)
        expected = np.mean(pipe(["hello world"]), axis=(1, 2))
        ref = save_transformers(
            pipe, inputs=["hello world"], path=str(tmp_path / f"{source}.luml")
        )
        assert pipe.device.type == source
        assert pipe.model.dtype == (torch.float16 if half else torch.float32)
        for target in ("cpu", "cuda"):
            runtime = Runtime(ref.path, device_map=target)
            result = runtime.compute({"text": np.array(["hello world"])}, {})
            np.testing.assert_allclose(
                result["embedding"], expected, atol=2e-3 if half else 1e-5
            )


def test_custom_pipeline_schema_check_and_local_code(
    tiny_pipeline: Callable[..., Any], local_project: LocalProject, tmp_path: Path
) -> None:
    local_project.write(
        {
            "custom_pipeline.py": (
                "from transformers import TextClassificationPipeline\n"
                "class GoodPipeline(TextClassificationPipeline):\n"
                "    pass\n"
                "class BadPipeline(TextClassificationPipeline):\n"
                "    def postprocess(self, model_outputs, **kwargs):\n"
                "        return {'unexpected': 'value'}\n"
            )
        }
    )
    module = local_project.load("custom_pipeline")
    pipe = tiny_pipeline("text-classification")
    good = module.GoodPipeline(
        model=pipe.model, tokenizer=pipe.tokenizer, task=pipe.task, device="cpu"
    )
    ref = save_transformers(good, inputs=["hello"], path=str(tmp_path / "local.luml"))
    bad = module.BadPipeline(
        model=pipe.model, tokenizer=pipe.tokenizer, task=pipe.task, device="cpu"
    )
    with pytest.raises(ValueError, match="schema"):
        save_transformers(bad, inputs=["hello"], path=str(tmp_path / "bad.luml"))
    expected = good(["hello"])[0]
    local_project.remove()
    actual = _run(ref.path, {"text": np.array(["hello"])})
    assert actual["y"][0] == expected["label"]
    np.testing.assert_allclose(actual["y_score"], [expected["score"]], rtol=1e-5)


def test_tracker_registration(tiny_pipeline: Callable[..., Any]) -> None:
    from luml.experiments.tracker import ExperimentTracker

    pipe = tiny_pipeline("text-classification")
    assert ExperimentTracker._detect_flavor(pipe) == "transformers"
    assert ExperimentTracker._detect_flavor(pipe.model) == "transformers"


@pytest.mark.parametrize("inputs", [[], [123], [["hello"]]])
def test_invalid_examples(
    tiny_pipeline: Callable[..., Any], tmp_path: Path, inputs: list
) -> None:
    pipe = tiny_pipeline("text-classification")
    with pytest.raises(ValueError, match="CPU.*schema"):
        save_transformers(pipe, inputs=inputs, path=str(tmp_path / "invalid.luml"))
    assert not (tmp_path / "invalid.luml").exists()


def _reload(path: str, directory: Path) -> Any:  # noqa: ANN401
    with tarfile.open(path) as archive:
        archive.extractall(directory, filter="data")
    settings = json.loads((directory / "variant_config.json").read_text())[
        "extra_values"
    ]["settings"]
    return load_pipeline(
        str(directory / "variant_artifacts/extra_files/model"), settings, "cpu"
    )


def test_slow_tokenizer_entities_without_offsets(
    tiny_pipeline: Callable[..., Any], tmp_path: Path
) -> None:
    original = tiny_pipeline("token-classification")
    pipe = transformers.pipeline(
        "token-classification",
        model=original.model,
        tokenizer=transformers.BertTokenizer(vocab_file=str(tmp_path / "vocab.txt")),
        device="cpu",
    )
    expected = pipe(["hello world"])
    assert expected[0][0]["start"] is None
    ref = save_transformers(
        pipe, inputs={"payload": ["hello world"]}, path=str(tmp_path / "slow.luml")
    )
    actual = Runtime(ref.path).compute({"payload": ["hello world"]}, {})["result"]
    assert [[item["word"] for item in row] for row in actual] == [
        [item["word"] for item in row] for row in expected
    ]
    assert actual[0][0]["start"] is None
    assert actual[0][0]["end"] is None


def test_fill_mask_constructor_targets(
    tiny_pipeline: Callable[..., Any], tmp_path: Path
) -> None:
    original = tiny_pipeline("fill-mask")
    pipe = transformers.pipeline(
        "fill-mask",
        model=original.model,
        tokenizer=original.tokenizer,
        device="cpu",
        targets=["good", "bad"],
    )
    targets = pipe._postprocess_params["target_ids"].copy()
    expected = pipe(["hello [MASK]"])
    ref = save_transformers(
        pipe, inputs={"payload": ["hello [MASK]"]}, path=str(tmp_path / "targets.luml")
    )
    actual = Runtime(ref.path).compute({"payload": ["hello [MASK]"]}, {})["result"]
    assert [item["token_str"] for item in actual] == [
        item["token_str"] for item in expected
    ]
    assert {item["token_str"] for item in actual} == {"good", "bad"}
    np.testing.assert_array_equal(pipe._postprocess_params["target_ids"], targets)


def test_chat_completion_only(
    tiny_pipeline: Callable[..., Any], tmp_path: Path
) -> None:
    original = tiny_pipeline("text-generation")
    pipe = transformers.pipeline(
        "text-generation",
        model=original.model,
        tokenizer=original.tokenizer,
        device="cpu",
        max_new_tokens=2,
        do_sample=False,
        return_full_text=False,
    )
    messages = [{"role": "user", "content": "world"}]
    expected = pipe(messages)[0]["generated_text"]
    assert isinstance(expected, str)
    ref = save_transformers(
        pipe, inputs={"messages": messages}, path=str(tmp_path / "completion.luml")
    )
    assert Runtime(ref.path).compute({"messages": messages}, {})["message"] == {
        "role": "assistant",
        "content": expected,
    }


@pytest.mark.parametrize("source", ["constructor", "inference_parameters"])
def test_multiple_sequences_rejected(
    tiny_pipeline: Callable[..., Any], tmp_path: Path, source: str
) -> None:
    original = tiny_pipeline("text-generation")
    options = {"num_return_sequences": 2}
    pipe = transformers.pipeline(
        "text-generation",
        model=original.model,
        tokenizer=original.tokenizer,
        device="cpu",
        max_new_tokens=2,
        do_sample=True,
        **(options if source == "constructor" else {}),
    )
    path = tmp_path / "sequences.luml"
    with pytest.raises(ValueError, match="num_return_sequences must be 1"):
        save_transformers(
            pipe,
            inputs=["hello"],
            path=str(path),
            inference_parameters=None if source == "constructor" else options,
        )
    assert not path.exists()


def test_batch_size_preserved_and_padding_not_averaged(
    tiny_pipeline: Callable[..., Any], tmp_path: Path
) -> None:
    original = tiny_pipeline("feature-extraction")
    pipe = transformers.pipeline(
        "feature-extraction",
        model=original.model,
        tokenizer=original.tokenizer,
        device="cpu",
        batch_size=2,
    )
    texts = ["hello", "hello world good bad ."]
    expected = [np.mean(pipe([text])[0][0], axis=0) for text in texts]
    ref = save_transformers(pipe, inputs=texts, path=str(tmp_path / "batch.luml"))
    assert _reload(ref.path, tmp_path / "extracted")._batch_size == 2
    actual = Runtime(ref.path).compute({"text": np.array(texts)}, {})["embedding"]
    np.testing.assert_allclose(actual, expected, atol=1e-5)


def test_tokenizer_sides_set_after_construction(
    tiny_pipeline: Callable[..., Any], tmp_path: Path
) -> None:
    pipe = tiny_pipeline("text-classification")
    pipe.tokenizer.padding_side = "left"
    pipe.tokenizer.truncation_side = "left"
    before = copy.deepcopy(pipe.tokenizer.init_kwargs)
    ref = save_transformers(pipe, inputs=["hello"], path=str(tmp_path / "sides.luml"))
    loaded = _reload(ref.path, tmp_path / "extracted")
    assert loaded.tokenizer.padding_side == "left"
    assert loaded.tokenizer.truncation_side == "left"
    assert pipe.tokenizer.init_kwargs == before


@pytest.mark.parametrize("source", ["constructor", "inference_parameters"])
def test_fixed_length_padding_not_averaged(
    tiny_pipeline: Callable[..., Any], tmp_path: Path, source: str
) -> None:
    original = tiny_pipeline("feature-extraction")
    options = {"tokenize_kwargs": {"padding": "max_length", "max_length": 16}}
    pipe = transformers.pipeline(
        "feature-extraction",
        model=original.model,
        tokenizer=original.tokenizer,
        device="cpu",
        **(options if source == "constructor" else {}),
    )
    texts = ["hello", "hello world good bad ."]
    expected = [np.mean(original([text])[0][0], axis=0) for text in texts]
    ref = save_transformers(
        pipe,
        inputs=texts,
        path=str(tmp_path / "padded.luml"),
        inference_parameters=None if source == "constructor" else options,
    )
    actual = Runtime(ref.path).compute({"text": np.array(texts)}, {})["embedding"]
    np.testing.assert_allclose(actual, expected, atol=1e-5)


def test_truncation_with_saved_tokenizer_options(
    tiny_pipeline: Callable[..., Any], tmp_path: Path
) -> None:
    pipe = tiny_pipeline("feature-extraction")
    options = {"tokenize_kwargs": {"max_length": 4}}
    long_text = "hello world good bad . hello world"
    # the pipeline writes truncation into the options it is given
    expected = np.mean(
        pipe([long_text], truncation=True, **copy.deepcopy(options))[0][0], axis=0
    )
    ref = save_transformers(
        pipe,
        inputs=["hello"],
        path=str(tmp_path / "options.luml"),
        inference_parameters=options,
    )
    runtime = Runtime(ref.path)
    actual = runtime.compute({"text": [long_text]}, {"truncation": "true"})
    np.testing.assert_allclose(actual["embedding"][0], expected, atol=1e-5)
    # the request must leave the saved options as they were
    assert runtime.compute({"text": [long_text]}, {"truncation": "true"})[
        "embedding"
    ].shape == (1, 8)
    save_transformers(
        pipe,
        inputs=["hello"],
        path=str(tmp_path / "both.luml"),
        inference_parameters={**options, "truncation": True},
    )


def test_replaced_head_rejected(
    tiny_pipeline: Callable[..., Any], tmp_path: Path
) -> None:
    pipe = tiny_pipeline("text-classification")
    pipe.model.classifier = torch.nn.Sequential(
        torch.nn.Linear(8, 8), torch.nn.Tanh(), torch.nn.Linear(8, 2)
    )
    path = tmp_path / "head.luml"
    with pytest.raises(ValueError, match=r"do not match.*classifier\.0\.weight"):
        save_transformers(pipe, inputs=["hello"], path=str(path))
    assert not path.exists()


@pytest.mark.parametrize(
    ("base", "kept"),
    [(torch.bfloat16, torch.float32), (torch.float16, torch.float16)],
)
def test_layer_precision_preserved(
    tiny_pipeline: Callable[..., Any],
    tmp_path: Path,
    base: torch.dtype,
    kept: torch.dtype,
) -> None:
    original = tiny_pipeline("translation")
    model = original.model.to(base)
    for name, module in model.named_modules():
        if name.endswith(".wo"):
            module.to(kept)
    pipe = transformers.pipeline(
        "translation",
        model=model,
        tokenizer=original.tokenizer,
        device="cpu",
        max_new_tokens=2,
        do_sample=False,
    )
    before = {name: value.detach().clone() for name, value in model.named_parameters()}
    assert {value.dtype for value in before.values()} == {base, kept}
    expected = pipe(["hello"])[0]["translation_text"]
    ref = save_transformers(pipe, inputs=["hello"], path=str(tmp_path / "mixed.luml"))
    loaded = _reload(ref.path, tmp_path / "extracted").model
    after = dict(loaded.named_parameters())
    assert after.keys() == before.keys()
    for name, value in before.items():
        assert after[name].dtype == value.dtype, name
        assert torch.equal(after[name], value), name
    assert (loaded.shared.weight is loaded.lm_head.weight) == (
        model.shared.weight is model.lm_head.weight
    )
    assert Runtime(ref.path).compute({"text": ["hello"]}, {})["generated_text"] == [
        expected
    ]
