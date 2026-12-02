---
title: "luml-sdk"
slug: "/release-notes/sdk"
sidebar_position: 1
description: "What changed in each version of luml-sdk"
---

## 0.6.0

### Before you upgrade

- The experiment store has a new layout for metrics. A store created by an
  earlier version is migrated on its first metric write with this version.
  After that, `luml-sdk` 0.5 can still read the store but can no longer log
  metrics to it, so upgrade every process that logs to the same store. Other
  writes, such as tags, spans and evals, do not migrate the store.
- `log_dynamic` steps must be integers. A fractional step raises `TypeError`.
  Stores that already hold fractional steps stay readable.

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
