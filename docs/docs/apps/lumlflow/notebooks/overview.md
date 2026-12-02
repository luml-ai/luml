---
sidebar_label: 'Notebooks'
sidebar_position: 2
title: Notebooks
---

# Notebooks

Flow notebooks are agentic notebooks. You and an AI agent, such as Claude Code or Codex, work in the same notebook at the same time. The agent writes and runs the cells. You see each change as it happens, and you decide what to keep. In the app and in the commands, a notebook is called a *flow*.

## Why use a notebook with an agent

ML work is a loop of small steps. You look at the data, change a feature, train a model, check the metrics, and try again. An agent can do this loop for you. But if the agent works only in a terminal, it writes scripts and prints logs. You read long text output. You do not see the tables and charts. Each small change often runs the full pipeline again from the start.

A notebook divides the work into steps and keeps the result of each step. With an agent, this gives you:

- **A clear view of the work.** Each step shows its result as a table, a chart or a metric. You follow the agent by its results, not by its logs.
- **Fast loops.** When the agent changes one step, Flow runs only that step and the steps after it. Flow uses the saved results of the earlier steps again.
- **Experiments that you can compare.** The agent can try many ideas at the same time. Each idea goes on its own *lane*. You compare the lanes side by side and keep the best one.
- **Control.** You see each change as it happens. You can correct a cell, run it yourself, or go back to any earlier step.

The result is that you can give the agent a large task, such as "find a better model for this data", and still understand and trust each step it took.

## Why not a regular notebook

Regular notebooks were made for a person who types code and runs cells one by one. They do not work well with an agent:

- The agent cannot easily edit a notebook file.
- You cannot easily see what the agent changed, or undo only its changes.
- When cells run in a different order, the results on the screen do not agree with the code. You cannot trust what the agent shows you.
- To try more ideas, the agent copies cells. The notebook soon becomes too large to read.

Flow solves these problems. Each cell is a plain `.py` file that an agent can edit with its usual tools. Flow records each change and who made it. Flow keeps each result together with the exact code and data that made it.

## How a flow is different from a regular notebook

| Regular notebook | Flow notebook |
| --- | --- |
| Made for one person at the keyboard. | Made for a person and agents that work together. |
| You cannot see who changed a cell. | Flow records each change and who made it. |
| An edit replaces the old code. | An edit adds a new version. You can go back to any version. |
| To try another idea, you copy cells. | Each idea goes on its own lane. You compare lanes side by side. |
| Results are lost when the kernel stops. | Flow keeps the results. You can see them without running Python. |
| Cells share variables in memory, in any order. | Cells share data only through named inputs and outputs, so the results always agree with the code. |

## Connect an agent

Open a flow and click **pair an agent**. Flow finds the agents that are installed on your computer. Click **Set up** to add Flow to the configuration of the agent. Flow asks before it changes a file. When the agent is connected, the workbench shows its name and its current task.

An agent that uses a terminal can also work without setup. Tell it to run `lumlflow guide`. This command shows the agent how to write cells and which commands to use.

## Start a flow

Install Flow and make a project for your notebooks:

```bash
uv tool install lumlflow
mkdir churn && cd churn
uv init
uv add pandas pyarrow luml-sdk
lumlflow ui
```

Open the address that `lumlflow ui` shows. Go to **Workspace** and click **New flow**. Then pair an agent and tell it what to build.

For all details, such as how to write cells, lanes, Git and commands, see the [flow user guide](https://github.com/luml-ai/luml/blob/main/lumlflow/docs/user-guide.md).
