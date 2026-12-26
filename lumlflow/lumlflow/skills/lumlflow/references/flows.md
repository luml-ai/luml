# lumlflow agent guide

In a notebook, call `context` first. It names the lane you are on, what is
stale and why, what failed, and the last whole rewrite of `cells/`.
Flow writes edits on the checked-out lane to `cells/` at once. Edits on
another lane stay in the flow store.
`lumlflow lane use` rewrites `cells/` for the lane it checks out. `lumlflow
rewind` and `lumlflow adopt` rewrite them at once when they target the
checked-out lane.

`status` lists every flow the daemon has open under `open_flows`, with its full
path and lane, including flows outside your workspace. When a name the user
gives does not resolve, pass that path to `context` instead.

## Writing cells

- One class per file under `cells/`, with a `materialize(self, ctx, **inputs)`.
  Declarations are literals. lumlflow reads them by parsing the file, never by
  importing it. Nothing in a cell file runs at edit time.
- `consumes = {"name": "producer.output"}` wires inputs. A bare `"output"`
  resolves when exactly one cell on the lane produces it. lumlflow then
  rewrites it to the full spelling for you.
- `produces = {"name": "asset"}` declares outputs. The four words are `model`,
  `dataset`, `experiment` and `asset`. They classify the output; lumlflow infers
  the rendered kind from the value itself.
- A `model` output is what "Upload to LUML" packages. Return the fitted model
  object as is, from sklearn, xgboost, lightgbm, catboost or langgraph, or
  an `onnx.ModelProto`. The `ModelReference` that `ctx.tracker.log_model`
  returns works too. Packaging uses a sample of the model's inputs: sklearn
  needs one, xgboost and lightgbm use one when there is one, catboost,
  langgraph and onnx take none. It is
  taken from the first rows of a dataframe the cell consumes, so consume the
  training frame as an input instead of loading it inside the cell. A torch
  model takes tensors or arrays, not a dataframe, and only a module built
  from `torch.nn` classes alone is recognised as is: package it in the cell
  with `ctx.tracker.log_model(model, inputs=sample, flavor="torch")` and
  return that `ModelReference`. A transformers pipeline takes texts, not a
  dataframe: package it in the cell with
  `ctx.tracker.log_model(pipeline, inputs=texts, flavor="transformers")` and
  return that `ModelReference`. A Keras model takes tensors or arrays too, and
  returned as is it fails: package it in the cell with
  `ctx.tracker.log_model(model, inputs=sample, flavor="keras")` and return
  that `ModelReference`. Anything
  else, such as a dict of weights, numpy arrays, a custom class or metrics, is
  an `asset`. A cell that declares `model` and returns something else fails.
- Some flavors must be packaged in the cell, such as Pydantic AI agents and
  DSPy programs: returned as is, they fail. Build the model in a function inside
  `materialize`, call `ctx.tracker.log_model(make_agent, flavor="pydantic_ai")`
  (add `env_vars=["OPENAI_API_KEY"]` for provider keys, and build the agent
  with `defer_model_check=True` so the key is needed only when it runs) and
  return that `ModelReference` as the `model`, with `ctx.tracker.record` as an
  `experiment` output. A project-module agent can be passed as is or as
  `"module::agent"`.
- A DSPy program is packaged in the cell the same way. Keep the program in a
  workspace module, optimize it in the cell and package it there while its LM
  is configured, then return the reference:
  `qa_program.program = optimizer.compile(qa_program.program, trainset=...)`,
  then inside `with dspy.context(lm=lm):` call
  `ctx.tracker.log_model("qa_program::program", flavor="dspy",
  env_vars=["OPENAI_API_KEY"])` and return it as the `model` output next to
  `ctx.tracker.record`. A zero-argument factory defined in the cell works in
  place of the import path.
- Put imports inside `materialize`, not at the top of the cell file. The
  scaffolded `TYPE_CHECKING` header is the only module-level import a cell
  needs.
- A class with only a docstring is a note cell. It renders as markdown.
- Always name a cell. The filename is the name everything addresses it by.
- Params live in `params = {...}`. `ctx.seed()` applies `params["seed"]`.

## Values

- Assets are immutable. Never mutate a consumed input in place. Copy it first.
  Downstream cells and other lanes hold the same value.
- Two dict shapes get rich rendering. A `metric` is a flat dict of names to
  numbers (`{"auc": 0.91}`). An `eval` is a list of same-keyed row dicts with
  at least one numeric or boolean score per row.
- `ctx.tracker` records directly to the Experiments tracker through
  `log_param(s)` and `log_metric(s)`. Every other luml SDK tracker method
  (`log_model`, `log_attachment`, `log_span`, `log_eval_sample`, ...) is on it
  too, already bound to this run's experiment. Return `ctx.tracker.record` as an
  `experiment` output; it returns a reference to the tracker experiment, not
  the logged numbers.
- Track everything a run can tell you: params, metrics, evals, traces and
  files. Log every trained model with `ctx.tracker.log_model`. That links it
  to the run's experiment; a `model` output is a separate thing, the value
  the flow stores and uploads to LUML.
- Cells are non-interactive. `input()` fails immediately. Take values through
  `params`.
- Each run gets a scratch working directory. Return every file you want kept as
  a declared output.

## Lanes

Unlike a regular notebook, a flow keeps alternatives side by side as lanes.
To try several approaches, such as other features, models or params, start a
lane per approach with `new-lane` instead of adding cells for each one to the
same lane. A new lane starts from where its lane stands, and `diff` compares
two lanes.

