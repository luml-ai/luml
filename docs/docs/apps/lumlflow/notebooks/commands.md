---
sidebar_label: 'Commands'
sidebar_position: 9
title: Notebook commands
---

# Notebook commands

You can do everything in the terminal that you can do in the workbench. The terminal and the workbench use the same notebook. The workbench shows changes from the terminal at once.

Run the commands in the project folder.

## Common options

| Option | What it does |
| --- | --- |
| `--flow <name>` | Selects the notebook, if the folder has more than one. |
| `--lane <name>` | Selects the lane. The default is the lane on disk. |
| `-m "why"` | Records the reason for a change. You see it in **Steps** and **Activities**. |
| `--json` | Prints the result as JSON. |

To see all options of a command, add `--help`, for example `lumlflow run --help`.

## Start and open

| Command | What it does |
| --- | --- |
| `lumlflow ui [directory]` | Opens Flow in the browser. Options: `--port`, `--host`, `--no-browser`, `--path <store>`, `--rotate-token`. |
| `lumlflow init [name] [directory]` | Makes a notebook. |
| `lumlflow status [directory]` | Lists the notebooks in a folder and the cells that are out of date. Also lists all open notebooks. |
| `lumlflow context` | Shows the lane, the cells that are out of date and why, what failed, and the last point. |
| `lumlflow guide` | Shows the guide for agents. |
| `lumlflow version` | Shows the version of Flow. |

## Cells

| Command | What it does |
| --- | --- |
| `lumlflow cells list [--stale]` | Lists the cells of the lane. `--stale` shows only cells that are out of date. |
| `lumlflow cells show <cell>` | Shows a cell: its state, inputs, outputs, last run and code. |
| `lumlflow cells new [cell]` | Adds a cell. `--after <cell>` connects it to the outputs of another cell. `--doc` adds a description. |
| `lumlflow cells edit <cell> --source <file>` | Replaces the code of a cell. |
| `lumlflow cells move <cell> --before <cell>` | Moves a cell. You can also use `--after <cell>`. |
| `lumlflow cells delete <cell>` | Removes a cell from this lane. |
| `lumlflow rename <cell> <new-name>` | Renames a cell and all references to it. |
| `lumlflow graph [--around <cell>]` | Shows how the cells are connected. |

## Run

| Command | What it does |
| --- | --- |
| `lumlflow run [cell]` | Runs a cell and the cells it needs. Without a cell, runs all cells at the end of the graph. `--force` runs again even if the result is up to date. |
| `lumlflow preflight <cell>` | Shows what a run would do and how long it would take, without running. |
| `lumlflow cancel` | Stops the run of this lane. |

## Results

| Command | What it does |
| --- | --- |
| `lumlflow asset preview <cell[.output]>` | Shows the saved preview of an output. |
| `lumlflow asset page <cell[.output]>` | Shows rows of a table output. Options: `--offset`, `--limit`. |
| `lumlflow asset download <cell[.output]> --to <path>` | Saves an output to a file. |

## Lanes and steps

| Command | What it does |
| --- | --- |
| `lumlflow lane list` | Lists the lanes. |
| `lumlflow lane new <name>` | Starts a lane. `--from <lane>` starts it from another lane. |
| `lumlflow lane use <lane>` | Opens a lane and writes its cells to `cells/`. |
| `lumlflow lane archive <lane>` | Puts a lane away. Its results stay. |
| `lumlflow rewind <step>` | Moves the lane back to a step. |
| `lumlflow checkpoint -m "name"` | Marks the newest step as a point. `--step <n>` marks an earlier step. |
| `lumlflow diff <lane> <lane> ...` | Compares two to five lanes. |
| `lumlflow adopt <cell> --from <lane>` | Takes the version of a cell from another lane. |
| `lumlflow export <file.py>` | Writes the cells of a lane to one Python file. |
| `lumlflow import <file.py>` | Reads an exported file into a lane. |

## Agents

| Command | What it does |
| --- | --- |
| `lumlflow agents list` | Lists the agents on your computer and their Flow setup. |
| `lumlflow agents setup <agent>` | Adds Flow to the settings of an agent. |
| `lumlflow agents remove <agent>` | Removes Flow from the settings of an agent. |
| `lumlflow mcp` | Runs the MCP server for an agent. The agent setup uses this command. |
| `lumlflow agent exec -- <command>` | Runs an agent command and records its changes under the agent name. |
| `lumlflow agent begin --label <name>` | Starts an agent session by hand. `lumlflow agent end` ends it. |
| `lumlflow skills list` | Lists the agent skills of this version of Flow. |

## Notebooks and maintenance

| Command | What it does |
| --- | --- |
| `lumlflow env status` | Shows the Python and the packages of the notebook. |
| `lumlflow flow delete <name>` | Deletes a notebook with its cells, results and history. |
| `lumlflow flow repair <name>` | Repairs a notebook whose history cannot be read. |
| `lumlflow gc [directory]` | Deletes saved values that nothing uses. |
| `lumlflow doctor [directory]` | Shows the state of Flow. Add its output to bug reports. |
| `lumlflow daemon status` | Shows the background process of Flow. |
| `lumlflow daemon stop` | Stops the background process of Flow. |
| `lumlflow tui` | Opens the experiments in the terminal. See [Terminal UI](../tui.md). |
