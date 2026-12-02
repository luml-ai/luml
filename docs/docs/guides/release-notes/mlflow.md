---
title: "luml-mlflow"
slug: "/release-notes/mlflow"
sidebar_position: 4
description: "What changed in each version of luml-mlflow"
---

## 0.2.0

### Added

- An agent skill written for the installed version ships with the package:
  `python -m luml_mlflow skills list`, `show <name>` and `files <name>`. It
  covers moving existing MLflow logging to LUML and what does not carry over.

### Changed

- Works with `luml-sdk` 0.6 and `luml-api` 0.6.
