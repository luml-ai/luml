# LUML SDK

Python SDK for ML experiment tracking. LUML lets you log metrics, parameters, models, evaluations, and LLM traces as your experiments run — either locally (SQLite) or synced to the LUML cloud platform.

**Main use cases:**
- Track training runs: log hyperparameters, metrics over time, final models
- Run and score evaluations on LLM or classical ML outputs
- Capture LLM traces automatically via OpenTelemetry instrumentation
- Upload experiments and models to the LUML platform for sharing and collaboration

## Installation

```bash
pip install luml-sdk
```

With optional extras:

```bash
pip install "luml-sdk[tracing]"          # LLM tracing via OpenTelemetry
pip install "luml-sdk[datasets]"         # pandas / pyarrow support
pip install "luml-sdk[datasets-hf]"      # Hugging Face datasets
pip install "luml-sdk[datasets-polars]"  # polars
pip install "luml-sdk[llm]"              # OpenAI-compatible LLM client
pip install "luml-sdk[flow]"             # expose a running Flow through a LUML relay
```

## Usage

```python
from luml.experiments.tracker import ExperimentTracker

tracker = ExperimentTracker("sqlite://./experiments")

tracker.start_experiment(name="gbm_baseline", group="iris", tags=["baseline"])
tracker.log_static("learning_rate", 0.1)
for step in range(100):
    tracker.log_dynamic("loss", 1.0 / (step + 1), step=step)
tracker.end_experiment()
```

The experiment is written to the `experiments` folder next to the script. [Flow](https://pypi.org/project/lumlflow/) shows it in the browser:

```bash
pip install lumlflow
lumlflow ui --path ./experiments
```

The [SDK tutorial](https://docs.luml.ai/guides/Integrations/sdk_tutorial) continues from here: packaging a model, linking it to the experiment, attachments, a model card, and uploading to LUML.

## Getting your API key

To upload experiments to the LUML platform you need an API key.

1. Go to [luml.ai](https://luml.ai) and log in
2. Open **Settings** → **API Keys**
3. Click **Generate new key** and copy it

![API key settings page](https://raw.githubusercontent.com/luml-ai/luml/main/sdk/python/api/docs/images/api_key.webp)

Set it as an environment variable:

```bash
export LUML_API_KEY=your_api_key_here
```

## Upgrading to 0.6

- 0.6 migrates an experiment created by an earlier version the first time it logs a metric to it. After that, 0.5 can still read the experiment but can no longer log metrics to it, so upgrade every process that logs metrics to the same experiments together, and do not go back to 0.5 to keep logging to them.
- `log_dynamic` steps must be integers. A fractional step raises `TypeError`.

The [release notes](https://docs.luml.ai/release-notes/sdk) list every change.

## Documentation

- [SDK tutorial](https://docs.luml.ai/guides/Integrations/sdk_tutorial)
- [Experiment tracker](https://docs.luml.ai/sdk/experiments/tracker)
- [Relayed flows](https://docs.luml.ai/apps/lumlflow/relayed_flows), for the `flow` extra
- [Release notes](https://docs.luml.ai/release-notes/sdk)
