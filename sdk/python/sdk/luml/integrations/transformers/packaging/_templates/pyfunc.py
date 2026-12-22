import copy
import importlib
import json
import os
import threading
from pathlib import Path
from typing import Any

# offline flags must precede the transformers and huggingface_hub imports
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

import numpy as np  # noqa: E402
import torch  # noqa: E402
import torch.version  # noqa: E402
from fnnx.utils import to_thread  # noqa: E402
from fnnx.validators.jsonschema import validate_jsonschema  # noqa: E402
from fnnx.variants.pyfunc import PyFunc  # noqa: E402
from safetensors import safe_open  # noqa: E402

TASK_FAMILIES = {
    "text-classification": "label",
    "zero-shot-classification": "label",
    "text-generation": "text",
    "summarization": "text",
    "translation": "text",
    "feature-extraction": "vector",
    "token-classification": "structured",
    "question-answering": "structured",
    "fill-mask": "structured",
}
_GENERATION = {
    "max_new_tokens",
    "min_new_tokens",
    "do_sample",
    "temperature",
    "top_k",
    "top_p",
    "repetition_penalty",
    "num_beams",
}
DYNAMIC_ATTRIBUTES = {
    "text-classification": {"truncation", "max_length", "function_to_apply"},
    "zero-shot-classification": {
        "candidate_labels",
        "multi_label",
        "hypothesis_template",
    },
    "text-generation": _GENERATION,
    "summarization": _GENERATION,
    "translation": _GENERATION,
    "feature-extraction": {"truncation"},
    "token-classification": {"aggregation_strategy", "ignore_labels"},
    "question-answering": {"top_k", "handle_impossible_answer", "max_answer_len"},
    "fill-mask": {"top_k", "targets"},
}


_FLOAT_DTYPES = {
    "F16": torch.float16,
    "BF16": torch.bfloat16,
    "F32": torch.float32,
    "F64": torch.float64,
}


class WeightMismatchError(ValueError):
    pass


def resolve_device(context: Any) -> str:  # noqa: ANN401
    accelerator = context.accelerator
    device = (
        accelerator
        if isinstance(accelerator, str)
        else getattr(accelerator, "accelerator", None)
    )
    if device not in ("cpu", "cuda"):
        raise ValueError("accelerator must be exactly 'cpu' or 'cuda'")
    if device == "cuda":
        if torch.version.cuda is None:
            raise ValueError(
                "CUDA environment unavailable: installed torch has no CUDA support"
            )
        if not torch.cuda.is_available():
            raise ValueError("CUDA environment unavailable: no GPU is visible to torch")
    return device


def load_pipeline(directory: str, settings: dict, device: str) -> Any:  # noqa: ANN401
    model_module, model_class = settings["model_class"]
    cls = getattr(importlib.import_module(model_module), model_class)
    # 4.57 uses dtype; the library default would otherwise cast half weights
    model, info = cls.from_pretrained(
        directory,
        local_files_only=True,
        trust_remote_code=False,
        dtype=getattr(torch, settings["dtype"]),
        output_loading_info=True,
    )
    # a submodule the config does not describe is rebuilt with random weights
    problems = [
        f"{kind} {', '.join(sorted(info[f'{kind}_keys'])[:5])}"
        for kind in ("missing", "unexpected")
        if info.get(f"{kind}_keys")
    ]
    if problems:
        raise WeightMismatchError(
            f"saved weights do not match {model_class}: {'; '.join(problems)}. "
            "A submodule replaced or added after construction is not rebuilt from "
            "the config: define it in the model class, or delete it before saving "
            "if inference does not use it"
        )
    restore_precision(model, directory)
    model.eval()
    tokenizer_module, tokenizer_class = settings["tokenizer_class"]
    tokenizer_cls = getattr(importlib.import_module(tokenizer_module), tokenizer_class)
    tokenizer = tokenizer_cls.from_pretrained(
        directory, local_files_only=True, trust_remote_code=False
    )
    pipe_module, pipe_class = settings["pipeline_class"]
    pipeline = getattr(importlib.import_module(pipe_module), pipe_class)(
        model=model,
        tokenizer=tokenizer,
        framework="pt",
        task=settings["task"],
        device=device,
        batch_size=settings.get("batch_size"),
    )
    if hasattr(pipeline, "generation_config"):
        pipeline.generation_config = copy.deepcopy(model.generation_config)
        pipeline.prefix = settings.get("prefix", pipeline.prefix)
    for name, value in settings["pipeline_parameters"].items():
        setattr(pipeline, name, copy.deepcopy(value))
    for stage, name, module, cls_name in settings.get("pipeline_parameter_enums", []):
        enum_class = getattr(importlib.import_module(module), cls_name)
        parameters = getattr(pipeline, stage)
        parameters[name] = enum_class[parameters[name]]
    for stage, name, dtype in settings.get("pipeline_parameter_arrays", []):
        parameters = getattr(pipeline, stage)
        parameters[name] = np.asarray(parameters[name], dtype=dtype)
    return pipeline


def restore_precision(model: Any, directory: str) -> None:  # noqa: ANN401
    # loading casts every weight to one dtype; a layer saved at another gets it back
    for file in sorted(Path(directory).glob("*.safetensors")):
        with safe_open(str(file), framework="pt") as weights:
            for name in weights.keys():  # noqa: SIM118
                dtype = _FLOAT_DTYPES.get(weights.get_slice(name).get_dtype())
                try:
                    parameter = model.get_parameter(name)
                except AttributeError:
                    continue
                if dtype is not None and parameter.dtype != dtype:
                    parameter.data = weights.get_tensor(name)


