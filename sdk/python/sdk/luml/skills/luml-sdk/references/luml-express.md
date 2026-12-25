# Train Express models in Python

`luml-express` runs the same training and export code as the browser's
Express page. Use Python 3.12 or later and choose the extra for the task.

| Task | Package |
| --- | --- |
| Tabular classification or regression | `luml-express[tabular]` |
| Time series forecasting | `luml-express[forecasting]` |
| Train a prompt graph | `luml-express[prompt-optimization]` |
| Run a saved prompt graph | `luml-express[prompt-opt]` |

From the LUML repository root, run your script against the local packages.
Replace `tabular` with the extra you need. The `worker` extra combines all
three training extras.

```bash
uv run --project wasm/packages/luml-express --python 3.12 --frozen --no-dev --extra tabular python train.py
```

Each fitted model's `save()` returns artifact bytes. `save("model.luml")` also
writes the file. To [log the model](tracking.md), wrap the saved path in a
`ModelReference` and pass it to `tracker.log_model`. Tabular and forecasting
artifacts already include a native model card.

## Tabular classification and regression

Pass a pandas DataFrame with the target and any group columns to `fit`.
Here `train` contains several observations per account. `new_accounts`
contains only the feature columns.

```python
from luml.artifacts.model import ModelReference
from luml.experiments.tracker import ExperimentTracker
from luml_express.tabular import TabularModel

with ExperimentTracker() as tracker:
    tracker.start_experiment(name="churn")
    model = TabularModel.fit(
        train, target="churn", task="tabular_classification",
        preset="fast", groups=["account_id"],
    )
    labels = model.predict(new_accounts)
    tracker.log_static("balanced_accuracy", model.test_metrics["BACC"])
    model.save("churn.luml")
    stored = tracker.log_model(ModelReference("churn.luml"), name="churn")
```

To predict a continuous value such as revenue, use `task="tabular_regression"`.
The default preset is `"balanced"`. Omit `time_limit` for `"fast"` and
`"balanced"`. The `"best"` preset requires a positive time limit in seconds,
for example `preset="best", time_limit=120`. The limit is approximate.

Rows matching on **all** columns in `groups` stay together in every split
and fold. Express excludes those columns from the features. Omit `groups`
to use Falcon's default grouping. Saving embeds the
[monitoring profile](monitoring.md), including class names and probability
summaries for classification.

## Forecasting

Provide at least 12 consecutive periods of history with dates and a numeric
target. The pipeline combines rows in the same period using `aggregation="mean"`
by default. Use `"sum"` for totals such as monthly sales.

```python
from luml_express.forecasting import ForecastingPipeline

pipeline = ForecastingPipeline.fit(
    history, date_col="date", target_col="sales", frequency="month", aggregation="sum"
)
forecast = pipeline.predict(history, horizon=3)
pipeline.save("sales.luml")
```

The horizon counts periods at the chosen frequency (`day`, `week`, `month`,
`quarter` or `year`). Each record here has a date, `predicted_sales` and its
`_lower` and `_upper` bounds. Supply the latest history on every prediction,
with at least `pipeline.min_history` periods.

List additional numeric predictors in `aux_cols`. The pipeline forecasts
them unless you also list them in `known_future_cols`. For those columns,
pass a `future` DataFrame to `predict` containing just the date and the
known values for every period in the horizon.

## Prompt optimization

The teacher proposes instructions and examples. The student runs the saved
graph. Training sends examples to the providers and can store selected
examples in the artifact. Use data suitable for both purposes.

Match the DataFrame columns to the graph's input and output field names.
Both `fit` and `predict` are asynchronous.

```python
import asyncio
import os

import pandas as pd
from luml_express.prompt_optimization import (
    AnthropicProvider, Field, Graph, InputNode, OpenAIProvider,
    OutputNode, Processor, PromptOptimizationModel,
)

text = Field("text", "string")
topic = Field("topic", "string", allowed_values=["billing", "access"])
entry = InputNode([text])
classify = Processor([text], [topic])
classify.set_instruction("Route the support ticket to billing or access.")
output = OutputNode([topic])
graph = Graph()
for node in (entry, classify, output):
    graph.add_node(node)
graph.connect(entry, "text", classify, "text")
graph.connect(classify, "topic", output, "topic")

tickets = pd.DataFrame({
    "text": ["Charged twice", "Forgot password", "Refund status", "Locked out"],
    "topic": ["billing", "access", "billing", "access"],
})


async def main() -> None:
    model = await PromptOptimizationModel.fit(
        tickets, graph,
        teacher=AnthropicProvider(api_key=os.environ["ANTHROPIC_API_KEY"]),
        student=OpenAIProvider(api_key=os.environ["OPENAI_API_KEY"]),
        evaluation_mode="Exact match",
        call_budget=64,
    )
    print(await model.predict({"text": "Where is my invoice?"}))
    model.save("tickets.luml")


asyncio.run(main())
```

Set `evaluation_mode` explicitly for labeled data. Use `"Exact match"` for
exact outputs or `"LLM-as-a-judge"` with a nonempty `criteria_list` of
strings. Passing `None` for data or leaving the mode at `"None"` gives
zero-shot training. One labeled row can supply a demonstration. With two
or more labeled rows, search keeps the original graph unless a candidate
scores higher on the validation set. The training `call_budget` defaults to
512 completions across both models, including judging and retries.

For a Custom endpoint, choose the provider matching its API format, for
example `OpenAIProvider(base_url="https://example.org/v1", model="support")`.
Both providers accept a custom `base_url` with an explicit `model` and an
optional `api_key`. A bare host uses `/v1`. An explicit path is the API root.
Keep credentials out of the URL.

## Run a saved prompt graph

Use the version of `luml-express[prompt-opt]` pinned in the artifact.
It runs with fnnx and the HTTP client alone. The graph and student model
are fixed in the artifact. Supply the student's key as the secret dynamic
attribute `api_key` so it can rotate without redeployment.

```python
import os

from fnnx.runtime import Runtime

answer = Runtime("tickets.luml").compute(
    {"in": {"text": "Where is my invoice?"}},
    dynamic_attributes={"api_key": os.environ["OPENAI_API_KEY"]},
)["out"]
```

Only Custom accepts an empty key and a `LUML_LLM_BASE_URL` environment
override. If unset, the runtime calls the URL used in training. The browser
Runtime page supports tabular artifacts only.
