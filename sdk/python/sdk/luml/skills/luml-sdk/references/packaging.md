# Packaging models

A model artifact must run anywhere from its own contents. Use a built-in
`save_*` function when one fits. For anything else, package a Python function
with `save_function`, or use the advanced `PyFunc` option below.
Either way, check the result in a fresh environment
([verify-artifact.md](verify-artifact.md)).

## Built-in save functions

| Framework | Function | Notes |
| --- | --- | --- |
| scikit-learn | `luml.integrations.sklearn.save_sklearn(estimator, inputs, ...)` | `inputs` required. Also takes `reference_data` and `horizons` ([monitoring.md](monitoring.md)). |
| XGBoost | `luml.integrations.xgboost.save_xgboost(estimator, inputs, ...)` | sklearn-API estimators go through `save_sklearn`. |
| LightGBM | `luml.integrations.lightgbm.save_lightgbm(estimator, inputs, ...)` | Same. |
| CatBoost | `luml.integrations.catboost.save_catboost(estimator, inputs, ...)` | |
| Keras 3 | `luml.integrations.keras.save_keras(model, inputs, custom_objects=None, ...)` | Takes a batched sample and keeps the active TensorFlow, PyTorch or JAX backend. Supply any unresolved layers or functions in `custom_objects`. CPU and CUDA inference: the default dependencies add `tensorflow[and-cuda]` or `jax[cuda12]` in CUDA environments. With `dependencies="all"` or an explicit list, add that package yourself, for example `extra_dependencies=[Dependency("jax[cuda12]==0.12.2", accelerators=["cuda"])]`. Only load trusted artifacts because custom objects and Lambda layers can execute Python code. |
| TensorFlow | `luml.integrations.tensorflow.save_tensorflow(model, inputs=None, signature="serving_default", ...)` | Use for a TensorFlow module or SavedModel directory, including Keras 2 exports. Pass batched examples to trace a missing signature. Use `save_keras` for Keras 3 models. |
| PyTorch | `luml.integrations.torch.save_torch(model, inputs, ...)` | Module by default; `format="exported"` requires eval mode and a dynamic batch. CPU and CUDA inference. |
| Transformers | `luml.integrations.transformers.save_transformers(pipeline, inputs=..., ...)` | Offline safetensors, task-derived human data signatures and request-scoped inference overrides. Also accepts a model with `tokenizer` and `task`. CPU and CUDA retain saved precision. |
| ONNX | `luml.integrations.onnx.save_onnx(model, ...)` | An `.onnx` path or `onnx.ModelProto`; tensor names, types and dynamic dimensions come from the graph. Portable pipeline, with external weights bundled. Always declares conditional CPU and CUDA dependencies, including CUDA/cuDNN runtime libraries. `cuda_runtime="13.0"` adds CUDA tags for ONNX Runtime 1.27–1.32 (`"12.8"` for 1.21–1.26), and a later version is declared unchecked with a warning; omitting it leaves only the CPU accelerator tag. Runtime versions follow the default PyPI GPU builds in the [ONNX Runtime CUDA documentation](https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html#requirements). The artifact pins the installed ONNX Runtime, so saving fails if that version cannot load the model, for example when `onnx` writes a newer IR version or opset: set `ir_version` and the opset to ones the runtime reads. Tensors of float32, float64, int32, int64, bool and string only. An output that has the name of an input is declared as `<name>_output`. No Python modules or custom operators. Use `flavor="onnx"` for file paths with the tracker. |
| Custom function | `luml.integrations.function.save_function(predict, inputs=..., ...)` | Explicit `flavor="function"` with `tracker.log_model`. |
| DSPy | `luml.integrations.dspy.save_dspy(program, path=..., ...)` | Typed signature required. Accepts an import path or factory. Configure the LM before saving; use `env_vars` for runtime secrets. A program defined in the calling script imports that script at runtime: put the packaging code under `if __name__ == "__main__":`. |
| LangGraph | `luml.integrations.langgraph.save_langgraph(graph, ...)` | `env_vars=["OPENAI_API_KEY"]` declares secrets the deployment must supply. |
| Pydantic AI | `luml.integrations.pydantic_ai.save_pydantic_ai(agent, ...)` | Import path or factory; injected dependencies require a factory returning `(agent, deps)`, which runs again for each request, so tools never share state across callers: keep it cheap, share expensive resources through a `functools.cache` helper, and do not cache the factory itself. History continuation is unaffected. Input `payload` contains `user_prompt` and optional `message_history`; outputs are `result` and reusable `message_history`. Defaults include imported provider packages. Declare secret names with `env_vars` and read them inside the factory; a captured value is rejected. An agent from the script you run is imported at load: keep `luml` imports under `if __name__ == "__main__":`. |

`tracker.log_model(model, inputs=...)` picks the function by the model's module
and passes the arguments below through.

- `inputs`: a sample of the training features. A DataFrame gives each column its
  name and type, and each column becomes one input of the model. Prefer a
  DataFrame with the real column names.
- `input_format` (XGBoost, LightGBM, CatBoost): keep the default `"unified"`, one
  input per feature. `"native"` takes one JSON payload; monitoring cannot read
  features from it.
- `path`: where to write the file. Default: a generated name in the working
  directory.
- `manifest_model_name`, `manifest_model_version`, `manifest_model_description`:
  the model's name, version and description in its manifest.

## Dependencies and local code

- `dependencies="default"`: the framework and its core packages, pinned to the
  installed versions.
- `extra_dependencies=["pandas==2.2.3"]`: add packages the model imports at load
  or predict time. Prefer this over replacing the defaults.
- `dependencies="all"`: every package the environment imports. Use it when you
  cannot list them.
- `extra_code_modules=["features.py"]`: bundle a local module or package that
  the model needs, such as a custom transformer class. Each entry is a path: a
  module file or a package folder. A file inside a package bundles the whole
  package, so `["src/mypkg/utils.py"]` and `["src/mypkg"]` both bundle `mypkg`.
- `extra_code_modules="auto"`: bundle every local package and module the session
  has imported from under the working directory. It warns when a bundled folder
  holds non-Python files. It does not find code outside the working directory;
  name that in a list.
- `extra_code_modules=None` or `[]`: bundle nothing. A local class that is not
  bundled is the most common reason an artifact fails elsewhere.
- The default is `"auto"` for `save_function`, `save_torch`, `save_keras`, `save_langgraph`, `save_pydantic_ai` and `save_dspy`,
  and `None` for the other functions. Through `tracker.log_model`, `None` keeps the
  function's default; pass `[]` to bundle nothing.

## Custom models (save_function)

`save_function` packages a function and its captured state without importing its
source script at runtime. Use it for models, rules engines, ensembles and LLM
chains without a built-in save function.

```python
import numpy as np

from luml.integrations.function import save_function


def predict(inputs, state):
    return {"y": inputs["amount"] * 2}


model_ref = save_function(
    predict,
    inputs={"amount": np.array([1.0, 2.0])},
    kind="tabular",
    path="rules.luml",
)
```

A DataFrame or mapping of names to numpy arrays gives one NDJSON input per
column. A plain JSON object or pydantic instance gives one JSON input named
`payload`; read it as `inputs["payload"]` in `predict`. Outputs are inferred by
running the function once on the example while saving. Return a mapping of
output names to arrays, JSON values or pydantic objects; a pydantic object is
returned as JSON.

A plain JSON example becomes a strict schema: every key in it is required, and
each type is taken from the example value. Use a pydantic model when a field is
optional or can be null.

For initialization, pass `load(context)`. It runs once at runtime warmup and
returns the `state` passed to each `predict(inputs, state)` call. Without it,
`state` is `None`. Saving also calls `load` once to infer the output schema.
`artifacts={"weights": "weights.json"}` bundles a local file that `load` reads
with `context.get_filepath("weights")`.

To save without running anything, pass `outputs`: a mapping of output names to
a pydantic model class or an example value, such as `np.zeros((1, 3))` for an
array of shape `["batch", 3]`. Saving then calls neither `load` nor `predict`,
so it needs no key and makes no model call, and `inputs` may be a pydantic
model class instead of an instance. Use this for LLM chains:

```python
import os

import pydantic
from pydantic import BaseModel

from luml.integrations.function import save_function


class Question(BaseModel):
    question: str


class Answer(BaseModel):
    answer: str


def load(context):
    return {"client": LLMClient(api_key=os.environ["LLM_API_KEY"])}


async def predict(inputs, state):
    question = Question.model_validate(inputs["payload"])
    text = await state["client"].complete(question.question)
    return {"result": Answer(answer=text)}


model_ref = save_function(
    predict,
    load=load,
    inputs=Question,
    outputs={"result": Answer},
    kind="llm",
    env_vars=["LLM_API_KEY"],
    extra_dependencies=[f"pydantic=={pydantic.VERSION}"],
)
```

`LLMClient` stands for your own async client; add its package to
`extra_dependencies` too.

`predict` may be `async def`. Async calls await it directly; sync calls run it
on one background event loop that lives as long as the model. Pass
`{"sync": f, "async": g}` to give each call style its own function; both must
return the same output names. `load` must be a sync function.

Local packages and modules that the function imports are bundled by default
(`extra_code_modules="auto"`, see above). The calling script and the function's
own single-file module are not bundled, because the function is stored by
value. Import local code at module level: an `import` inside the function body
fails at request time. Third-party packages need `extra_dependencies`,
including pydantic when the function uses it. The defaults include fnnx, numpy
and cloudpickle.

`env_vars=["OPENAI_API_KEY"]` declares runtime secret names without storing their
values. Set `kind="tabular"` or `kind="llm"` to tell the platform the model kind.
Use `tracker.log_model(predict, flavor="function", inputs=...)` to package and
store a function directly; functions are not detected by their module.

A `PyFunc` subclass can also be passed to `save_function`. It keeps its own
`warmup` and `compute` methods, and its whole source file is copied. Keep that
file small and free of import-time side effects.

## GPU packaging

The host chooses the device; the artifact never records the training device.
One artifact must load on CPU and CUDA, whether it was saved on CPU or CUDA.
Save weights with the framework's own saver and map them to the host device at
load time. Never move or change the caller's model while saving. Run save-time
checks on a copy loaded from the written file. Ship the CUDA load path in the
first version of a template, even while the platform runs models on CPU only:
templates travel inside each artifact, so updating the SDK cannot repair a
previously saved template.

### Dependencies and accelerator tags

`save_function` accepts strings and `Dependency` objects in both `dependencies`
and `extra_dependencies`. The shared builder supports the same objects:

```python
from luml.utils.packaging import (
    Dependency,
    PyfuncBuilder,
    accelerator_tags,
    cuda_build_name,
    strip_local_version,
)

version = strip_local_version("2.15.0+cu132")  # "2.15.0"
build = cuda_build_name("13.2")  # "cu132"
dependencies = [
    Dependency(
        f"torch=={version}",
        accelerators=["cpu"],
        extra_pip_args="--index-url https://download.pytorch.org/whl/cpu",
    ),
    Dependency(
        f"torch=={version}",
        accelerators=["cuda"],
        extra_pip_args=f"--index-url https://download.pytorch.org/whl/{build}",
    ),
]
```

This illustrates dependency declarations; choose a version and runtime for which
the framework publishes wheels. Each entry is written as an fnnx `PipDependency`
with `condition.accelerator` and `extra_pip_args`. Only `"cpu"` and `"cuda"` are
accepted in `accelerators`. `None` or an empty list applies to both. The temporary
`luml.utils.packaging.PyfuncBuilder` subclass supplies these fields until the fnnx
builder supports them. `save_keras` accepts these objects too. Other framework
save functions keep their current dependency declarations; use `save_function` or this shared builder for explicit
accelerator conditions.

Pin public package versions: strip local tags such as `+cpu` and `+cu132` from
all pinned packages. CUDA libraries come from the framework's pip wheels; the
host supplies the driver. Do not list `nvidia-*` packages by hand or add CUDA
as a conda build dependency. One artifact declares at most one CUDA build.

Add the result of `accelerator_tags(cuda_runtime)` to manifest producer tags
(`manifest_extra_producer_tags` for `save_function`). The helper always returns
`luml.ai::accelerator_cpu:v1`. With `"12.2"` it also returns
`luml.ai::accelerator_cuda12:v1` and `luml.ai::cuda_runtime_12_2:v1`; with `"13.2"`
it returns the corresponding CUDA 13 and 13.2 tags. `None` declares CPU only.
Artifacts with no accelerator tags are treated as CPU only by the platform for
now. The major tag is a coarse filter, and the exact runtime tag is looked up
in the platform's known-tag table. The accelerator passed to a model remains
`"cuda"`; neither the runtime version nor a device index is part of it.

For host matching, the same or a higher CUDA version is offered, with the lowest
matching option preselected. A lower minor in the same major is offered with a
warning; a lower major is hidden. An unknown exact runtime tag falls back to
the major tag.

### Device resolution in templates

Resolve the device once in `warmup` from `self.fnnx_context`. Templates cannot
import luml because the whole template file travels inside the artifact. Copy
this short function into the template; this PyTorch example imports `torch` in
that file:

```python
import torch


def resolve_device(context):
    accelerator = context.accelerator
    device = getattr(accelerator, "accelerator", accelerator)
    if not isinstance(device, str) or device.lower() not in ("cpu", "cuda"):
        raise ValueError("accelerator must be cpu or cuda")
    device = device.lower()
    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA was requested but is unavailable in this environment")
    return device
```

Both context shapes must work: at save time `context.accelerator` is the string
`"cpu"` or `"cuda"`; current fnnx runtimes give a `DeviceMap` object whose
`.accelerator` attribute is that string. For example:

```python
from types import SimpleNamespace

resolve_device(SimpleNamespace(accelerator="cpu"))
resolve_device(SimpleNamespace(accelerator=SimpleNamespace(accelerator="cpu")))
```

Return exactly lower-case `"cpu"` or `"cuda"`. Reject `"gpu"`, `"auto"`, `"mps"`
and `"cuda:0"` (and every other index): dependency conditions match accelerator
names exactly. `"cuda"` means the first visible GPU. Device configuration does
not supply an index to the template. Check availability before loading weights
and report an unavailable CUDA environment clearly; never silently use CPU.
Use each framework's equivalent availability check in other templates.

Inputs and outputs cross the model boundary as numpy arrays on CPU. Run in
inference mode. Serialize compute calls or batch them: one GPU, one worker.

Run the CPU path end to end in CI. Mark GPU tests and skip them without a GPU;
before merging a framework integration, run all four save/load combinations on
a GPU host: CPU to CPU, CPU to CUDA, CUDA to CPU, CUDA to CUDA. Install the GPU
build of the pinned version for CUDA runs. Check that `env.json` contains both
accelerator entries when the integration declares separate builds.

The fresh-environment check defaults to CPU. To select CUDA dependencies and
run with CUDA, use:

```bash
python verify_artifact.py model.luml inputs.json --accelerator cuda
```

It filters accelerator, operating-system and platform conditions. Dependencies
that share `extra_pip_args` are installed together in their own step with those
options, so an index option such as `--index-url` serves only its dependencies;
the rest come from the default index, and a later step never replaces a package
installed from its own index. A `--hash` option stays on its dependency's line.
A CUDA run needs an available GPU environment.

## Advanced custom models (PyfuncBuilder)

Use a custom `PyFunc` for any model without a `save_*` function: a
statistical model, an ensemble, an LLM chain, a rules engine.

How it works:

- `PyfuncBuilder(pyfunc=YourClass)` copies **the whole source file** that defines
  the class into the artifact. Keep the class in its own small module. Every
  import in that file must be available in the artifact's environment.
- The class implements `warmup()` (load once), `compute()` and `compute_async()`.
  All three are abstract; leaving one out fails at load time.
- Files are added with `add_file(path, name)` and read back with
  `self.fnnx_context.get_filepath(name)`. Small settings go through
  `set_extra_values({...})` and `self.fnnx_context.get_value(key)`.
- Every package the model imports at runtime is declared with
  `add_runtime_dependency("package==version")`, including numpy, which array
  inputs need. `add_fnnx_runtime_dependency()` adds fnnx itself.
- Conda packages the environment needs before pip runs (system libraries,
  compilers) go in `add_build_dependency("package")`.
- Local helper modules go in `add_module("helpers.py")`: the path of a module
  file or a package folder.

### Tabular model

`tabular_pyfunc.py`, the file that is copied into the artifact:

```python
from fnnx.variants.pyfunc import PyFunc


class TabularModel(PyFunc):
    def warmup(self) -> None:
        import cloudpickle
        import numpy as np

        self.np = np
        with open(self.fnnx_context.get_filepath("model.pkl"), "rb") as file:
            self.model = cloudpickle.load(file)
        self.features = self.fnnx_context.get_value("features")

    def compute(self, inputs: dict, dynamic_attributes: dict) -> dict:
        rows = self.np.column_stack([inputs[name] for name in self.features])
        return {"y": self.model.predict(rows)}

    async def compute_async(self, inputs: dict, dynamic_attributes: dict) -> dict:
        return self.compute(inputs, dynamic_attributes)
```

The build script:

```python
import tempfile
from importlib.metadata import version

import cloudpickle
from fnnx.extras.builder import PyfuncBuilder
from fnnx.extras.pydantic_models.manifest import NDJSON

from luml import PRODUCER_NAME
from luml.artifacts.model import ModelReference
from tabular_pyfunc import TabularModel

features = list(X_train.columns)

builder = PyfuncBuilder(pyfunc=TabularModel, model_name="churn-ranker")
builder.set_producer_info(
    name=PRODUCER_NAME,
    version=version("luml_sdk"),
    tags=[f"{PRODUCER_NAME}::kind_tabular:v1"],
)
for name in features:
    builder.add_input(
        NDJSON(name=name, content_type="NDJSON", dtype="Array[float]", shape=["batch"])
    )
builder.add_output(
    NDJSON(name="y", content_type="NDJSON", dtype="Array[float]", shape=["batch"])
)
builder.set_extra_values({"features": features})

with tempfile.NamedTemporaryFile(suffix=".pkl", delete=False) as file:
    cloudpickle.dump(model, file)
builder.add_file(file.name, "model.pkl")

builder.add_fnnx_runtime_dependency()
for package in ["numpy", "cloudpickle", "scikit-learn"]:
    builder.add_runtime_dependency(f"{package}=={version(package)}")

builder.save("churn-ranker.luml")
model_ref = ModelReference("churn-ranker.luml")
```

- One input per feature, named like the training columns. Monitoring matches
  live requests to the profile by these names.
- The kind tag (`kind_tabular` or `kind_llm`) tells the platform what kind of
  model this is.
- A class defined in a local module is pickled by reference: the artifact then
  needs that module. Either bundle it with `add_module`, or call
  `cloudpickle.register_pickle_by_value(module)` before `cloudpickle.dump` so the
  class travels inside the pickle.

### LLM chain

An LLM chain takes and returns JSON. The API key is declared as a runtime secret,
so the deployment asks for it and the artifact never contains it.

`chain_pyfunc.py`:

```python
from fnnx.variants.pyfunc import PyFunc


class SupportAnswer(PyFunc):
    def warmup(self) -> None:
        from openai import OpenAI

        self.client = OpenAI()
        self.model = self.fnnx_context.get_value("model")
        self.system_prompt = self.fnnx_context.get_value("system_prompt")

    def compute(self, inputs: dict, dynamic_attributes: dict) -> dict:
        question = inputs["payload"]["question"]
        response = self.client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": self.system_prompt},
                {"role": "user", "content": question},
            ],
        )
        return {"answer": {"text": response.choices[0].message.content}}

    async def compute_async(self, inputs: dict, dynamic_attributes: dict) -> dict:
        return self.compute(inputs, dynamic_attributes)
```

The build script:

```python
from importlib.metadata import version

from fnnx.extras.builder import PyfuncBuilder
from fnnx.extras.pydantic_models.manifest import JSON, Var
from pydantic import BaseModel

from luml import PRODUCER_NAME
from chain_pyfunc import SupportAnswer


class Question(BaseModel):
    question: str


class Answer(BaseModel):
    text: str


builder = PyfuncBuilder(pyfunc=SupportAnswer, model_name="support-answer")
builder.set_producer_info(
    name=PRODUCER_NAME,
    version=version("luml_sdk"),
    tags=[f"{PRODUCER_NAME}::kind_llm:v1"],
)
builder.define_dtype("ext::question", Question)
builder.define_dtype("ext::answer", Answer)
builder.add_input(JSON(name="payload", content_type="JSON", dtype="ext::question"))
builder.add_output(JSON(name="answer", content_type="JSON", dtype="ext::answer"))
builder.add_env_var(
    Var(
        name="OPENAI_API_KEY",
        description="OpenAI API key",
        tags=["dataforce.studio::runtime_secret:v1"],
    )
)
builder.set_extra_values({"model": "gpt-4.1-mini", "system_prompt": SYSTEM_PROMPT})
builder.add_fnnx_runtime_dependency()
builder.add_runtime_dependency(f"openai=={version('openai')}")
builder.save("support-answer.luml")
```

Put the prompts and the model name in the artifact (`set_extra_values` or
`add_file`), not in code that reads them from the project at runtime.

## Model cards

A card is an HTML page stored in the artifact and shown in the registry.

```python
from luml import CardBuilder

card = CardBuilder(title="Churn ranker")
card.write_heading("Performance", level=2)
card.write_markdown("Trained on **90 days** of events.")
card.write(metrics_frame)   # DataFrame, matplotlib or plotly figure, PIL image, bytes, Path
model_ref.add_model_card(card)
```

`write()` inlines images and tables, so the card is one portable page. Add the
card to a model you saved yourself, before logging or uploading it. The
`ModelReference` that `log_model` returns points into the store; do not modify
it.
