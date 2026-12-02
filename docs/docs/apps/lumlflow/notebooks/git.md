---
sidebar_label: 'Notebooks and Git'
sidebar_position: 8
title: Notebooks and Git
---

# Notebooks and Git

A notebook is a folder, for example `churn.flow/`. Some of its files go into Git, and some stay on your computer.

## What to commit

| Path | Commit it? | What it is |
| --- | --- | --- |
| `cells/*.py` | Yes | The code of the cells. |
| `flow.yaml` | Yes | The notebook settings. |
| `.gitignore` | Yes | Keeps `.lumlflow/` out of Git. |
| `.lumlflow/` | No | The local store: history, lanes, results and logs. |

If the project is already a Git repository when you make the notebook, Flow adds `.lumlflow/` to `<name>.flow/.gitignore` for you. If you run `git init` later, add this line yourself:

```
.lumlflow/
```

## What a clone sees

A clone gets the cells of the lane that was on disk and `flow.yaml`. It does not get other lanes, results or history. These are in `.lumlflow/`, which is not in Git.

When you open the notebook in a clone, Flow starts a new history from the files in `cells/`. Run the cells to make the results again.

## Git commands that change cell files

`git checkout`, `git pull` or an undo in your editor can change a cell file while Flow runs. Flow treats this as a normal edit. The lane gets a new version of the cell. To go back, use **Steps** or `lumlflow rewind <step>`.

Sometimes Flow stops before it writes a change to a cell file. When Flow starts again and finds an older file, it writes the current version back. **Activities** then shows a *projection completed* note. To keep the older file, go back to that step with `lumlflow rewind <step>`.
