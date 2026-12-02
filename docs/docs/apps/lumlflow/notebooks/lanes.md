---
sidebar_label: 'Lanes'
sidebar_position: 5
title: Lanes
---

# Lanes

A lane is one line of work in a notebook. Use a lane to try an idea without changing your other work. For example, one lane can train with a learning rate of `0.01`, and another lane with `0.001`.

Each notebook starts with one lane, `main`.

## How lanes work

A lane holds one version of each cell. When you start a new lane, it uses the same versions as the lane it started from. Flow copies no files and no data, so a new lane is ready at once.

When you edit a cell on a lane, Flow adds a new version of the cell on that lane only. The other lanes keep their versions. Flow never overwrites a version.

## Open a lane

The **Lanes** section in the left panel lists all lanes. It shows which lane started from which, and how many steps each lane has.

Click a lane to open it. Flow writes the cells of that lane to the `cells/` folder. So the files on disk always show the lane that is open.

## Start a new lane

1. In the **Lanes** section, click **New lane**.
2. Type a name, for example `lower-lr`.
3. Click **Create lane**.

The new lane starts from the step that the current lane is on. To work on the new lane, click it in the **Lanes** section.

In the terminal:

```bash
lumlflow lane new lower-lr -m "try a lower learning rate"
lumlflow lane use lower-lr
```

## Steps

Each change on a lane is a step. For example, an edit, a run, a new cell or a rename is a step. The **Steps** section lists the steps of the open lane, newest first. Each step shows what changed, who changed it, and when.

### Go back to an earlier step

1. In **Steps**, click a step.
2. Click **Move to step N**.

The lane moves back to that step. Flow runs nothing. It only shows the cells and the results of that step again. The later steps stay in the list.

While the lane is on an earlier step, Flow shows *The lane is on step X, not its latest step Y.* Click **Back to latest** to return.

If you change a cell while the lane is on an earlier step, Flow asks you to start a new lane from that step. So you never lose the later steps.

In the terminal:

```bash
lumlflow rewind 42 -m "back to before the feature change"
```

### Mark a point

Give a name to a step that you want to find again, for example "baseline that works".

1. In **Steps**, move the pointer over a step.
2. Click the flag (**Mark as point**).
3. Type a name.
4. Click **Create Point**.

The step shows a flag and your name. Agents also see the point when they read the notebook.

In the terminal, `lumlflow checkpoint -m "baseline that works"` marks the newest step. Add `--step N` to mark an earlier step.

## Agents and lanes

An agent can work on its own lane while you work on another one. If you move a lane back while an agent works on it, Flow stops the next change of the agent. Flow tells the agent which step the lane moved to. The agent then starts a new lane or continues from that step.

## Compare lanes and take the best result

These actions are available in the terminal.

Compare two to five lanes:

```bash
lumlflow diff main lower-lr
```

Take the version of one cell from another lane:

```bash
lumlflow adopt train_model --from lower-lr -m "the lower learning rate won"
```

Flow also updates the cells that use `train_model`. If both lanes changed the cell, Flow stops and asks which one to keep. Add `--force` to take the version from the other lane.

Put away a lane that you do not need. Its results are not deleted.

```bash
lumlflow lane archive lower-lr
```

## Export and import

To save the cells of a lane as one Python file:

```bash
lumlflow export churn_export.py
```

The file contains only the code of the cells. It has no history, no results and no other lanes. To read it back into a lane:

```bash
lumlflow import churn_export.py
```

Write the export outside the project folder. If you put a `.py` file in the project folder, Flow treats it as shared code and marks the cells as out of date.
