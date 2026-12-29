import copy
import json
import tempfile
from collections.abc import Sequence
from enum import Enum
from pathlib import Path
from typing import Any, Literal, cast

import numpy as np
from fnnx.extras.pydantic_models.manifest import JSON, NDJSON, Var
from fnnx.validators.jsonschema import validate_jsonschema
from transformers import (
    Pipeline,
    PreTrainedModel,
    pipeline as make_pipeline,
)

from luml._constants import FNNX_PRODUCER_NAME
from luml.artifacts.model import ModelReference
from luml.integrations.transformers.packaging._templates.pyfunc import (
    DYNAMIC_ATTRIBUTES,
    TASK_FAMILIES,
    TransformersFunc,
    WeightMismatchError,
    load_pipeline,
    predict,
)
from luml.utils.imports import get_version
from luml.utils.packaging import Dependency, PyfuncBuilder, add_dependencies
from luml.utils.time import get_epoch


def _object(properties: dict) -> dict:
    return {"type": "object", "properties": properties, "required": list(properties)}


def _schemas(task: str, family: str) -> tuple[dict, dict]:
    string = {"type": "string"}
    number = {"type": "number"}
    integer = {"type": "integer"}
    texts = {"type": "array", "items": string, "minItems": 1}
    if family == "chat":
        message = _object({"role": string, "content": string})
        return {"type": "array", "items": message, "minItems": 1}, message
    if task == "question-answering":
        answer = _object(
            {"answer": string, "score": number, "start": integer, "end": integer}
        )
        return _object({"question": string, "context": string}), {
            "anyOf": [answer, {"type": "array", "items": answer}]
        }
    if task == "fill-mask":
        item = _object(
            {"sequence": string, "score": number, "token": integer, "token_str": string}
        )
    else:
        item = _object({"word": string, "score": number})
        # slow tokenizers report no character offsets
        offset = {"anyOf": [integer, {"type": "null"}]}
        item["properties"].update(
            {
                "entity": string,
                "entity_group": string,
                "start": offset,
                "end": offset,
                "index": integer,
            }
        )
        item["anyOf"] = [{"required": ["entity"]}, {"required": ["entity_group"]}]
    result = {"type": "array", "items": item}
    # a one-element text batch is nested, whereas a single text is flat
    return texts, {"type": "array", "items": {"anyOf": [item, result]}}


def _class_location(value: object) -> list[str]:
    cls = type(value)
    if "<locals>" in cls.__qualname__ or cls.__module__ == "__main__":
        raise ValueError("custom classes must be defined in an importable local module")
    return [cls.__module__, cls.__name__]


