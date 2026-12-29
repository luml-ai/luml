---
title: "lumlflow"
slug: "/release-notes/lumlflow"
sidebar_position: 3
description: "What changed in each version of lumlflow"
---

## 0.5.0

### Before you upgrade

- Flow requires `luml-sdk` 0.7 and `luml-api` 0.7. `luml-sdk` 0.7 requires
  `numpy` 2; see the `luml-sdk` release notes.

### Added

- A model output of a Flow cell can hold a `torch`, `onnx` or `transformers`
  model.
- A cell that returns a `dspy` or `pydantic_ai` object as its model output is
  told how to package it: build it in a function, call
  `ctx.tracker.log_model(make_model, flavor=...)` and return the
  `ModelReference` that the call gives.

### Fixed

- A `.luml` package with manifest patches opens with the patched manifest.
- The flavor of a model output is told by its package. A module whose name
  only begins with the name of a flavor is no longer taken for that flavor.

## 0.4.0

### Before you upgrade

- Flow no longer reads `.env` from the working directory, and ignores the
  file without a warning: a store set there is not opened, so Flow shows the
  default store `~/.luml/experiments`, and an API key set there is asked for
  again. Set `LUML_BACKEND_STORE_URI`, `LUML_API_KEY`, `LUML_BASE_URL` and
  `LUMLFLOW_SESSION_TOKEN` as environment variables, or pass the store with
  `lumlflow ui --path`. To keep the file, load it in the shell first:
  `set -a; source .env; set +a; lumlflow ui`.
- Flow requires `luml-sdk` 0.6 and `luml-api` 0.6. `luml-sdk` 0.6 migrates an
  experiment the first time it logs a metric to it, after which `luml-sdk` 0.5
  can no longer log metrics to that experiment; see the `luml-sdk` release
  notes.
- In the terminal UI, destructive dialogs are confirmed with Ctrl+Y. Enter no
  longer confirms them.

### Added

- Large experiments open in seconds in the web UI and the terminal UI. Charts
  read metric buckets and fetch again on zoom, and a trace opens as a span
  tree that loads the data of a span when it is selected.
- The `Notebooks` tab works as a file browser of its folder. It creates,
  renames, moves and deletes files and folders, and opens a file in a viewer
  where text files can be edited.
- A `.luml` package opens with its manifest and contents. An experiment
  stored in a package opens on a page of its own, and the package uploads to
  LUML from the viewer.
- An agent skill written for the installed version ships with the package:
  `lumlflow skills list`, `show <name>` and `files <name>`. `lumlflow guide`
  and the skill serve the same text.
- A notebook whose journal is inconsistent can be repaired with
  `lumlflow flow repair` or with `Repair notebook` in the web UI.

### Changed

- Notebooks are no longer marked as a preview.
- The notebook guide moved to the Flow documentation on docs.luml.ai.
- A cell's `model` output must be something LUML can package; otherwise the
  run fails. A failed model cell no longer offers an upload.

### Fixed

- The file that stores the API key is created readable by its owner only.
- The notebook file watcher no longer rescans the workspace after its own
  reads, and places no watches inside `node_modules`, `.venv`, `.git` and
  gitignored folders.
- The terminal UI stays responsive while metrics refresh, and no longer
  crashes when a result arrives for a screen that was closed.
- Windows: permission errors at startup are handled.
- File previews use the same MIME types on every operating system.
- Delete confirmations use the singular for one item.
- A notebook has one writer. A second Flow that opens the same notebook no
  longer corrupts its journal.
- A LUML API key that LUML rejects is reported in the API key dialog. It no
  longer opens the dialog that asks for the Flow link.
- `Upload to LUML` without a valid API key opens the API key dialog with the
  reason, and the upload continues once a key is saved.
- `Update` in `Pair an agent` asks for consent instead of doing nothing, and
  an agent shows as paired as soon as it connects over MCP.
- An experiment archive replaced while it is open in the viewer is no longer
  read as a mix of two versions; the viewer offers to reload it.
- An upload that would send nothing fails instead of reporting success.
- Windows: an agent set up for Flow is no longer reported as broken.

## 0.3.0

### Before you upgrade

- The API requires a session token. `lumlflow ui` opens a link that carries
  the token and prints that link. A page opened without a valid token asks
  for the link. Scripts that call the API send
  `Authorization: Bearer <token>`. Only `/api/auth/status` answers without
  the token.