## Workspace files

- Shared code such as `helpers.py` sits next to the flows. Import it inside
  `materialize` like any other module. lumlflow watches it. Editing it marks
  every cell stale and names the file as the cause.
- Reach data files through `ctx.workspace_dir` and `ctx.flow_dir`. Reading them
  marks the run `external`. lumlflow never memoizes a run after that.
- Workspace files do not belong to a lane. Starting a lane, putting one on
  disk, and rewinding never touch them.

## Tools

Connected over MCP, lumlflow serves `context` · `status` · `init-flow` ·
`new-cell` · `edit-cell` · `move-cell` · `run` · `asset-preview` ·
`new-lane` · `use-lane` · `rewind` · `checkpoint` · `adopt` · `diff`. It reads
back through `lumlflow://guide`, `flow://<path>/manifest`,
`flow://<path>/cells/<cell>` and `flow://<path>/previews/<cell>.<output>`.

Mark a step with `checkpoint` before a rewrite you may want to come back from,
or after a result worth finding again. The words sit on the step itself and
add no step. `context` reports the lane's latest one.

`rewind` moves the lane to a step and adds no step either: the lane stands
there, the later steps stay in its history, and `context` says when it is
behind its newest one. A change made from there moves the lane on from that
step. To keep the later steps reachable as they were, start a lane with
`new-lane` first — it starts from where the lane stands.

Each lane keeps its own cell order. `move-cell` changes it on that lane only
and adds no step: the move shows among the lane's activities and rides the
step before it, so `rewind` to that step brings it back. A lane that stands
behind its newest step refuses a move, since it would be lost on the way back;
start a lane with `new-lane` there instead. `flow.yaml` carries the root lane's
order, so a flow shared through git keeps it.

Somebody else may move the lane while you work. Your next change to it is
then refused, nothing lands, and the refusal names the step the lane went to.
Call `context`, then start a lane with `new-lane` or make the change again to
carry on from that step.

Another agent may be working on the same flow. The cell your last call named
is yours until you name another one, disconnect, or leave it alone for three
minutes, and no other agent can change or run it meanwhile. A change to a
cell somebody else holds is refused, nothing lands, and the refusal names who
holds it. Read it if you need to, and work on another cell until it frees up.

Address a flow by path, a cell by name (`features`), an output as
`cell.output`, and a lane by name.

The Agents panel and `lumlflow agents setup` install one user-level MCP entry.
The server command is `lumlflow mcp` on stdio, with no workspace argument.

### Reading experiments

These read-only MCP tools use the tracker served by Flow. Pass the SDK's
`experiment_id` even for a run outside a notebook. For a cell's experiment
output, take `tracker.id` from `asset-preview` when `tracker.state` is `ok`.
The tools work without opening a flow and never read or change layouts.

- `experiment-catalog` takes just `experiment_id`. It lists metric and
  distribution keys, media keys with their kinds, and training checkpoints.
  Each checkpoint gives the step, path, size, format, time and local file
  availability. For bucket addresses `exists` is null. No checkpoint is loaded.
- `experiment-metric` returns `points` with step, value and `logged_ms`.
  A NaN value appears as null and infinities as `"Infinity"` or `"-Infinity"`.
  Use the same tool for system metrics such as `system/memory_gb`. Compare
  them by time because their steps count samples independently of training.
- `experiment-media` returns `items` with step, item name, absolute local
  `file_path`, size and `logged_ms`. Only items logged at the requested steps
  appear. The file contents stay on disk. A missing file raises a tool error.
- `experiment-distribution` returns `points` with each step's minimum,
  maximum, bin counts, separate NaN and infinity counts, and `logged_ms`.

For the last three tools, pass the exact `key` from the catalog. Optional
`start_step` and `end_step` are inclusive. Narrow the range for a long run
or if a metric exceeds 20,000 points per call. Times are Unix milliseconds
when available. For example, call `experiment-distribution` with
`{"experiment_id":"run-42","key":"weights/head","start_step":750,"end_step":800}`.

## The same, as verbs

For an agent that is itself a CLI:

`lumlflow context` · `lumlflow status [directory]` ·
`lumlflow cells list [--stale]` · `lumlflow cells show <cell>` ·
`lumlflow cells new [cell] [--after <producer>] [--anchor <cell>]
[--all-outputs]` · `lumlflow cells move <cell> (--before <cell> | --after
<cell>)` · `lumlflow rename <cell> <new-name>` ·
`lumlflow cells delete <cell>` · `lumlflow run [cell[.output]]` ·
`lumlflow preflight <cell>` · `lumlflow asset preview <cell[.output]>` ·
`lumlflow lane list` · `lumlflow graph` · `lumlflow lane new <lane>` ·
`lumlflow lane use <lane>` · `lumlflow diff <a> <b>` ·
`lumlflow adopt <cell> --from <lane>` · `lumlflow rewind <step>` ·
`lumlflow checkpoint -m "why" [--step <step>]` ·
`lumlflow agents list` · `lumlflow agents setup <harness>` ·
`lumlflow agents remove <harness>` · `lumlflow guide`

A new or renamed cell is named like an identifier: lowercase letters, digits and underscores, starting with a letter and not a Python keyword (`my_cell_1`).

Renaming a cell is free. References bind to identity, so nothing goes stale and
no cache is lost. `mv` on the file does the same thing.

Daemon-backed verbs take `--json`. Definition and lane-history changes take
`-m "why"`, which is what the history reads back.