def save_transformers(  # noqa: C901
    pipeline: Any,  # noqa: ANN401
    inputs: Any = None,  # noqa: ANN401
    path: str | None = None,
    *,
    tokenizer: Any = None,  # noqa: ANN401
    task: str | None = None,
    signature: dict | None = None,
    inference_parameters: dict | None = None,
    dependencies: Literal["default", "all"] | Sequence[str | Dependency] = "default",
    extra_dependencies: Sequence[str | Dependency] | None = None,
    extra_code_modules: list[str] | Literal["auto"] | None = "auto",
    manifest_model_name: str | None = None,
    manifest_model_version: str | None = None,
    manifest_model_description: str | None = None,
    manifest_extra_producer_tags: list[str] | None = None,
) -> ModelReference:
    """Package a PyTorch text pipeline with offline, device-independent weights.

    ``inputs`` supplies a real save-time CPU check: a list of strings (or a
    ``text`` mapping), ``messages`` for chat, or ``payload`` for structured tasks.
    Omitted examples use a small task-specific text. Zero-shot classification
    requires candidate_labels in the pipeline defaults or inference_parameters.
    Classification returns top label/score columns ``y`` and ``y_score``;
    generation returns ``generated_text``; feature extraction returns float32
    mean-pooled token embeddings; structured tasks return JSON ``result``.
    Chat returns one JSON ``message``. Other families carry no kind tag.

    Pass a model with ``tokenizer`` and ``task`` to build a pipeline. Unknown
    tasks require ``signature={"inputs": <JSON schema>, "outputs": <JSON schema>}``
    and use JSON ``payload``/``result``. A bare model without task may supply
    ``signature["task"]`` as its pipeline task. Local custom pipeline/model
    classes must be importable and bundled through extra_code_modules.

    Inference defaults are frozen; declared task-specific dynamic attributes
    accept JSON-encoded overrides for one request. The host chooses CPU or CUDA.
    Half weights retain their precision. Quantization and hub custom code are
    refused. Transformers 4.57 supports all the text tasks in the signature table.
    """
    if signature is not None and (
        not isinstance(signature, dict)
        or not all(
            isinstance(signature.get(name), dict) for name in ("inputs", "outputs")
        )
    ):
        raise ValueError("signature must define inputs and outputs JSON schemas")
    if inference_parameters is not None and not isinstance(inference_parameters, dict):
        raise TypeError("inference_parameters must be a mapping")
    if isinstance(pipeline, PreTrainedModel):
        task = task or (signature or {}).get("task")
        if task is None:
            raise ValueError(
                "a model without task= needs an explicit signature with a task"
            )
        if tokenizer is None:
            raise ValueError("tokenizer is required when passing a model")
        # pipeline construction consumes task-specific config values
        model = copy.copy(pipeline)
        model.config = copy.deepcopy(pipeline.config)
        model.generation_config = copy.deepcopy(pipeline.generation_config)
        pipeline = make_pipeline(
            task=cast(Any, task),
            model=model,
            tokenizer=tokenizer,
            device=None
            if getattr(model, "hf_device_map", None) is not None
            else model.device,
        )
    if not isinstance(pipeline, Pipeline) or pipeline.framework != "pt":
        raise TypeError(
            "pipeline must be a PyTorch Transformers pipeline or PreTrainedModel"
        )
    if task is not None and task != pipeline.task:
        raise ValueError("task must match the supplied pipeline task")
    task = pipeline.task
    table_task = "translation" if task.startswith("translation_") else task
    family = TASK_FAMILIES.get(table_task)
    if family is None and signature is None:
        raise ValueError("unknown task needs an explicit signature")
    model, tokenizer = pipeline.model, pipeline.tokenizer
    if tokenizer is None:
        raise ValueError("a text tokenizer is required")
    quantization = getattr(model.config, "quantization_config", None)
    if (
        getattr(model, "is_loaded_in_4bit", False)
        or getattr(model, "is_loaded_in_8bit", False)
        or quantization is not None
        or getattr(model, "quantization_method", None) is not None
    ):
        raise ValueError(
            "quantized models, including bitsandbytes models, are not supported"
        )
    if (
        getattr(model.config, "auto_map", None)
        or getattr(model, "_auto_class", None)
        or getattr(tokenizer, "_auto_class", None)
        or getattr(tokenizer, "_auto_map", None)
        or tokenizer.init_kwargs.get("auto_map")
        or type(pipeline).__module__.startswith("transformers_modules.")
        or type(model).__module__.startswith("transformers_modules.")
        or type(tokenizer).__module__.startswith("transformers_modules.")
    ):
        raise ValueError(
            "models or tokenizers requiring trust_remote_code cannot be packaged"
        )
    if tokenizer is None:
        raise ValueError("a text tokenizer is required")
    if isinstance(inputs, dict):
        example = copy.deepcopy(inputs)
    elif inputs is not None:
        example = {
            "text" if family in ("label", "text", "vector") else "payload": inputs
        }
    elif task == "question-answering":
        example = {
            "payload": {"question": "What is this?", "context": "This is a test."}
        }
    elif family == "structured":
        example = {
            "payload": [
                f"This is {tokenizer.mask_token}."
                if task == "fill-mask"
                else "This is a test."
            ]
        }
    else:
        example = {"text": ["This is a test."]}
    if "messages" in example and table_task == "text-generation":
        family = "chat"
    if signature is not None:
        family = "custom"
        input_schema, output_schema = signature["inputs"], signature["outputs"]
    elif family in ("chat", "structured"):
        input_schema, output_schema = _schemas(table_task, family)
    else:
        input_schema, output_schema = {}, {}
    family = family or "custom"
    if family in ("chat", "structured", "custom"):
        key = "messages" if family == "chat" else "payload"
        if key not in example:
            raise ValueError(f"inputs must contain {key}")
        validate_jsonschema(example[key], input_schema)
    if family in ("text", "chat"):
        # the signature carries one text per input, so extra candidates would vanish
        counts = [
            (inference_parameters or {}).get("num_return_sequences"),
            pipeline._forward_params.get("num_return_sequences"),
            getattr(
                getattr(pipeline, "generation_config", None),
                "num_return_sequences",
                None,
            ),
        ]
        count = next((value for value in counts if value is not None), 1)
        if count != 1:
            raise ValueError(
                "num_return_sequences must be 1: the signature returns one text "
                "per input"
            )
    dtype = str(model.dtype).removeprefix("torch.")
    if dtype not in ("float16", "bfloat16", "float32", "float64"):
        raise ValueError("model must have floating-point weights")
    settings = {
        "task": table_task,
        "family": family,
        "model_class": _class_location(model),
        "tokenizer_class": _class_location(tokenizer),
        "pipeline_class": _class_location(pipeline),
        "dtype": dtype,
        "prefix": getattr(pipeline, "prefix", None),
        "batch_size": getattr(pipeline, "_batch_size", None),
        "pipeline_parameter_enums": [],
        "pipeline_parameter_arrays": [],
        "pipeline_parameters": {
            name: copy.deepcopy(getattr(pipeline, name))
            for name in ("_preprocess_params", "_forward_params", "_postprocess_params")
        },
        "inference_parameters": copy.deepcopy(inference_parameters or {}),
        "output_schema": output_schema,
        "dimension": getattr(
            model.config, "hidden_size", getattr(model.config, "d_model", None)
        ),
    }
    for stage, parameters in settings["pipeline_parameters"].items():
        for name, value in parameters.items():
            if isinstance(value, Enum):
                settings["pipeline_parameter_enums"].append(
                    [stage, name, *_class_location(value)]
                )
                parameters[name] = value.name
            elif isinstance(value, np.ndarray):
                # fill-mask keeps constructor targets as an array of token ids
                settings["pipeline_parameter_arrays"].append(
                    [stage, name, str(value.dtype)]
                )
                parameters[name] = value.tolist()
    if family == "vector" and not isinstance(settings["dimension"], int):
        raise ValueError(
            "feature extraction requires hidden_size or d_model in model config"
        )
    try:
        json.dumps(settings, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "pipeline defaults and inference parameters must be JSON serializable"
        ) from exc
    builder = PyfuncBuilder(
        TransformersFunc,
        model_name=manifest_model_name,
        model_version=manifest_model_version,
        model_description=manifest_model_description,
    )
    tags = [FNNX_PRODUCER_NAME + "::transformers:v1"]
    if family == "chat":
        tags.append(FNNX_PRODUCER_NAME + "::kind_llm:v1")
    builder.set_producer_info(
        name=FNNX_PRODUCER_NAME,
        version=get_version("luml"),
        tags=tags + (manifest_extra_producer_tags or []),
    )
    if family in ("chat", "structured", "custom"):
        builder.define_dtype("ext::input", input_schema)
        builder.define_dtype("ext::output", output_schema)
        builder.add_input(
            JSON(
                name="messages" if family == "chat" else "payload",
                content_type="JSON",
                dtype="ext::input",
            )
        )
        builder.add_output(
            JSON(
                name="message" if family == "chat" else "result",
                content_type="JSON",
                dtype="ext::output",
            )
        )
    else:
        builder.add_input(
            NDJSON(
                name="text", content_type="NDJSON", dtype="Array[str]", shape=["batch"]
            )
        )
        outputs = {
            "label": {"y": "str", "y_score": "float"},
            "text": {"generated_text": "str"},
            "vector": {"embedding": "float"},
        }[family]
        for name, value in outputs.items():
            builder.add_output(
                NDJSON(
                    name=name,
                    content_type="NDJSON",
                    dtype=f"Array[{value}]",
                    shape=["batch", int(settings["dimension"] or 0)]
                    if family == "vector"
                    else ["batch"],
                )
            )
    for name in sorted(DYNAMIC_ATTRIBUTES.get(table_task, set())):
        builder.add_dynamic_attribute(
            Var(
                name=name,
                description="JSON-encoded inference override for this request",
            )
        )
    default_packages = ["transformers", "tokenizers", "safetensors", "numpy", "torch"]
    if "sentencepiece" in getattr(tokenizer, "__backends", ()):
        default_packages.append("sentencepiece")
    normalizer = getattr(tokenizer, "punc_normalizer", None)
    if (
        getattr(normalizer, "__module__", "").startswith("sacremoses.")
        or getattr(getattr(tokenizer, "sm", None), "__name__", "") == "sacremoses"
    ):
        default_packages.append("sacremoses")
    add_dependencies(
        builder,
        dependencies,
        extra_dependencies,
        extra_code_modules,
        default_packages=default_packages,
    )
    builder.set_extra_values({"settings": settings})
    with tempfile.TemporaryDirectory() as temporary:
        directory = Path(temporary) / "model"
        # save_pretrained annotates configs; keep the caller's config untouched
        saved_model = copy.copy(model)
        saved_model.config = copy.deepcopy(model.config)
        saved_model.config._name_or_path = ""
        saved_model.generation_config = copy.deepcopy(
            getattr(model, "generation_config", None)
        )
        # write configs separately: strict generation saving rejects ignored options
        saved_model.save_pretrained(
            directory, safe_serialization=True, is_main_process=False
        )
        saved_model.config.save_pretrained(directory)
        saved_tokenizer = copy.deepcopy(tokenizer)
        saved_tokenizer.name_or_path = ""
        saved_tokenizer.init_kwargs.pop("name_or_path", None)
        # sides set after construction are otherwise missing from the saved config
        for name in ("padding_side", "truncation_side"):
            saved_tokenizer.init_kwargs[name] = getattr(tokenizer, name)
        saved_tokenizer.save_pretrained(directory)
        generation_config = getattr(pipeline, "generation_config", None)
        if generation_config is None:
            generation_config = saved_model.generation_config
        if generation_config is not None:
            generation_config.to_json_file(directory / "generation_config.json")
        try:
            checked = load_pipeline(str(directory), settings, "cpu")
            predict(checked, example, settings, {})
        except WeightMismatchError:
            raise
        except Exception as exc:
            raise ValueError(
                "saved pipeline must run offline on CPU "
                "and match the declared task schema"
            ) from exc
        if {name: value.dtype for name, value in checked.model.named_parameters()} != {
            name: value.dtype for name, value in model.named_parameters()
        }:
            raise ValueError("saved pipeline did not preserve the weight precision")
        for file in directory.rglob("*"):
            if file.is_file():
                builder.add_file(
                    str(file),
                    target_path="model/" + file.relative_to(directory).as_posix(),
                )
        path = path or f"transformers_model_{get_epoch()}.luml"
        builder.save(path)
    return ModelReference(path)