def token_counts(pipeline: Any, texts: list, parameters: dict) -> list[int]:  # noqa: ANN401
    call = {
        name: copy.deepcopy(value)
        for name, value in parameters.items()
        if name not in ("batch_size", "num_workers")
    }
    preprocess = {
        **pipeline._preprocess_params,
        **pipeline._sanitize_parameters(**call)[0],
    }
    counts = []
    for text in texts:
        encoded = pipeline.preprocess(text, **preprocess)
        # fixed-length padding fills input_ids; the mask marks the text's own tokens
        mask = encoded.get("attention_mask")
        counts.append(
            int(encoded["input_ids"].shape[-1] if mask is None else mask.sum())
        )
    return counts


def predict(pipeline: Any, inputs: dict, settings: dict, overrides: dict) -> dict:  # noqa: ANN401, C901
    allowed = DYNAMIC_ATTRIBUTES.get(settings["task"], set())
    if set(overrides) - allowed:
        raise ValueError(
            "unsupported inference override: "
            + ", ".join(sorted(set(overrides) - allowed))
        )
    parameters = copy.deepcopy(settings["inference_parameters"])
    for name, value in overrides.items():
        parameters[name] = (
            json.loads(value) if isinstance(value, str) else copy.deepcopy(value)
        )
    family = settings["family"]
    if family in ("label", "text", "vector"):
        texts = np.asarray(inputs["text"])
        if (
            texts.ndim != 1
            or not len(texts)
            or not all(isinstance(value, str) for value in texts)
        ):
            raise ValueError("text must be a nonempty one-dimensional array of strings")
        sample = texts.tolist()
    elif family == "chat":
        sample = inputs["messages"]
    else:
        sample = inputs["payload"]
    # pipeline stages may contain nested mutable values, including generation options
    stages = {
        name: copy.deepcopy(getattr(pipeline, name))
        for name in settings["pipeline_parameters"]
    }
    try:
        with torch.inference_mode():
            # the pipeline writes into nested options such as tokenize_kwargs
            outputs = pipeline(sample, **copy.deepcopy(parameters))
    finally:
        for name, value in stages.items():
            setattr(pipeline, name, value)
    try:
        if family == "label":
            rows = [
                max(row, key=lambda item: item["score"])
                if isinstance(row, list)
                else row
                for row in outputs
            ]
            if settings["task"] == "zero-shot-classification":
                labels, scores = (
                    [row["labels"][0] for row in rows],
                    [row["scores"][0] for row in rows],
                )
            else:
                labels, scores = (
                    [row["label"] for row in rows],
                    [row["score"] for row in rows],
                )
            if len(labels) != len(sample) or not all(
                isinstance(label, str) for label in labels
            ):
                raise ValueError("labels must match the text batch")
            return {
                "y": np.asarray(labels),
                "y_score": np.asarray(scores, dtype=np.float32),
            }
        if family == "text":
            key = {
                "text-generation": "generated_text",
                "summarization": "summary_text",
                "translation": "translation_text",
            }[settings["task"]]
            texts = [(row[0] if isinstance(row, list) else row)[key] for row in outputs]
            if len(texts) != len(sample) or not all(
                isinstance(text, str) for text in texts
            ):
                raise ValueError("generated text must match the text batch")
            return {"generated_text": np.asarray(texts)}
        if family == "vector":
            rows = [np.asarray(row, dtype=np.float32) for row in outputs]
            rows = [
                row[0] if row.ndim == 3 and row.shape[0] == 1 else row for row in rows
            ]
            # a batched text is padded to its longest neighbour; average its own tokens
            left = pipeline.tokenizer.padding_side == "left"
            embedding = np.stack(
                [
                    (row[-count:] if left else row[:count]).mean(axis=0)
                    for row, count in zip(
                        rows, token_counts(pipeline, sample, parameters), strict=True
                    )
                ]
            )
            if embedding.shape != (len(sample), settings["dimension"]):
                raise ValueError("embedding dimensions do not match model config")
            return {"embedding": embedding}
        result = outputs
        if family == "chat":
            result = outputs[0]["generated_text"]
            # without the full text the pipeline returns the bare completion
            result = (
                {"role": "assistant", "content": result}
                if isinstance(result, str)
                else result[-1]
            )
        # some structured pipelines return numpy scalars
        result = json.loads(
            json.dumps(result, default=lambda value: value.item(), allow_nan=False)
        )
        validate_jsonschema(result, settings["output_schema"])
        return {"message" if family == "chat" else "result": result}
    except (KeyError, TypeError, IndexError, ValueError, AttributeError) as exc:
        raise ValueError(
            "pipeline output does not match the declared task schema"
        ) from exc


class TransformersFunc(PyFunc):
    def warmup(self) -> None:
        self.device = resolve_device(self.fnnx_context)
        self.settings = self.fnnx_context.get_value("settings")
        directory = self.fnnx_context.get_dirpath("model")
        if directory is None:
            raise ValueError("packaged transformers directory not found")
        self.pipeline = load_pipeline(directory, self.settings, self.device)
        self._lock = threading.Lock()

    def compute(self, inputs: dict, dynamic_attributes: dict) -> dict:
        with self._lock:
            return predict(self.pipeline, inputs, self.settings, dynamic_attributes)

    async def compute_async(self, inputs: dict, dynamic_attributes: dict) -> dict:
        return await to_thread(
            self.fnnx_context.executor, self.compute, inputs, dynamic_attributes
        )
