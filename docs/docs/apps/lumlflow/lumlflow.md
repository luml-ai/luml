---
sidebar_label: 'Overview'
sidebar_position: 1
title: Flow
sidebar_custom_props: { icon: 'LineChart' }
---

# Flow

Flow is a local application for machine learning work. It has two parts. **Experiments** shows the experiment runs that the LUML SDK records. **Notebooks** are agentic notebooks that you and an AI agent work on together.

The Experiments part is for inspecting and managing machine learning experiment runs produced by the LUML SDK. It reads experiments from a local store populated by the SDK's `ExperimentTracker` and provides a structured interface for parameters, metrics, logged models, traces, and evaluation results. Once a run has been validated locally, it can be promoted to the central [Registry](../../documentation/Modules/Registry/registry.md) for long-term storage and reuse.

Run `lumlflow ui` in your project folder. The command starts a local server and opens the interface in the browser. Flow reads experiments from `~/.luml/experiments` by default. To read another store, add `--path <store>`.

```bash
uv tool install lumlflow
lumlflow ui
```

Flow takes its settings from environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `LUML_BACKEND_STORE_URI` | `~/.luml/experiments` | The experiment store; `--path` overrides it. |
| `LUML_API_KEY` | — | Key for uploading to LUML, used when no key is saved in Flow. |
| `LUML_BASE_URL` | `https://api.luml.ai` | Address of the LUML API. |
| `LUMLFLOW_SESSION_TOKEN` | generated, kept in `.lumlflow-session-token` next to the store | Session token that guards the Flow API. |

Since lumlflow 0.4.0, Flow does not read a `.env` file, and ignores one without a warning. If the store or the API key used to come from `.env`, Flow now shows the default store and asks for the key. Load the file in the shell before starting Flow:

```bash
set -a; source .env; set +a
lumlflow ui
```

For experiments to surface correctly in Flow, the producing code must use the LUML SDK to record runs. See the [SDK documentation](../../sdk/experiments/tracker.md) for the logging API.

## Notebooks

The **Notebooks** tab holds agentic notebooks. You and an AI agent write and run Python cells there together. See [Notebooks](./notebooks/overview.md).

## Home Screen

The home screen is the entry point of the application and consists of two regions: a row of informational cards at the top, and a list of experiment groups below.

![](/img/lumlflow_groups.webp)

Below the cards, the home screen lists every experiment group defined in the project. Each experiment belongs to a certain group, which lets users organize runs by project, task type, or research direction. Selecting a group opens its experiments list.

## Experiments List

The experiments list displays every run within the selected group as a structured table. Each row corresponds to a single experiment and exposes both the metadata captured automatically by the SDK and the fields supplied by the user at logging time. The default columns include the experiment ID, name, description, creation time, tags, status (`pending`, `completed`, or `canceled`), the source `.py` file from which the run was launched, any logged models, and the run's static parameters and dynamic metrics.

![](/img/lumlflow_experiments.webp)

The list supports sorting on any column, in either direction. Sorting on metric or parameter columns is the typical way to surface the best-performing configurations within a group.

Visible columns can be customized to match the user's current focus. Columns can be hidden, reordered, or restored, and the configuration persists for the active session.

A SQL-like search bar accepts expressions over parameter and metric values. Queries such as `accuracy >= 0.8` or `loss <= 0.4` return only the experiments that satisfy the condition, which makes it practical to navigate groups containing many runs.

Selecting a row opens the detailed view for that experiment. See [Experiment View](./experiment_view.md).
