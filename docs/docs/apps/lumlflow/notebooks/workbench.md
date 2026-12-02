---
sidebar_label: 'Workbench'
sidebar_position: 4
title: The workbench
---

# The workbench

The workbench is the screen of one notebook. It shows the cells of one lane.

## The Notebooks tab

The **Notebooks** tab shows the folder that you opened with `lumlflow ui`. It shows notebooks, folders and files. Click a folder to open it. Click a notebook to open its workbench.

Use **New notebook** to make a notebook. Its menu also has **New folder** and **New file**. Each item has a menu with **Rename**, **Duplicate**, **Move to…** and **Delete**.

At the top, Flow shows how many notebooks are open and how many are running.

To see notebooks in another folder, run `lumlflow ui /path/to/folder`.

## Top bar

The top bar has these controls, from left to right:

- **The notebook and lane names.** The dot shows the state of the lane.
- **Canvas** and **Notebook**. These buttons change the view. See [Views](#views).
- **Pair an agent.** Connects an AI agent. When an agent is connected, the button shows the agent and what it does. See [Working with agents](./agents.md).
- **Kernel restart.** Restarts the Python process of the notebook. The button is green while the process runs.
- **Settings** (gear). Sets how Flow refreshes results. See [Automatic refresh](#automatic-refresh).

Under the top bar:

- **New cell** adds a cell.
- **Rerun lane** runs all cells of the lane that are not up to date. Flow reuses saved results where it can.
- **Stop session** stops a lane run. It shows only while **Rerun lane** runs.

## Left panel

The left panel shows the lane that is on screen. From top to bottom:

- **The lane name and state**, and where the lane started.
- **Steps** lists the changes on this lane, newest first. See [Lanes](./lanes.md#steps).
- **Lanes** lists all lanes. Click a lane to open it. See [Lanes](./lanes.md).
- **Cells**, **Experiments** and **Models** list the cells of the lane. Experiments and Models show only the cells that make these outputs.
- **Activities** lists all changes in the notebook, with who made them and why.

Use the arrow at the top to fold the panel.

## Views

The workbench has two views of the same cells.

- **Canvas** shows the cells as a graph. A line connects a cell to each cell that uses its output. Each card has tabs for its outputs, **Code** and **Logs**.
- **Notebook** shows the cells in one column, like a regular notebook. Each cell has panels for its code, logs and outputs.

To move between the views, use **Canvas** and **Notebook** in the top bar. To open one cell in the other view, use **Go to Notebook** or **Go to Canvas** in the cell menu.

## Cells

### Cell header

The header shows the type of the main output, the cell name, and how long the last run took. The menu (⋮) has these items:

| Item | What it does |
| --- | --- |
| **Expand** | Opens the cell in a large panel on the right. |
| **Rename** | Changes the cell name. Flow also changes all references to it. Results stay up to date. |
| **Duplicate** | Makes a copy of the cell. |
| **Add cell downstream** | Adds a cell that uses the outputs of this cell. |
| **Go to Notebook** / **Go to Canvas** | Opens the cell in the other view. |
| **Send to agent** | Copies the cell context to the clipboard. Paste it into your agent. For a failed cell, it includes the error. |
| **Open in Experiments** | Opens the experiment of the cell. Shows only for cells with an `experiment` output. |
| **Upload to LUML** | Uploads the model or experiment to LUML. See [Upload a model](#upload-a-model). |
| **Download** | Downloads the code of the cell as a `.py` file. |
| **Delete from this lane** | Removes the cell from this lane. Other lanes keep their copy. |

### Edit the code

1. Open the **Code** tab or panel.
2. Click **Edit**.
3. Change the code.
4. Click **Save**.

If another person or an agent changed the cell while you edited it, Flow asks what to keep. Click **Overwrite** to keep your code, or **Keep theirs** to keep their code.

You can also edit the files in `cells/` in your own editor. Flow sees each save.

### Cell footer

The footer shows the state of the cell and the run button (▶).

| State | Meaning |
| --- | --- |
| **Up to date** | The result agrees with the code and the inputs. |
| **Out of date** | Something changed after the last run. The footer tells what changed. |
| **Not materialized** | The cell has never run. |
| **Failed** | The last run failed. The error is in **Logs**. |

While a cell runs, the card shows **Running…** or **Queued**.

The run button runs the cell and all cells that it needs first. Flow reuses the saved results of cells that are up to date.

An out-of-date result is not deleted. You can still read it. It only tells you that the result does not agree with the code now.

### Why a cell is out of date

The footer tells you why a cell is out of date, for example:

- `features` was edited,
- parent `load_data` rematerialized,
- `helpers.py` changed,
- the workspace's packages changed.

## Automatic refresh

Click the gear in the top bar to set **Reactivity**:

- **Auto** (default). After a change, Flow runs again the out-of-date cells that are fast. **Auto below** sets the time limit in seconds. The default is 5 seconds.
- **Lazy**. Flow runs nothing on its own. Cells run only when you click run.

On **Auto**, Flow runs a cell again only if Flow already knows how long the cell takes. If Flow does not refresh a cell, the footer tells you why:

- The cell takes longer than the **Auto below** limit.
- The cell never ran here, so the time is unknown. Run it once.
- A cell above it failed. Fix that cell first.

Runs that Flow starts on its own show the author `auto` in **Activities**.

The settings are saved in `flow.yaml`.

## Upload a model

To upload a model or an experiment to LUML:

1. Run the cell, so that it has a result.
2. In the cell menu, click **Upload to LUML**.
3. If Flow asks for a key, enter your LUML API key. You can make a key in the LUML app, in your account settings. Flow keeps the key for the next uploads.
4. Select the organization, the orbit and the collection.
5. Type a name. You can also add a description and tags.
6. Click **Export**.

For the rules for model outputs, see [Writing cells](./cells.md#model-outputs).
