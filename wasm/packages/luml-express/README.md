# luml-express

Trains the models behind the [Express Tasks](https://docs.luml.ai/documentation/Modules/express_tasks) of [LUML](https://luml.ai): tabular classification and regression, time-series forecasting and prompt optimization. Each model is saved as a [`.luml` file](https://docs.luml.ai/documentation/Core-Concepts/luml_model) with a model card, ready for the LUML registry and for deployment.

The LUML app runs this package in the browser with Pyodide. The same code runs in regular Python.

Requires Python 3.12 or later.

## Installation

Each task has an extra of its own:

```bash
pip install "luml-express[tabular]"
pip install "luml-express[forecasting]"
pip install "luml-express[prompt-optimization]"
```

The extras pin exact versions of numpy, pandas, scipy and the other scientific packages, so install the package into an environment of its own.

## Tabular models

`TabularModel.fit` trains a classifier or a regressor on a data frame. It handles missing values and mixed column types, splits the data and picks the model:

```python
import pandas as pd
from luml_express.tabular import TabularModel

data = pd.read_csv("churn.csv")
model = TabularModel.fit(data, target="churned", task="tabular_classification")

print(model.test_metrics)
print(model.importances)

predictions = model.predict(data.drop(columns=["churned"]))
model.save("churn.luml")
```

- `task` is `tabular_classification` or `tabular_regression`.
- `preset` is `fast`, `balanced` or `best`. The default is `balanced`. `best` tunes gradient boosting with Optuna and needs a `time_limit` in seconds.
- `groups` names the columns whose equal values keep rows together in every split, such as a customer id. Group columns are not used as features.

The saved model also carries a reference profile of the training data, which LUML uses to monitor a deployment for drift.

## Forecasting

`ForecastingPipeline.fit` fits a SARIMAX model to a time series and chooses its orders automatically:

```python
import pandas as pd
from luml_express.forecasting import ForecastingPipeline

data = pd.read_csv("sales.csv")
pipeline = ForecastingPipeline.fit(
    data,
    date_col="month",
    target_col="sales",
    aux_cols=["price", "promo"],
    known_future_cols=["promo"],
    frequency="month",
)

print(pipeline.test_metrics)

future = [
    {"month": "2026-01-01", "promo": 1},
    {"month": "2026-02-01", "promo": 0},
    {"month": "2026-03-01", "promo": 0},
]
forecast = pipeline.predict(data, horizon=3, future=future)
pipeline.save("sales.luml")
```

- `frequency` is `day`, `week`, `month`, `quarter` or `year`. The dates must form a grid without gaps at that frequency. Rows that fall into the same period are combined with `aggregation`, which is `mean` or `sum`.
- `aux_cols` are numeric columns that help to predict the target. The pipeline forecasts each of them as well, except the ones in `known_future_cols`: their future values are passed to `predict` as `future`.
- Training needs at least 12 rows.

`predict` takes the history to continue from and returns one record per forecast date, with `predicted_<target>` and the bounds of its 95% interval in `predicted_<target>_lower` and `predicted_<target>_upper`. `future` needs a value for every forecast date.

## Prompt optimization

A prompt-optimization model is a graph of LLM steps. An `InputNode` and an `OutputNode` declare the fields that go in and come out, a `Processor` turns its inputs into its outputs, and a `Gate` routes the flow to one of its classes. `PromptOptimizationModel.fit` writes the prompts of the steps: a teacher model tunes them for the student model that will run the graph.

```python
import asyncio

import pandas as pd
from luml_express.prompt_optimization import (
    AnthropicProvider,
    Field,
    Graph,
    InputNode,
    OutputNode,
    Processor,
    PromptOptimizationModel,
)

text, summary = Field("text", "string"), Field("summary", "string")
entry = InputNode([text])
summarize = Processor([text], [summary])
result = OutputNode([summary])

graph = Graph()
for node in (entry, summarize, result):
    graph.add_node(node)
graph.connect(entry, "text", summarize, "text")
graph.connect(summarize, "summary", result, "summary")

student = AnthropicProvider(api_key="...", model="<a small model>")
teacher = AnthropicProvider(api_key="...")


async def main() -> None:
    model = await PromptOptimizationModel.fit(
        pd.read_csv("summaries.csv"),
        graph,
        student=student,
        teacher=teacher,
        task_description="Summarize a support ticket in one sentence.",
        evaluation_mode="LLM-as-a-judge",
        criteria_list=["The summary names the problem the customer has."],
    )
    print(await model.predict({"text": "The export button does nothing."}))
    model.save("summarizer.luml")


asyncio.run(main())
```

- The training data has one column for every input and output field of the graph.
- `evaluation_mode` is `Exact match`, `LLM-as-a-judge` or `None`. With `None`, or without data, the prompts are written from the graph and the task description alone.
- `call_budget` limits the number of LLM calls that training may make, for both models together. The default is 512.
- `OpenAIProvider` and `AnthropicProvider` each have a default model. `base_url` points a provider at another endpoint that speaks the same API, and then `model` is required.

## Saved models

`save()` returns the bytes of the `.luml` file and writes them to the path when one is given. The file holds the model, its metrics and a model card that LUML shows in the registry.

## Documentation

- [Express Tasks](https://docs.luml.ai/documentation/Modules/express_tasks)
- [LUML documentation](https://docs.luml.ai)
