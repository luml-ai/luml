---
title: "luml-prisma"
slug: "/release-notes/prisma"
sidebar_position: 6
description: "What changed in each version of luml-prisma"
---

The current `luml-inspect` command ships with `luml-sdk`. It reads the local
experiment store and local experiment, model, dataset and skill files.
Run `luml-inspect --help` for commands and `luml-inspect list` for local IDs.

## 0.3.0

### Before you upgrade

- This version is a different program. `luml-prisma` no longer starts the
  local engine with its web UI. It starts the client that connects an agent to
  a LUML organization. Stay on 0.2.2 to keep the local engine.
- The `mock-agent` and `luml-inspect` commands are no longer part of the
  package. `luml-inspect` ships with the `inspect` extra of `luml-sdk`.
- The package no longer installs `luml-sdk`, FastAPI, SQLAlchemy or Alembic.

### Added

- `luml-prisma` pairs an agent with the platform on its first start. It asks
  for the pairing key, or reads it from `LUML_PRISMA_PAIRING_KEY`, and keeps
  the identity and the memory of the agent in `--data-dir`
  (`~/.luml/prisma/client` by default).
- The client polls the platform for work and holds a connection to the agent
  gateway, which wakes it when work arrives. `--platform-url`,
  `--poll-interval` and `--connected-poll-interval` set the platform and the
  intervals.
- The command runs a mock harness. A session runner adds its own handlers
  through the `luml_prisma.message_handlers` and `luml_prisma.poll_handlers`
  entry points.

## 0.2.2

### Changed

- The engine uses `httpx2` instead of `httpx`.
- Accepts `luml-sdk` 0.6.
- The agent guide says that metric steps must be integers, as `luml-sdk` 0.6
  requires.

## 0.2.1

### Changed

- Accepts `luml-sdk` from 0.2 up to 0.5. Version 0.2.0 accepted only
  `luml-sdk` 0.2.

### Fixed

- Curly braces in the objective, the run command, fork proposals, the Git diff
  and the run logs reach the agent as written. They were doubled in every
  prompt.

## 0.2.0

### Added

- `LUML_PRISMA_DATA_DIR` points the engine at another directory for its
  database, `config.toml`, upload queue, session logs and custom agents. The
  default stays `~/.luml/prisma`. Experiments stay in `~/.luml/experiments`.
- A pending upload can be dismissed without sending the file.

### Fixed

- The debug step no longer fails with `Argument list too long` when a shared
  path holds a lot of data, such as a committed dataset. The diff in the debug
  prompt leaves out `shared_paths` and is cut at the run's `max_log_tail`
  limit, 10000 characters by default.
- The engine returns the manifest and file index of each pending upload, so
  the UI can resume an interrupted upload after the page is opened again.
- `httpx` is a declared dependency. The engine needs it to upload model files,
  and earlier releases did not install it.

## 0.1.3

### Fixed

- The tracking examples in the agent guide call `ExperimentTracker` methods
  that exist in `luml-sdk`: `start_experiment`, `log_static`, `log_dynamic` and
  `end_experiment`, imported from `luml.experiments.tracker`. Training code
  that agents copied from the old examples failed at run time.

## 0.1.2

### Changed

- Requires `luml-sdk` 0.2 (`>=0.2.0,<0.3.0`). Earlier releases accepted any
  version.

## 0.1.1

### Before you upgrade

- The engine reads its data from new locations and does not move existing
  files, so the repositories, tasks, workflows and experiments of 0.1.0 do
  not appear after the upgrade. The old files stay where they were; the old
  and new paths are listed under Changed.

### Changed

- The database moves from `~/.local/share/luml-prisma/luml-prisma.db` to
  `~/.luml/prisma/luml-prisma.db`.
- `config.toml` moves from `~/.config/luml-prisma` to `~/.luml/prisma`.
- Custom agents move from `~/.luml-prisma/coding-clis.json` to
  `~/.luml/prisma/coding-clis.json`.
- Session logs and the upload queue move from `~/.prisma/sessions` and
  `~/.prisma/uploads.db` to `~/.luml/prisma`.
- Experiments move from `~/.prisma/experiments` to `~/.luml/experiments`.
  `luml-inspect` and the agent guide use the new path.

## 0.1.0

First release.

### Added

- `luml-prisma` starts the local engine on `127.0.0.1:8420`. The browser UI
  talks to it over HTTP and WebSockets.
- A task runs one coding agent on a single change, in its own Git worktree on
  a `prisma/` branch, with a live terminal.
- A workflow works towards an objective over many steps: an agent implements
  a change, the engine runs the run command, a debug agent retries a failed
  run, and a fork agent proposes child branches.
- Auto mode starts the agent with its own auto-approve flag, such as
  `--dangerously-skip-permissions` for Claude Code.
- Branches of tasks and workflows merge back into the repository, with a
  preview first.
- Built-in agents: Claude Code, Codex, Gemini CLI, Cursor Agent, GitHub
  Copilot CLI and opencode. Other CLIs are added in
  `~/.luml-prisma/coding-clis.json`.
- Each workflow worktree gets an agent guide at `.prisma/guide.md`. The run
  command reports metrics and experiment ids in `.prisma/result.json`.
- `luml-inspect` reads experiment data from the command line: `list`, `show`,
  `metrics`, `params`, `compare` and `evals`.
- A workflow with a LUML collection uploads the model saved at
  `.prisma/artifact.luml` after a successful run.
- `~/.config/luml-prisma/config.toml` sets `branch_prefix`,
  `default_agent_id`, `preserve_patterns`, `shared_paths` and `cors_origins`.
  `LUML_PRISMA_CORS_ORIGINS` overrides the allowed origins.
- Requires Python 3.12 or later.