- The token is kept in `.lumlflow-session-token` in the store folder and
  survives restarts. `lumlflow ui --rotate-token` issues a new one, and links
  with the old one stop working. `LUMLFLOW_SESSION_TOKEN` sets the token from
  outside.
- `lumlflow ui` serves from one daemon for each user. When a daemon is
  running, `lumlflow ui` opens it and exits. The daemon keeps the host and
  the store it started with: run `lumlflow daemon stop` before starting Flow
  with another `--host` or `--path`.
- Flow requires `luml-sdk` 0.4 or 0.5.

### Added

- Notebooks, in preview. The `Notebooks` tab lists the notebooks beneath the
  folder given to `lumlflow ui <directory>`, or beneath the working
  directory, and creates new ones. A notebook is a `<name>.flow` folder with
  one Python file for each cell, and a cell declares what it consumes and
  what it produces. Results and history are kept in
  `<name>.flow/.lumlflow/`.
- A notebook opens as a canvas of cells connected by their inputs and
  outputs, or as one column. A cell shows its outputs as tables, charts,
  numbers and markdown, with its code and its logs. It is marked out of date
  when its code or an input changes.
- Lanes hold alternative versions of the cells of one notebook side by side.
  A lane records its steps and moves back to an earlier step on request.
- The `Reactivity` setting of a notebook. With `Lazy`, nothing runs until it
  is asked for. With `Auto`, an out-of-date cell reruns when its recorded run
  time is under the threshold.
- A cell with an `experiment` output logs to the experiment store through
  `ctx.tracker`, which offers the tracker methods of `luml-sdk`, and links to
  its experiment in `Experiments`. A `model` output uploads to LUML from the
  cell.
- Cells run with the interpreter of the nearest `.venv` above the notebook. A
  project with `pyproject.toml` and no `.venv` is synced with `uv`, which
  must be on `PATH`. With neither, cells run with the interpreter of Flow.
- Coding agents work on notebooks over MCP. The `Agents` dialog and
  `lumlflow agents setup` add the `lumlflow mcp` server to an installed
  agent such as Claude Code, Codex CLI or Cursor. `lumlflow guide` prints the
  instructions for an agent.
- CLI commands for notebooks: `lumlflow init`, `run`, `status`, `context`,
  `cells`, `lane`, `asset`, `rewind`, `checkpoint`, `adopt`, `diff`,
  `rename`, `export`, `import`, `env status`, `flow delete`, `doctor` and
  `gc`.
- `lumlflow daemon status` and `lumlflow daemon stop` inspect and stop the
  daemon. The daemon keeps its state and its log in the state folder of the
  user. `LUMLFLOW_STATE_DIR` moves that folder, and `lumlflow ui` prints the
  path of the log.
- A relayed Flow opens from the LUML platform. `luml.flow.RelayedFlow` from
  `luml-sdk` 0.5 gives Flow its session token through
  `LUMLFLOW_SESSION_TOKEN`, and the API accepts browser requests from the
  platform.
- A model uploaded to LUML names the uploaded experiment as its lineage
  input. Flow remembers the experiment artifact for each orbit, so a model
  uploaded later is linked too.
- The upload dialog lists only the collections that accept what the upload
  sends.
- The confirmation for deleting an experiment that a notebook produced names
  the notebook, the cell and the lane.

### Changed

- `lumlflow ui` opens the `Notebooks` tab. Experiments are on the
  `Experiments` tab next to it.
- With the `auto` upload type and several models, the experiment is embedded
  into every model as well as uploaded on its own. It was only uploaded on
  its own.
- When one upload sends several models under a typed name, each model gets
  that name with a number added.
- When LUML cannot be reached or refuses a request, the error names the
  address and the reason.
- Flow depends on `pyarrow` 25.0.1 or later.

### Fixed

- The experiment page shows the name of the experiment as its title. It
  showed `Test experiment`.
- Durations of experiments are shown in the right unit. Seconds were shown as
  milliseconds.
- `lumlflow ui --path` wins over `LUML_BACKEND_STORE_URI` set in the
  environment.
- A failed request no longer leaves the groups and experiments tables
  loading, and a late answer to an earlier search no longer replaces the
  current rows.
- Deleting several groups or experiments reports the deletions that failed
  instead of reporting success.
