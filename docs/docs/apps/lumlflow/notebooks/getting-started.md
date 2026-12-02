---
sidebar_label: 'Getting started'
sidebar_position: 2
title: Getting started with notebooks
---

# Getting started with notebooks

This page shows how to install Flow, open it, and make your first notebook.

## What you need

- Python 3.12 or later.
- [`uv`](https://docs.astral.sh/uv/).

## Install Flow

Install Flow as a separate tool:

```bash
uv tool install lumlflow
```

You can also use `pipx install lumlflow`.

## Make a project

Make a project for your notebooks. The project gives your cells their own Python environment with the packages they need.

```bash
mkdir -p ~/projects/churn
cd ~/projects/churn
uv init
uv add pandas pyarrow luml-sdk
```

`pyarrow` is necessary to keep table outputs. `luml-sdk` is necessary for cells that record experiments.

## Open Flow

Run this command in the project folder:

```bash
lumlflow ui
```

Flow opens in your browser. The terminal shows the address and the path of the log file:

```
directory: /home/you/projects/churn
lumlflow at http://127.0.0.1:5000/workspaces?token=8f3c…&directory=…&log=…
daemon log: /home/you/.local/state/lumlflow/logs/daemon.log
press Ctrl+C to stop
```

Use the full address from the terminal. It contains a key that connects your browser to Flow. If you open Flow without this key, Flow shows the **Open this Flow** dialog. Paste the address from the terminal there.

To use a different port, add `--port`:

```bash
lumlflow ui --port 5001
```

To open the address yourself, add `--no-browser`.

## Make a notebook

1. Open the **Notebooks** tab. It shows the files and folders of your project.
2. Click **New notebook**.
3. Type a name, for example `churn`.
4. Click **Create notebook**.

Flow makes a `churn.flow` folder and opens the notebook.

You can also make a notebook in the terminal:

```bash
lumlflow init churn
```

## Add a cell

1. Click **New cell**.
2. Type a name, for example `load_data`. The name becomes the file name of the cell.
3. Click **Create cell**.
4. On the cell, click **Edit**, write the code, and click **Save**.

You can also edit the file `churn.flow/cells/load_data.py` in your own editor. Flow sees the change at once.

To learn how to write a cell, see [Writing cells](./cells.md).

## Run a cell

Click the run button (▶) at the bottom of the cell. The button shows when the cell has no up-to-date result. Flow runs the cell, and also the cells it needs first.

You can also run a cell in the terminal:

```bash
lumlflow run load_data
```

The result shows on the cell. A table shows as a table, a plot as a chart, and a metric as a number. Flow keeps the result, so you can see it again later without running the cell.

## Next steps

- [Pair an agent](./agents.md) and tell it what to build.
- Learn the [workbench](./workbench.md).
- Try other ideas on [lanes](./lanes.md).
