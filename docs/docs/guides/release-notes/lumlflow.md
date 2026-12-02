---
title: "lumlflow"
slug: "/release-notes/lumlflow"
sidebar_position: 3
description: "What changed in each version of lumlflow"
---

## 0.4.0

### Before you upgrade

- Flow no longer reads `.env` from the working directory. Set
  `LUML_BACKEND_STORE_URI`, `LUML_API_KEY`, `LUML_BASE_URL` and
  `LUMLFLOW_SESSION_TOKEN` as environment variables. To keep the file, load it
  in the shell first: `set -a; source .env; set +a; lumlflow ui`.
- Flow requires `luml-sdk` 0.6. A store is migrated when a metric is first
  logged to it with that version; see the `luml-sdk` release notes.
- In the terminal UI, destructive dialogs are confirmed with Ctrl+Y. Enter no
  longer confirms them.

### Added

- Large experiments open in seconds in the web UI and the terminal UI. Charts
  read metric buckets and fetch again on zoom, and a trace opens as a span
  tree that loads the data of a span when it is selected.
- The workspace opens files in a viewer, including `.luml` packages.
- An agent skill written for the installed version ships with the package:
  `lumlflow skills list`, `show <name>` and `files <name>`. `lumlflow guide`
  and the skill serve the same text.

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
