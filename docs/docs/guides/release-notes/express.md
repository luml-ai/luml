---
title: "luml-express"
slug: "/release-notes/express"
sidebar_position: 7
description: "What changed in each version of luml-express"
---

## 0.1.0

First release.

### Added

- `TabularModel` trains a classifier or a regressor on a data frame. The
  `fast`, `balanced` and `best` presets trade time for quality: `best` tunes
  gradient boosting with Optuna within a time limit. `groups` keeps rows with
  the same values together in every split.
- `ForecastingPipeline` fits a SARIMAX model to a daily, weekly, monthly,
  quarterly or yearly series and chooses its orders automatically. Auxiliary
  columns serve as regressors. The pipeline forecasts them as well, unless
  their future values are known and passed to `predict`.
- `PromptOptimizationModel` writes the prompts of a graph of LLM steps built
  from `InputNode`, `OutputNode`, `Processor` and `Gate`. A teacher model tunes
  them for a student model, from the task description alone or against a
  dataset with exact match or an LLM judge, within a budget of LLM calls.
  `OpenAIProvider` and `AnthropicProvider` reach the models, and `base_url`
  points either of them at a compatible endpoint.
- Every model saves as a `.luml` file with its metrics and a model card. A
  tabular model also carries a reference profile of its training data for
  monitoring.
- The `tabular`, `forecasting` and `prompt-optimization` extras install what
  each task needs. The `worker` extra installs all of them for the Pyodide
  worker of the LUML app.
