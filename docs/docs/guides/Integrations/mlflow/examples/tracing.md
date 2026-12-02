---
title: tracing.py
sidebar_position: 4
description: "Recording the traces of an LLM application inside a run"
---

Tracing: record what an LLM application did, inside a run.

MLflow tracing works through the plugin unchanged: `@mlflow.trace` and
`mlflow.start_span` record spans, and each call of the outermost traced
function becomes one trace. The traces are stored with the run, which is a
LUML experiment, and are shown on the Traces tab of that experiment in Flow
and, after the upload, on the platform.

One rule is specific to LUML: a trace needs an active run. MLflow can store a
trace without a run, LUML cannot, so spans recorded outside
`mlflow.start_run()` are dropped with a warning. The last function shows it.

The script calls no LLM, so it runs without any provider key; the two "model"
functions stand in for a retriever and a chat model.

```python
import mlflow

TRACKING_URI = "luml://local"
EXPERIMENT = "support_bot"

QUESTIONS = [
    "How long do refunds take?",
    "How do I reach support?",
]

DOCUMENTS = {
    "refund": "Refunds are returned to the original payment method in 5 days.",
    "support": "Support answers by email within one working day.",
}


@mlflow.trace(span_type="RETRIEVER")
def retrieve(question: str) -> list[str]:
    words = question.lower()
    return [text for topic, text in DOCUMENTS.items() if topic in words]


@mlflow.trace(span_type="CHAT_MODEL")
def generate(question: str, documents: list[str]) -> str:
    return " ".join(documents) or "I do not know."


@mlflow.trace
def answer(question: str) -> str:
    documents = retrieve(question)

    # A span for a step that is not a function of its own
    with mlflow.start_span(name="check_context") as span:
        span.set_inputs({"documents": len(documents)})
        span.set_outputs({"grounded": bool(documents)})

    return generate(question, documents)


def run_with_traces() -> str:
    mlflow.set_tracking_uri(TRACKING_URI)
    mlflow.set_experiment(EXPERIMENT)

    with mlflow.start_run(run_name="keyword_retriever") as run:
        mlflow.log_param("retriever", "keyword")
        for question in QUESTIONS:
            print(f"{question} -> {answer(question)}")

    # Traces are written in the background: wait for them before reading back
    mlflow.flush_trace_async_logging()
    return run.info.experiment_id


def read_traces_back(experiment_id: str) -> None:
    traces = mlflow.search_traces(locations=[experiment_id], return_type="list")
    for trace in traces:
        names = [span.name for span in trace.data.spans]
        print(f"{trace.info.trace_id}: {len(names)} spans {names}")


def trace_without_a_run() -> None:
    # No run is active here, so this trace is dropped and a warning is logged
    answer("Is this stored?")
    mlflow.flush_trace_async_logging()


if __name__ == "__main__":
    experiment = run_with_traces()
    read_traces_back(experiment)
    trace_without_a_run()
    read_traces_back(experiment)
```
