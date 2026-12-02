---
sidebar_label: 'Working with agents'
sidebar_position: 6
title: Working with agents
---

# Working with agents

Flow notebooks are made to work with AI agents, such as Claude Code or Codex. The agent reads and changes the cells. You see each change in the workbench as it happens.

Flow does not include an agent and does not start one. You use the agent that you already have.

## Connect an agent

Flow connects to agents over MCP. Do these steps one time for each agent:

1. Open a notebook.
2. In the top bar, click **Pair an agent**. The **AGENTS** dialog opens. It lists the agents that are installed on your computer.
3. Select the agents that you want to use.
4. Click **Set up**.
5. Read which file Flow will change, and click **Allow and set up**.
6. Start your agent, for example in the project folder.

When the agent connects, the top bar shows its name instead of **Unpaired**.

Set up adds one entry named `lumlflow` to the user settings of the agent. Flow keeps the other entries in the file, and it makes a backup of the file the first time. Flow does not add files to your project.

In the **AGENTS** dialog, you can also:

- click **Update** if the entry is out of date, for example after you install a new version of Flow,
- click **Remove** to delete the entry.

If Flow cannot change the settings of an agent, the dialog shows the entry. Copy it into the file that the dialog names.

You can also do this in the terminal:

```bash
lumlflow agents list
lumlflow agents setup claude-code
```

### Agents without MCP

An agent that works in a terminal can also use Flow without set up. Tell the agent to run:

```bash
lumlflow guide
```

This command shows the agent how to write cells and which commands to use.

## Give the agent a task

Tell the agent what to do in plain words, for example:

> In the churn notebook, load `data/customers.csv`, make features, and train a model that predicts `churned`. Try two models on separate lanes and compare them.

The agent first reads the state of the notebook. Then it adds and changes cells, runs them, and reads the results.

To ask about one cell, click **Send to agent** in the cell menu. Flow copies the lane, the cell name, the step and the description of the cell. For a failed cell, it also copies the error. Paste the text into your agent.

## See what the agent does

- The top bar shows each connected agent and the cell it works on.
- The card of that cell has the color of the agent.
- **Steps** and **Activities** show each change, who made it, and why.
- If you do not like a change, go back to an earlier step. See [Lanes](./lanes.md#go-back-to-an-earlier-step).

## More than one agent

You can connect more than one agent to the same notebook. Each agent has its own color. A second window of the same agent gets a number, for example `codex 2`.

When an agent works on a cell, other agents cannot change or run that cell. The lock stops when the agent moves to another cell, disconnects, or does nothing on the cell for 3 minutes. The lock is only for agents. You can always change the cell.

An agent that makes no call for 15 minutes is shown as not connected. Its next call connects it again.

## Agents that work outside your project folder

The agent can open a notebook that is in a different folder. If the agent cannot find a notebook by its name, it can call `status`. `status` lists each open notebook with its full path and lane.
