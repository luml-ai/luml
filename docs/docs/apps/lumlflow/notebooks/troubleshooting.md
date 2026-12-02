---
sidebar_label: 'Troubleshooting'
sidebar_position: 10
title: Troubleshooting notebooks
---

# Troubleshooting notebooks

## Flow shows "Open this Flow"

The browser does not have the key for this Flow. This happens when you type the address yourself, or after Flow restarts.

Copy the full address that `lumlflow ui` showed in the terminal. Open it, or paste it into the dialog and click **Open Flow**.

## The port is already in use

Another program uses port 5000. Start Flow on a different port:

```bash
lumlflow ui --port 5001
```

## Flow opened on a different port

Only one Flow runs for each user. If Flow already runs, `lumlflow ui` connects to it and shows its address. Use that address. To start Flow on a different port, first stop it:

```bash
lumlflow daemon stop
lumlflow ui --port 5001
```

## A notebook is not in the Notebooks tab

The **Notebooks** tab shows only the folder that you opened. Open the folder that contains the notebook:

```bash
lumlflow ui /path/to/folder
```

## A cell failed

The footer shows **Failed**. Open **Logs** to see the error. To get help from your agent, click **Send to agent** in the cell menu and paste the text into the agent.

## Many cells are out of date after an edit

This is normal. When you change a cell, the cells that use its output are also out of date. The old results are still there. Click **Rerun lane** to run all of them.

## A cell does not refresh on Auto

Read the footer of the cell. It tells why Flow did not run it:

- **The cell takes too long.** Run it yourself, or raise **Auto below** in the settings.
- **The cell never ran here.** Run it once. Then Flow knows how long it takes.
- **A cell above it failed.** Fix that cell first.

## Something ran that I did not start

On **Auto**, Flow runs fast cells again after a change. These runs show the author `auto` in **Activities**. To stop this, set **Reactivity** to **Lazy** in the settings.

## All cells are out of date after I changed a helper file

Flow watches the `.py` files next to the notebook. When one changes, Flow marks the cells that can import it as out of date. Do not save exports or other `.py` files in the project folder.

## The kernel stopped

If the Python process stops during a run, for example when memory is full, the cell fails. Its logs say that the kernel stopped. Click the kernel restart button in the top bar, and run the cell again. Results that Flow saved are not lost.

## A notebook does not open

Flow shows why on the screen:

- **This notebook is already open in another Flow.** Another Flow process uses the notebook. Close the notebook there, and click **Try again**.
- **There is no notebook here.** The folder has no `flow.yaml`.
- **This notebook's history is inconsistent** or **can't be read.** Click **Repair notebook**. Flow keeps the old history as a backup. The cells and `flow.yaml` do not change.

In the terminal, `lumlflow flow repair <name>` does the same repair.

## The store version is not supported

The error names the schema version of the notebook store and the version supported by your Flow.

If the store is newer, update Flow:

```bash
uv tool upgrade lumlflow
```

If the store is older, it was made by a preview version of Flow, and Flow cannot read it. Delete the `<name>.flow/.lumlflow/` folder. Flow then makes a new history from `cells/` and `flow.yaml`. The old results are lost, so run the cells again.

## Report a problem

Run this command and add its output to your report:

```bash
lumlflow doctor
```

The output shows the path of the log file. Flow writes errors to this file, not to the terminal.
