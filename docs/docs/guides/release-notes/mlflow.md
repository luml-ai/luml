---
title: "luml-mlflow"
slug: "/release-notes/mlflow"
sidebar_position: 4
description: "What changed in each version of luml-mlflow"
---

## 0.2.1

### Changed

- Works with `luml-sdk` 0.7 and `luml-api` 0.7.

## 0.2.0

### Added

- An agent skill written for the installed version ships with the package:
  `python -m luml_mlflow skills list`, `show <name>` and `files <name>`. It
  covers moving existing MLflow logging to LUML and what does not carry over.

### Changed

- Works with `luml-sdk` 0.6 and `luml-api` 0.6.

## 0.1.1

### Added

- `restore_run` brings a deleted run back.
- `mlflow gc --backend-store-uri luml://<org>/<orbit>` permanently removes
  deleted runs. `--older-than` keeps the recently deleted ones.

### Changed

- `delete_run` marks a run as deleted and keeps its data, as MLflow expects.
  Before, it removed the run with its metrics, attachments and models for
  good.
- `search_runs` hides deleted runs by default and honours `run_view_type`.
- `sync`, on the command line and in Python, skips deleted runs.
- Run tags with ordinary values are stored as tags and returned by `get_run`.
  Before, they were saved as static parameters with a warning.
- Accepts `luml-sdk` and `luml-api` up to 0.5 (`>=0.1.0,<0.6.0`). Version
  0.1.0 accepted only 0.2.

### Fixed

- `search_runs` and `search_experiments` apply `filter_string`, `order_by`,
  `max_results` and page tokens. Before, filters were ignored and most sort
  keys had no effect.
- `search_traces` applies `locations`, `filter_string`, `order_by` and page
  tokens, including filters on the end time.
- Logged models are saved in the local store, so another process, such as an
  MLflow UI started later, can read them. Before, they were kept in memory
  only.
- Tags, run details and trace entries are no longer lost when several threads
  or processes write to the same run at once.
- Artifact links reported by `sync` and `status` match the web app routes.
  The default `LUML_ARTIFACT_URL_TEMPLATE` is now
  `{web}/organization/{org}/orbit/{orbit}/collection/{collection}/artifacts/{artifact_id}`.
- With `luml-sdk` 0.5, models logged under the same name in one run are
  listed and downloaded as separate files.
- Requires `fnnx` 0.0.12 or later. With `fnnx` 0.0.11, which 0.1.0 allowed,
  the `luml://` artifact repository failed to import.

## 0.1.0

First release.

### Added

- The `luml://` tracking URI. `luml://<org>/<orbit>` records MLflow runs in a
  local store and uploads them to the orbit. `luml://local` keeps them on disk
  only.
- Parameters, metrics, tags, artifacts, logged models and traces logged with
  the standard MLflow API are recorded. A logged model becomes a LUML model
  and other artifacts become attachments.
- A finished run is uploaded to a collection named after the MLflow
  experiment. An upload failure is saved on the run and does not stop the
  training script.
- `luml-mlflow sync` uploads runs on demand with `--run`, `--experiment` or
  `--all`, and `--force` uploads a run again. `luml-mlflow status --run` shows
  the upload state of a run.
- `luml_mlflow.sync`, `luml_mlflow.sync_experiment` and `luml_mlflow.status`
  do the same from Python.
- The API key is read from `LUML_API_KEY`, then `~/.luml.json`, then the
  system keyring.
- `LUML_BACKEND_STORE_URI` sets the local store, `~/.luml/experiments` by
  default.
- `LUML_MLFLOW_AUTOSYNC` turns the automatic upload on or off.
- `LUML_MLFLOW_UPLOAD_MODE` is `auto` or `separate`. `auto` embeds the
  experiment in the model when a run logged exactly one model.
- `LUML_MLFLOW_COLLECTION_CONFLICT` is `raise` or `suffix`. It decides what
  happens when a collection with the experiment's name has another type.
- `LUML_MLFLOW_ON_UNSUPPORTED` is `warn` or `raise`. It decides what happens
  on MLflow calls that LUML cannot represent.
- `LUML_BASE_URL`, `LUML_WEB_URL` and `LUML_ARTIFACT_URL_TEMPLATE` point the
  plugin at another LUML installation.
- A placeholder model registry store lets the registry pages of the MLflow UI
  load, empty, against a `luml://` URI. The model registry itself is not
  supported.
- Requires Python 3.12 or later, MLflow 3.1 or later, `luml-sdk` 0.2 and
  `luml-api` 0.2.
