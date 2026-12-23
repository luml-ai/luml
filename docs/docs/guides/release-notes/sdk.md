---
title: "luml-sdk"
slug: "/release-notes/sdk"
sidebar_position: 1
description: "What changed in each version of luml-sdk"
---

## 0.7.0

### Before you upgrade

- `luml-sdk` requires `numpy` 2 and `fnnx` 0.2. An environment that pins
  `numpy` 1 cannot install this version. `pyyaml` is a new dependency, and
  `pyfnx-utils` is no longer installed.
- The reference profile of a model is stored as fnnx metadata, under
  `meta_artifacts/`, and no longer as `reference_profile.json` at the root of
  the artifact. A model that `luml-sdk` 0.6 saved with reference data keeps
  the old layout, which `read_reference_profile` and the model server of this
  release do not read. Save such a model again to monitor it.
- The `flow` extra requires `luml-api` 0.7 and `luml-relay` 0.1.2.

### Added

- `save_function` packages a Python function or a `PyFunc` subclass as a
  model. The function is stored by value, so starting the model does not run
  the script that defined it. Schemas come from example inputs and outputs,
  and an optional loader prepares state from bundled files. Install the
  `function` extra.
- `save_torch` packages a PyTorch module, or an exported program that accepts
  dynamic batches. The same artifact loads on CPU and on CUDA. Install the
  `torch` extra.
- `save_transformers` packages a Transformers text pipeline with its
  safetensors weights and tokenizer. The signature follows the task, the
  inference settings are stored with the model and a request can override
  them. Install the `transformers` extra.
- `save_onnx` packages an ONNX file or an in-memory ONNX model and keeps its
  tensor schemas and external weights. Install the `onnx` extra.
- `save_dspy` packages a typed DSPy program with its optimized prompts and
  demonstrations. Install the `dspy` extra.
- `save_pydantic_ai` packages a Pydantic AI agent with typed outputs and a
  conversation history that callers can pass between requests. Install the
  `pydantic-ai` extra.
- `ExperimentTracker.log_model` recognises `torch`, `transformers`, `onnx`,
  `dspy` and `pydantic_ai` models. A function is never detected: pass
  `flavor="function"`.
- A model can declare pip dependencies with a condition and with pip options,
  for example different packages for CPU and CUDA environments.
- The `luml-inspect` command and the `luml.inspect` module read experiments
  from the local store, `.luml` files and artifacts on the platform
  (`luml://ORGANIZATION_ID/ORBIT_ID/COLLECTION_ID/ARTIFACT_ID` with
  `LUML_API_KEY`): parameters, metrics and their history, traces, evals,
  attachments, a comparison of runs, and the manifest, files, card and
  metadata of an artifact. `--json` writes JSON. Install the `inspect` extra.
  The command shipped with `luml-prisma` before.
- `python -m luml pack-skill <folder>` and `pack_skill` pack a skill folder
  with its `SKILL.md` into a skill artifact, and `SkillReference` checks one.
- A model card follows the light or dark colour scheme of the system, and of
  the page that embeds it.
- The agent skill that ships with the package covers LUML Express.

### Changed

- `ModelReference.get_manifest()` and the `info()` of a dataset apply the
  manifest patches of an artifact.

### Fixed

- A packaged LangGraph workflow accepts partial state updates and chat
  messages given as roles, as the graph itself does. An explicit input schema
  keeps its required fields, and a calling script that the graph does not need
  is no longer bundled.
- Dependencies installed outside the site-packages directories, as with
  `uv run --with`, are recorded in the artifact. A warning is shown when no
  dependency is found, or when a saved graph does not list LangGraph.

## 0.6.0

### Before you upgrade

- Experiments have a new layout for metrics. An experiment created by an
  earlier version is migrated the first time this version logs a metric to it.
  Reading it, and writing tags, spans or evals, does not migrate it.
- After that, `luml-sdk` 0.5 can still read the experiment but can no longer
  log metrics to it: it fails with `upgrade luml-sdk to write to it`. Upgrade
  every process that logs metrics to the same experiments, such as a cluster
  job and a notebook, together, and do not go back to 0.5 to keep logging to
  an experiment that 0.6 has written to.
- `log_dynamic` steps must be integers. A fractional step raises `TypeError`.
  Experiments that already hold fractional steps stay readable.

### Added

- One experiment with tens of millions of metric points opens in seconds in
  Flow and on the platform. Metrics are stored in buckets that charts read
  instead of the raw points, and an uploaded experiment is read in parts.
- `get_trace_structure` returns the span tree of a trace without payloads, and
  `get_span` returns one span. `get_trace` is unchanged.
- A point logged without a step gets its step inside the write, so two
  processes that log the same metric never get the same step.
- An agent skill written for the installed version ships with the package:
  `python -m luml skills list`, `show <name>` and `files <name>`.