- Leaving the experiment page no longer shows an error.
- The collection list of the upload dialog loads past the first 20
  collections.
- The `LUML account settings` link of the API key dialog and the LUML links
  of the upload dialog open LUML. They led to a broken address.
- In the terminal UI, a training script keeps running after the terminal UI
  quits, and its output goes to log files under `~/.luml/runs/`. Quitting
  during a run offers to detach, to terminate or to cancel.
- In the terminal UI, copying an id reaches the clipboard of the terminal,
  and a failed copy shows a warning instead of a success message.
- In the terminal UI, saving an attachment asks before it overwrites a file,
  and Enter submits the path.
- In the terminal UI, the selected linked model stays selected when the
  table refreshes, and the screen stays usable while an upload to LUML runs.

### Security

- Requests to the API without the session token are answered with 401.
- The API accepts cross-origin browser requests only from the LUML platform
  and the local development server. It accepted them from any site.
- An attachment path that is absolute, contains `..` or follows a symlink out
  of the attachments of its experiment is answered with 404. The check needs
  `luml-sdk` 0.5.

## 0.2.0

### Before you upgrade

- Flow reads the store in `~/.luml/experiments` by default. It no longer
  reads `./experiments` in the working directory. To open that store, start
  Flow with `lumlflow ui --path sqlite://./experiments` or set
  `LUML_BACKEND_STORE_URI`.
- Flow requires `luml-sdk` 0.2.

### Added

- A terminal UI: `lumlflow tui`. It browses groups, experiments, metric
  charts, traces, evals and attachments, compares experiments, annotates
  spans and eval samples, and uploads to LUML, all from the keyboard. It is
  installed with `pip install 'lumlflow[tui]'`.
- `lumlflow tui <script>` runs a training script, gives it the store in
  `LUML_BACKEND_STORE_URI` and opens the experiment that the script creates.
- The terminal UI refreshes its data while it is open. `--refresh-interval`
  sets the interval and `--no-auto-refresh` starts with it off.
- A model card opens when a model name is clicked in the experiments table or
  in `Logged models` on the experiment page.
- `LUML_BACKEND_STORE_URI` sets the store. `BACKEND_STORE_URI` still works.
- `lumlflow ui` prints the store it uses when it starts.

### Fixed

- The experiments table of a group loads more rows as it is scrolled. It
  showed only the first page.
- Long metric names in the header of the experiments table are shortened and
  show in full in a tooltip.
- The average scores above an evals table follow the search and the filters
  of the table.
- The evals table that compares several experiments loads its samples page
  by page.
- When LUML cannot be reached while an API key is saved, the error names the
  address and the cause.

## 0.1.1

### Added

- The `Source` column of the experiments table and the experiment overview
  show the file name of the script that created the experiment. The source is
  recorded by `luml-sdk` 0.1.1 and later.

### Fixed

- The evals table that compares several experiments loads all samples of a
  dataset and keeps the rows of one sample together.
- The `GitHub` and `Docs` buttons in the header open the repository and the
  documentation.

## 0.1.0

First release.

### Added

- `lumlflow ui` starts the web UI on `http://127.0.0.1:5000` and opens it in
  the browser. `--host`, `--port` and `--no-browser` change that.
  `lumlflow version` prints the installed version.
- Flow shows the experiments that `ExperimentTracker` from `luml-sdk` logs to
  a local SQLite store. The store is `./experiments` by default. `--path` or
  `BACKEND_STORE_URI` selects another one.
- Experiment groups with a name, a description and tags, and a table of the
  experiments of a group with their parameters, metrics and models.
- A search over the experiments of a group with a query language for names,
  status, dates, metrics, parameters and tags.
- The experiment page with the tabs `Overview`, `Metrics`, `Traces`, `Evals`
  and `Attachments`.
- A comparison of several experiments or several groups side by side.
- Annotations on eval samples and on trace spans.
- Models logged to an experiment can be renamed, tagged and deleted.
- Upload of experiments and models to LUML with an API key, into a chosen
  organization, orbit and collection. The key is kept in the system keyring,
  or in `~/.luml.json` when there is no keyring. `LUML_API_KEY` and
  `LUML_BASE_URL` set the key and the address of LUML.
- A light and a dark theme.
- Flow requires Python 3.12 or later and `luml-sdk` 0.1.0.
