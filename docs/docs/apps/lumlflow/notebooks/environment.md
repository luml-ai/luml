---
sidebar_label: 'Python environment'
sidebar_position: 7
title: Python environment
---

# Python environment

Cells run in a Python process, the *kernel*. This page tells which Python the kernel uses and how to add packages.

## Which Python a notebook uses

Flow looks for a Python environment in the folder of the notebook and then in each folder above it. Flow uses the first one it finds:

1. A folder with a `.venv`. Flow uses this environment as it is.
2. A folder with a `pyproject.toml` but no `.venv`. Flow makes the environment with `uv`.
3. If Flow finds neither, it uses its own Python.

Use a project with `pyproject.toml`, as in [Getting started](./getting-started.md). Then your cells use the packages of your project.

To see which Python a notebook uses, run this command in the project folder:

```bash
lumlflow env status
```

## Packages that cells need

Add the packages that your cells import. Also add these packages:

- `pyarrow`, if cells return tables.
- `luml-sdk`, if cells make or use `experiment` outputs.

If a package is missing, the run fails. The error tells you which environment needs the package. Flow does not install packages for you.

## Add or remove a package

Use `uv` in the project folder:

```bash
uv add lightgbm
uv remove xgboost
```

Then restart the kernel. Click the kernel restart button in the top bar. A running kernel cannot load new versions of packages that it already imported.

A restart does not lose results. Flow keeps all results on disk.

A package change does not make results out of date. To make a cell out of date when packages change, add `env_sensitive = True` to the cell class.

## When the kernel runs

You do not need to start the kernel. Flow starts it when it is necessary, for example when a cell runs. To show saved results, Flow does not need the kernel.

Flow stops a kernel that did nothing for 30 minutes. It starts again when it is necessary.