### Changed

- An export writes a temporary file and renames it when it is complete. A
  failed export leaves an earlier file at the same path as it was.
- The `datasets-hf` extra accepts `datasets` 4 and 5.

### Fixed

- `RelayedFlow` closes its API clients when it stops, when starting fails and
  when serving ends.
- Windows: lock files of the artifact cache are no longer left behind, and a
  relayed flow no longer times out on loopback connections or leaves its
  processes running.

## 0.5.0

### Before you upgrade

- Experiment IDs must be 1 to 128 ASCII letters, digits, underscores or
  hyphens. Any other ID raises `ValueError`, also for an experiment that is
  already in a store. Generated IDs are UUIDs and are not affected.
- `start_experiment` raises `ValueError` when `experiment_id` names an
  experiment that already exists. Earlier versions replaced the stored
  experiment.

### Added

- `luml.flow.RelayedFlow` shows a local Flow instance on an orbit's Flow page
  while it runs. Use it as a context manager, or call `start` and `stop`. It
  needs the new `flow` extra.
- `RelayedFlow` exposes a Flow that already answers on the port. If none
  answers, it starts `lumlflow ui` on `store_path` and stops it with the
  flow, which needs the `lumlflow` command on the path.
- `RelayedFlow` accepts `session_token` for a running Flow that guards its API
  with a session token.
- `delete_remote_artifact` accepts `expected_artifact_id` and then deletes the
  mapping only if it still points to that artifact.

### Changed

- The `datasets` extra requires `pyarrow` 17 or newer and accepts versions up
  to 26.

### Fixed

- `log_dynamic` without `step` counts steps up from 0. Earlier, a metric
  logged only without `step` kept overwriting step 0.
- Models logged to one experiment with the same file name no longer overwrite
  each other. Each model file is stored in its own directory,
  `models/<model id>/`. Models logged by earlier versions keep their paths.
- Logging to one store from several threads no longer loses metrics or fails,
  and a database connection that is still in use is no longer closed.
- `log_static` accepts NumPy scalars and stores them as Python values.
- An experiment search with `tags = "name"` or `tags != "name"` matches
  individual tags. Earlier it compared the value with the whole tag list.
- Cursor pagination returns every row exactly once when some rows have no
  value in the sort column, for example evals sorted by a score that not
  every sample has.
- `save_sklearn` accepts a DataFrame with pandas extension dtypes such as
  `Int64` and `string`.
- `luml.experiments.evaluation` imports without the `tracing` extra.
  `evaluate` and the built-in scorers still need the extra and name it in the
  `ImportError`.
- `luml.utils.packaging` imports without SciPy.
- `load_dataset` checks that a cache directory holds the requested archive
  before it reuses the extracted files, and removes an extraction lock left
  by a process that no longer runs.
- An `ExperimentTracker` that is no longer referenced is garbage-collected and
  its database connections are closed. Earlier, every tracker stayed alive
  until the process exited.
- `s3-proxy` answers `400 InvalidArgument` to a key that resolves outside its
  bucket. Earlier it dropped the connection.
- Windows: `save_lightgbm`, `save_xgboost` and `save_catboost` no longer fail
  because the temporary model file is locked, and `delete_experiment` and
  `delete_group` no longer fail with `PermissionError`.

### Security

- An experiment ID or an attachment name can no longer point outside the
  store. Absolute paths, `..` segments and symlinks that leave the store raise
  `ValueError` before any file is read, written or deleted.

## 0.4.0

### Added

- `ExperimentTracker.set_remote_artifact`, `get_remote_artifact` and
  `delete_remote_artifact` remember which platform artifact a local
  experiment or model was uploaded as in an orbit.

## 0.3.0

### Added

- `save_sklearn` accepts `reference_data`, the training features. It embeds a
  reference profile, `reference_profile.json`, in the model and adds the
  `luml.ai::tabular_monitoring:v1` tag. Monitoring compares live inference
  data with this profile. Building a profile needs `pandas`.
- `ModelReference.add_reference_profile` adds the profile to a scikit-learn
  model that is already saved.
- `horizons` in `save_sklearn` and `add_reference_profile` marks the model as
  a forecasting model and names its outputs.
- A packaged scikit-learn classifier with `predict_proba` returns `y_score`,
  the highest class probability, and `y_proba`, all class probabilities, next
  to `y`.
- Packaged models carry a kind tag: `luml.ai::kind_tabular:v1` for
  scikit-learn, XGBoost, LightGBM and CatBoost models, and
  `luml.ai::kind_llm:v1` for LangGraph models.

### Changed

- A scikit-learn model saved with a DataFrame as `inputs` receives a DataFrame
  with the same column names and dtypes at inference, so pipelines that
  select columns by name work. `pandas` is added to the default dependencies
  of such a model.

### Fixed

- `dependencies="all"` and `extra_code_modules="auto"` list every installed
  distribution that provides a loaded module. Earlier, when several
  distributions shared one top-level package, such as `langgraph`, only one
  of them was listed.

## 0.2.0

### Added

- Built-in LLM judge scorers for `evaluate`: `Correctness`, `Completeness`,
  `Relevancy`, `PromptAlignment` and `Summarization`, importable from
  `luml.experiments.evaluation`. Each returns a score from 0.0 to 1.0. The
  judge's reasoning is stored in the eval sample's metadata as
  `<scorer name>_reasoning`.
- Two built-in scorers of the same class in one `evaluate` call get distinct
  names from their input key or judge model.
- `luml.llm` with the `LLMClient` protocol and `OpenAIClient`, which the
  built-in scorers use to call the judge model. `OpenAIClient` works with any
  OpenAI-compatible endpoint and needs the new `llm` extra.
- `CardBuilder` in `luml.card` builds an HTML card for any artifact, and
  `DatasetReference.add_dataset_card` attaches one to a dataset.
- `ExperimentTracker.get_model_card` returns the model card archive of a
  logged model.
- `get_batch_experiment_evals` returns the eval samples of several experiments
  in one paginated list.
- `get_experiment_evals_average_scores` accepts `search` and `filters`, so the
  averages match a filtered eval list.
- Experiments carry free-form metadata: `get_experiment_metadata`,
  `set_experiment_metadata` and `update_experiment_metadata`.
- Experiments carry an upload status: `get_experiment_upload_status` and
  `set_experiment_upload_status`. New experiments start as `not_uploaded`.
  Experiments created by an earlier version report `unknown`.
- `check_experiments_exists` raises `ValueError` if one of the given
  experiment IDs is not in the store.

### Changed

- `evaluate` emits a warning when a scorer fails on an item. Earlier it only
  recorded the error in the scores.
- `evaluate` stores score keys that end in `_reasoning` in the eval sample's
  metadata instead of its scores.
- `ModelCardBuilder` is an alias of `CardBuilder`. Its default title is `Card`
  instead of `Model Card`.
- `get_experiment_record` and the paginated experiment lists return empty
  dicts instead of `None` in `static_params` and `dynamic_params` of an
  experiment without values.

### Fixed

- `s3-proxy` starts multipart uploads. Earlier, every multipart upload failed
  when it was initiated.
- `export` and `save_experiment` raise `ValueError` for an experiment that
  does not exist. Earlier they raised `AttributeError`.
- `ExperimentTracker` creates the missing parent directories of its store
  path. Earlier it raised `FileNotFoundError`.

### Security

- `CardBuilder` escapes HTML in Markdown text. A Markdown link whose target is
  not `http`, `https`, `mailto` or a path that starts with `/`, `./` or `../`
  points to `#`. `write_html` still inserts HTML as given.

## 0.1.1

### Before you upgrade

- `get_experiment` returns `None` for an experiment that does not exist.
  Version 0.1.0 raised `ValueError`.

### Added

- An experiment records the path of the script that started it, as `source`
  on `Experiment`. `log_model` records it on `Model` in the same way.
- `log_model` and `update_model` accept `description`, stored on `Model`.

## 0.1.0

First release.

### Added

- `ExperimentTracker` with a local SQLite store: experiments, groups and tags,
  static parameters with `log_static`, metrics over steps with `log_dynamic`
  and file attachments with `log_attachment`.
- Model packaging with `save_sklearn`, `save_xgboost`, `save_lightgbm`,
  `save_catboost` and `save_langgraph`. `log_model` packages a model, detects
  its framework and stores it with the experiment.
- `ModelCardBuilder` builds an HTML model card from text, Markdown, matplotlib
  and Plotly figures, DataFrames and images.
- Dataset artifacts: `save_tabular_dataset` for pandas and polars DataFrames,
  `save_hf_dataset` for Hugging Face datasets, and `load_dataset` to read
  them back. The extras are `datasets`, `datasets-hf` and `datasets-polars`.
- `evaluate` runs an inference function over a list of `EvalItem`, scores the
  results with scorers made by `supervised_scorer` and `unsupervised_scorer`,
  and logs each sample to the experiment.
- Tracing through OpenTelemetry with the `tracing` extra: `enable_tracing`
  stores spans in the experiment, and `instrument_openai` traces OpenAI
  calls.
- Annotations on eval samples and spans with `log_eval_annotation` and
  `log_span_annotation`.
- `export` and `save_experiment` write one experiment, with its attachments,
  to a single artifact file.
- Filtered, sorted and paginated lists of groups, experiments, traces and
  evals.
- Command line tools: `luml-migrations` for the schema migrations of a store,
  and `s3-proxy`, an S3-compatible server that keeps objects in a local
  directory.
- Python 3.12 and newer.
