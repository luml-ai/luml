# Proposals

The SDK tracker records metrics, parameters, attachments, traces and eval samples. Flow
shows experiments and comparisons through a shared UI package also used by the LUML app
for uploaded experiments. Metrics are line charts; eval values are text. Notebook outputs
contain a limited snapshot made when a cell finishes.

Flow previews saved `.luml` models as a manifest and file list. The LUML app shows an
experiment snapshot only when the model carries one. Agents read experiments through
tracker code; Flow's MCP server has no experiment-reading tool.

## Problems

- A person who trains models on images or audio can't see in Flow how generated samples
  change during training. They need a second tool for it.
- A person who trains a neural network can't see whether its weights and gradients stay
  healthy, and can't find the step where training broke.
- Nothing shows the weights of a saved model.
- An eval sample whose input or output is an image or a recording shows as text.
- A noisy loss is hard to read: there is no smoothing, no logarithmic scale, no time axis,
  and two metrics can't be put on one chart.
- An experiment with hundreds of metrics is a flat list of pages. Nothing groups the
  charts and nothing lets the person put the important ones first.
- A chart can't be taken out of Flow for a paper or a report.

## Solution

The chart grid becomes a set of panels. A panel is a line chart, a media panel or a
distribution panel. The SDK learns to log what the new panels show, and the same panels
appear wherever the chart grid is today and in a cell's output.

The SDK adds media logging, distributions of weights, gradients and activations,
checkpoints and automatic system metrics. A checkpoint is a reference to a file. The SDK
can save that file or take one the person's code wrote. Eval inputs, outputs and
references can contain media. Saved PyTorch models carry a weights summary and, when it
can be captured, a graph of their layers.

After a training failure, the person re-runs a short range from a checkpoint in their own
code, with more detailed distribution logging. One SDK call starts the re-run, and Flow
shows the code for it next to each checkpoint. The re-run is a new experiment linked to
the first. It starts with a copy of the first experiment's metrics and distributions up to
the checkpoint, so it shows the whole curve by itself, and its steps continue from the
checkpoint's step. Continuing a run that stopped is the same call. The original experiment
stays intact so the two runs can be compared. Sparse logging serves the full run; dense
logging serves the range being investigated.

The Metrics tab supports grouped and searchable panels, layout customization, media views
across training steps, and distribution heatmaps with step histograms. Line charts gain
smoothing, a time axis, log scales, combined metrics and export. Checkpoints and their
re-runs are visible alongside training metrics. Live panels update during training, and
heavy logging produces a size warning in both the UI and SDK.

The same panels serve experiment comparisons and uploaded experiments. Media appears in
eval tables and dialogs. Notebook outputs show live media and distribution panels. Saved
model previews in Flow and the LUML app show layer weight summaries and the model graph.
Flow's MCP tools let agents read the experiment data, the weight summaries and the graph.

Uploading a re-run to LUML can also upload the experiments it was re-run from, and the
LUML app links a re-run to the experiment it came from. In the LUML app a person changes
the layout for their own browser and passes it on as a link.

Everything works in free Flow: local, offline, without an account.

Not in this version: dragging panels, free resizing, a free canvas, export of media
panels, and a layout saved on LUML's servers. Flow does not run a re-run itself; it only
shows the code for it.

# Design

## Design assets

`SPEC-assets/` holds the approved screens as Vue prototypes with sample data. They fix the
look, the states and the wording. They do not fix structure or logic, and their charts are
static stand-ins. Each `*.stories.ts` file lists the states that were drawn.

| Directory | Shows |
|---|---|
| `SPEC-assets/ExperimentPanels/` | Sections, toolbar with the layout menu, automatic order as a temporary view, the four messages about layouts and links, the copied range on a re-run's charts, panel card and its menu, line chart, media panel, distribution panel, image preview, checkpoint list |
| `SPEC-assets/ExperimentDetailsPage/` | Metrics and Evals tabs: running state, warning, size line, re-run line, empty state |
| `SPEC-assets/ExperimentsComparison/` | Panels for several experiments |
| `SPEC-assets/EvalsDatasetsList/` | Evals table with media cells |
| `SPEC-assets/TracesDialog/` | Eval sample dialog with media fields |
| `SPEC-assets/CellOutputTabContent/` | Media and distribution blocks in a cell's output |
| `SPEC-assets/ModelWeights/` | Table of layers with the open layer's histogram; the model graph folded, opened, searched and too large to expand |
| `SPEC-assets/LumlPackagePreview/` | `.luml` model preview with the Weights section |

## Logging

- New tracker calls: `log_image`, `log_audio`, `log_video`, `log_distribution`,
  `log_distributions`, `log_checkpoint` and `save_checkpoint`. Each takes a name and a
  step the way `log_dynamic` does.
- A media name can hold several items at one step, each with its own item name. The panel
  shows them side by side.
- `log_distribution` takes any array of numbers. `log_distributions` takes a PyTorch or
  Keras model and logs the weights and gradients of every layer, or of the layers named.
  Activations are logged with `log_distribution`. Neither framework becomes a dependency
  of the SDK.
- `log_distributions` skips steps by itself: it logs once every N steps unless the person
  sets another N. There is no limit on steps or layers.
- A logged distribution keeps its own value range and its counts per bin. NaN and infinite
  values are counted apart from the bins.
- `log_checkpoint` records the path as given, the step, the file's size and the time. The
  path can be a local path or an address in a bucket. Flow checks whether the file exists
  only for a local path, and never looks inside it. Flow and the SDK never copy or remove
  checkpoint files.
- `save_checkpoint` writes the file and logs it in one call. It takes the path, a PyTorch
  model with its optimizer or a Keras model, and any extra values the person passes. The
  file is written by the framework's own saving, so it opens without the SDK.
- `get_checkpoints` returns the checkpoints of an experiment as checkpoint objects. A
  checkpoint object has `step`, `path`, `size`, `format`, the time, and whether a local
  file is there. Its `load()` opens a file that `save_checkpoint` wrote, with the
  framework's own loading, and passes its arguments on to it. For a file logged with
  `log_checkpoint`, or a path that is not local, the person's code loads from `path`. No
  SDK call returns a loaded state by itself.
- System metrics are logged under the `system/` prefix. Collection starts with the
  experiment and can be turned off when the tracker is created. A machine without a GPU,
  or without the library that reads it, gets CPU and memory only and no error.
- While an experiment is active the SDK records every 30 seconds that it is alive.
- A checkpoint at step n holds the state after step n.
- In a re-run, a logging call without a step continues from the checkpoint: the first such
  call for a name logs at the checkpoint's step + 1. This holds for metrics, media and
  distributions. A step given in the call is used as given.

## Storage

An experiment has its own database, `exp.db`, in its own folder. The tracker also has one
shared database, `meta.db`, with the list of experiments and groups. Only the experiment's
database and folder travel with an exported or uploaded experiment.

Weights themselves are stored by neither database. During training the tracker keeps only
their distributions. The weights are in the checkpoint files, which stay where the
person's code put them, and in the model inside a `.luml` file.

The names and types below are fixed. Times are milliseconds since the Unix epoch in
columns named `logged_ms`, as in `metric_points`. The logged size of an experiment and the
growth estimate are computed, not stored.

### New tables in `exp.db`

`media_keys` has one row per logged media name.

| Column | Type | Meaning |
|---|---|---|
| `id` | INTEGER PRIMARY KEY | |
| `key` | TEXT NOT NULL UNIQUE | The logged name |
| `kind` | TEXT NOT NULL | `image`, `audio` or `video` |

`media_items` has one row per item at a step. Its primary key is `media_id`, `step`,
`item`.

| Column | Type | Meaning |
|---|---|---|
| `media_id` | INTEGER NOT NULL | `media_keys.id` |
| `step` | INTEGER NOT NULL | |
| `item` | TEXT NOT NULL | The item name; an empty string when the call names none |
| `file_path` | TEXT NOT NULL | Name of the attachment that holds the file |
| `size` | INTEGER | Bytes |
| `logged_ms` | INTEGER | |

`distribution_keys` has the columns `id` and `key`, as `metric_keys` does.
`distribution_points` has one row per logged step. Its primary key is `distribution_id`,
`step`.

| Column | Type | Meaning |
|---|---|---|
| `distribution_id` | INTEGER NOT NULL | `distribution_keys.id` |
| `step` | INTEGER NOT NULL | |
| `min` | REAL | Lowest finite value; NULL when there is none |
| `max` | REAL | Highest finite value; NULL when there is none |
| `counts` | TEXT NOT NULL | JSON array of integers, one per bin; bins of equal width from `min` to `max` |
| `nan_count` | INTEGER NOT NULL | |
| `inf_count` | INTEGER NOT NULL | |
| `logged_ms` | INTEGER | |

`log_distributions` writes the keys `weights/<layer name>` and `gradients/<layer name>`.

`checkpoints` has one row per step. Logging the same step again replaces the row.

| Column | Type | Meaning |
|---|---|---|
| `step` | INTEGER PRIMARY KEY | |
| `path` | TEXT NOT NULL | As given |
| `size` | INTEGER | Bytes; NULL when not known |
| `format` | TEXT | `torch` or `keras` when `save_checkpoint` wrote the file; NULL for `log_checkpoint` |
| `logged_ms` | INTEGER | |

`experiment_info` holds single values of the experiment: `key` TEXT PRIMARY KEY and
`value` TEXT NOT NULL.

| Key | Value |
|---|---|
| `rerun_of_id` | ID of the first experiment |
| `rerun_of_name` | Its name as last known: written when the re-run starts, refreshed when the experiment is exported or uploaded |
| `rerun_step` | The checkpoint's step |
| `layout` | The copy of the layout the experiment uses, its own or its group's, as JSON; written only into an exported copy |
| rerun_time_shift_ms | Milliseconds between the checkpoint's time in the first experiment and the start of the re-run; absent when no history was copied |
| group_id | ID of the experiment's group; written only into an exported copy |
| group_name | Its name; written only into an exported copy |
| group_layout | The copy of the group's layout as JSON, also when the experiment has its own; written only into an exported copy |
| group_layout_ms | When that copy was made |

Every path that makes a copy of an experiment writes `layout` and refreshes
`rerun_of_name` in it: `tracker.export()` and `link_to_model`, for both snapshot formats.
The copy holds the layout as it was at that moment. A later change in Flow does not reach
an experiment that was already uploaded.

The same paths write `group_id`, `group_name`, `group_layout` and `group_layout_ms`. The
SDK writes them, with or without Flow, so an experiment logged through the SDK alone
carries its group too.

### Changes to existing data in `exp.db`

- `metric_buckets` gets `first_logged_ms` INTEGER and `last_logged_ms` INTEGER. They are
  NULL where the time is not known.
- System metrics are ordinary metrics under `system/`. They have no table of their own.
- An eval sample holds media only when it was logged as media through the SDK. A string
  that looks like a file path stays text.
- A media value in the `inputs`, `outputs` or `refs` of an eval sample is this object in
  place of the text:

```json
{"_media": {"kind": "image", "file_path": "_media/evals/42-input.png", "size": 20480}}
```

### Files

- Media files are attachments in a reserved folder, `_media/`: panel media under
  `_media/panels/`, media of eval samples under `_media/evals/`. They are written,
  exported and read the way attachments are. There is no second archive.
- The Attachments tab shows `_media` as one folder, and the files in it open like any
  attachment.
- `log_attachment` refuses a name inside `_media/`.

### New columns in `meta.db`

| Table | Column | Type | Meaning |
|---|---|---|---|
| `experiment_groups` | `layout` | TEXT | The layout as JSON; NULL means the automatic order |
| `experiments` | `alive_ms` | INTEGER | Time of the last alive signal; NULL when none was ever recorded |
| `experiments` | `rerun_of` | TEXT | ID of the first experiment |
| `experiments` | `rerun_step` | INTEGER | The checkpoint's step |
| experiments | layout | TEXT | The experiment's own layout as JSON; NULL means it uses its group's |

The layout names panels by their logged name. A name an experiment does not have is
skipped.

```json
{
  "pinned": ["train/loss"],
  "hidden": ["system/disk"],
  "wide": ["samples/audio"],
  "log_scale": ["train/loss"],
  "added": {"train/loss": ["val/loss"]}
}
```

### In the model file

The weights summary is metadata of the model, not experiment tracking. `save_torch` writes
it when it packages the model, with or without an experiment, and the tracker and `exp.db`
are not involved. Its one use is the Weights section of a saved model.

The weights summary is a metadata entry of the `.luml` model file with the tag
`luml.ai::weights_summary:v1` and the file `weights_summary.json`, stored the way
`reference_profile.json` is.

```json
{"layers": [{"name": "decoder.proj.weight", "shape": [80, 256], "parameters": 20480,
  "mean": -0.011, "std": 0.047, "min": -0.21, "max": 0.19, "counts": [3, 41, 207]}]}
```

The model graph is a second metadata entry of the same file, with the tag
`luml.ai::model_graph:v1` and the file `model_graph.json`. A node is a layer of the model,
an operation between layers such as an addition, or an input or output. An edge says that
the output of one node goes into another. `module` names the layer. The node's rows in the
weights summary are those whose names start with module followed by a dot, so
encoder.layer.1 does not take the rows of encoder.layer.10.

```json
{"nodes": [{"id": "input", "type": "input"},
           {"id": "encoder.embed", "type": "Embedding", "module": "encoder.embed"},
           {"id": "add_1", "type": "add", "scope": "encoder"}],
 "edges": [{"from": "input", "to": "encoder.embed", "shape": [1, 128]}, {"from": "encoder.embed", "to": "add_1", "shape": [1, 128, 256]}]}
```

An operation node has `scope`, the name of the module it runs inside. An edge has `from`,
`to` and, when it is known, `shape`: the shape of the tensor that passes along it.

The graph has one level of detail: a node for each leaf module that is called, a node for
each operation outside the leaf modules, and the inputs and outputs. A leaf module is one
that has no child modules, such as Linear, Conv2d or LayerNorm. It is one node and is not
taken apart. Any other module is not a node: what it computes itself is recorded as
operation nodes with its name as scope. So MultiheadAttention, which has a child module
and computes with functions, is a module that opens to its operations. An operation is a
tensor operation as PyTorch records it, such as linear, matmul or softmax, and is not
taken apart further. The depth of the graph is therefore the depth of the model's module
tree plus one level of operations. A module called twice gets two nodes with the same
`module`. When this level can't be captured for a model, the model gets no graph, in
either format of `save_torch`.

`save_torch` writes both entries with the builder's `add_metadata`, so they carry
`producer_tags` as the reference profile does. `manifest.json` does not change.

### In the notebook and the browser

- A media or distribution block in a notebook's stored output is a new block kind, `media`
  or `distribution`, with the fields `experiment_id`, `store` and `key`.
- The view settings are folded sections, the view of a media panel, picked items,
  smoothing and the X axis. Log scale and added metrics are kept in the browser too where
  the layout is read-only. The limits on what the browser keeps are under "Where the
  layout can be changed". Flow keeps them in the browser's local storage under
  `luml.experiments.view.<group id>`.
- The LUML app keeps the same settings, and the person's layout, under three kinds of key:
  `luml.experiments.view.artifact.<artifact id>`, `luml.experiments.view.group.<group id>`
  and `luml.experiments.view.collection.<collection id>`. Which one a page uses is under
  "Where the layout can be changed".
- A comparison across groups in Flow keeps its layout under
  `luml.experiments.view.groups`.

## Backward compatibility

Every change to a stored format only adds to it. Nothing that exists today changes its
meaning, so older software keeps reading what it knows. Each task keeps the rules below
for what it adds.

The experiment's database has a format revision, and it records the lowest revision that
may read it and the lowest that may write to it. This feature is revision 5, added by one
migration. Today's revision is 4.

Revision 5 adds to `exp.db`:

- the tables `media_keys`, `media_items`, `distribution_keys`, `distribution_points`,
  `checkpoints` and `experiment_info`;
- the columns `first_logged_ms` and `last_logged_ms` on `metric_buckets`. Rows that exist
  at the migration keep NULL in them.

It changes two recorded values and nothing else. The lowest revision that may write goes
from 4 to 5. The lowest revision that may read stays 2. No existing table, column or view
is changed or removed.

Every task that needs one of these writes it into migration `005`. No task creates a
revision of its own. The browser reader adds 5 to the revisions it knows.

`meta.db` has its own migrations and no such limits. One new migration, `007`, adds the
five columns listed under Storage.

| Case | Outcome |
|---|---|
| An experiment recorded before this version is opened in the new Flow or LUML app | It opens with its line charts in sections. Viewing does not change its file |
| The time axis for such an experiment | It works. The time is taken from the logged points |
| The new SDK logs to such an experiment | The experiment moves to the new revision on the first write that needs it, as today |
| An older Flow, SDK or LUML app opens an experiment of the new revision | It opens and shows what it knows. The lowest revision that may read stays as it is |
| An older SDK logs metrics to an experiment of the new revision | It gets today's error that asks to upgrade the SDK. The lowest revision that may write is raised |
| An active experiment written by an older SDK, with no alive signal ever recorded | It is shown as running and updates, as today |
| An export made before this version | It opens in the new Flow and LUML app, for both existing export formats |
| An export made by the new SDK, opened by an older viewer | It opens. Media files are attachments, so an older viewer lists them on its Attachments tab |
| `meta.db` used by an older SDK in the same folder | It keeps working and does not see layouts |
| A cell output stored before this version | It stays the copy it is. The cell gets the new blocks when it runs again |
| A model with a weights summary or a graph in an older Flow, LUML app or model server | It loads as before. Both are skipped |

- Existing SDK calls keep their signatures and behavior. Two things are new for a script
  that only upgrades the SDK: `system/` metrics appear in its experiments, and the alive
  signal is recorded. A failure of either never fails or stops the experiment.
- Existing endpoints of Flow's API and existing MCP tools keep their responses. New data
  comes through new endpoints, new tools or added fields.
- `DynamicMetrics` leaves the public exports of the shared experiments package. Flow and
  the LUML app move to the panels in the same change.
- The existing tests that run a released SDK against the current store cover the new
  revision.

## Panels

- The panels replace `DynamicMetrics` in the shared experiments package. The old grid does
  not stay next to them.
- Heatmaps and histograms are drawn with Plotly, as the line charts are. No second chart
  library is added.
- Images, audio and video are drawn by the preview components of the attachments package.
  The app gives the panels and the evals table a way to read an attachment by its name,
  for each experiment shown, also in a comparison in the LUML app.
- Every kind of data is read both ways: from Flow's API, and in the browser from an
  uploaded or exported experiment. Each task that adds a kind of data covers both.
- A section is named by the part of the name before the first `/`. Sections come in the
  order their first name was logged. Sections load when unfolded, 50 panels at a time.
  Search filters panels by name. Names without a slash belong to "No prefix"; logged
  prefixes remain separate from UI sections such as "Pinned" and "Hidden".
- Media panels offer all items at one step, a grid of steps by items, and two to four
  picked items side by side. Step sliders of panels shown together move together. Each
  tile shows only data logged at the selected step. Images open large with a download.
- Distribution panels show a heatmap and open a step's histogram on click. The value axis
  starts cut to the main mass and can switch to the full range. NaN and infinite values
  are marked separately and excluded from histograms.
- A heatmap has one column per logged step. Nothing is summed. When there are more logged
  steps than columns fit, evenly spaced ones are shown and zooming in shows the rest. A
  step with NaN or infinite values keeps its mark when its column is not shown, and the
  person can go to that step from the mark. Values outside the cut axis are marked only on
  the columns shown. The line under the scale that says how many values lie outside counts
  every logged step.
- Smoothing and the X axis (step or time from the start of the run) are shared settings
  for line charts. System metrics always use time. Each chart supports a log scale and
  additional metrics. Line charts and distributions export as PNG, SVG and CSV.
- Panels can be pinned to the top, hidden or made full width. Reset restores automatic
  order and clears log scales and added metrics after confirmation. Search includes hidden
  matches in a "Hidden" section with "Show".
- Checkpoints show in three places. On a line chart drawn over steps, each step that has a
  checkpoint gets a dashed vertical line with a small flag, with the tooltip "Checkpoint
  at step n". A "Checkpoints · n" button in the toolbar of the Metrics tab opens a list
  with one row per checkpoint: step, size, time, path, and the re-runs started from it as
  links to those experiments. A re-run shows its parent experiment and checkpoint step
  under its title: "Re-run of <first experiment> from its checkpoint at step n", where
  the name links to the first experiment. An experiment without checkpoints has no button
  and no marks.
- While a run is going, the panels update without the refresh button. The button stays.
- An active experiment that has not recorded that it is alive for 2 minutes is shown as
  not responding: no "Running" tag, no warning, and panel updates pause. Its status in the
  tracker is not changed. Liveness checks continue; a fresh heartbeat automatically
  restores live updates and the running state. The SDK records the signal every 30
  seconds, so 2 minutes is four missed signals.
- Heavy logging shows a warning with the estimated growth rate, without stopping logging.
  The SDK prints the same estimate once per run when the rate first crosses the warning
  threshold. After the run finishes, the warning becomes a plain line showing logged size.
  Logging is heavy when the experiment grows faster than 5 GB a day. The rate is the size
  of what was logged in the last 10 minutes, scaled to a day; exp.db and media files
  count. Nothing is measured in the first 10 minutes of a run, so a short dense re-run
  gets no warning. The page shows the warning while the rate stays above the threshold.
- The docs get a page section on logging media, distributions and checkpoints, and one on
  logging less. The checkpoints part walks through a re-run: save checkpoints, find the
  step where training broke, re-run from the checkpoint before it with dense logging, and
  compare the two experiments. "How to log them" and "How to log less" link to them.

## Where the layout can be changed

Pin, hide, full width and reset are available only where the table says so. Elsewhere
these controls are not shown.

Log scale and added metrics work in every place except a cell's output. Where the layout
cannot be changed, they start from the layout shown and the person's changes to them are
remembered in the browser. Browser view settings described in Storage are available
everywhere.

| Place | Layout used | Pin, hide, full width, reset |
|---|---|---|
| Experiment in Flow | Its own when it has one, otherwise its group's | Yes |
| Comparison in Flow, one group | That group's | Yes |
| Comparison in Flow, several groups | Automatic order, with the person's changes kept in the browser | Yes, kept in the browser |
| Cell's output | Order of logging | No |
| Experiment opened from a `.luml` file in Flow | The copy inside the experiment | No |
| Experiment in the LUML app | The copy inside the experiment, with the person's changes kept in the browser | Yes, kept in the browser |
| Comparison in the LUML app | For experiments of one group, the newest copy of the group's layout among them. Otherwise the copy when all carry the same one, or automatic order. With the person's changes kept in the browser | Yes, kept in the browser |

An experiment in Flow uses its group's layout until the person chooses "Use own layout" in
the panel toolbar. Its own layout starts as a copy of the group's, and from then on
changes made on that experiment are kept for it alone. "Back to group layout" removes the
experiment's own layout after confirmation. The toolbar says whose layout is shown: the
group's or the experiment's own.

A comparison within one group always uses the group's layout and ignores the experiments'
own ones. Changes made in the comparison go to the group. A new experiment and a re-run
start on the group's layout. The toolbar has one button for this, "Layout · <group>" or
"Layout · this experiment". Its menu holds the two actions and "Reset layout".

In the LUML app nothing about the layout is written to the server or into the artifact.
The copy inside the experiment is the starting layout for everyone who opens it. A
person's pins, hidden panels, full-width panels, log scales and added metrics are kept in
their browser on top of the copy, and reset returns to the copy.

These changes stay after a reload and after the browser is restarted. Another browser or
device starts from the copy. So does an experiment that is uploaded again, because it
becomes a new artifact. To give everyone the same layout, set it in Flow before the
upload.

The panel toolbar in the LUML app has "Copy link to this view". It copies the page address
with the current layout in it. Opening the link shows that layout, and it is stored in
that browser only once the person changes something there. The control was not drawn, so
its look is the implementer's choice.

### Where the LUML app keeps a person's layout

The LUML app keeps a person's layout at one of three levels.

| Page | Level | Key |
|---|---|---|
| One experiment | The artifact | `luml.experiments.view.artifact.<artifact id>` |
| Comparison of experiments that are all of one group | The group | `luml.experiments.view.group.<group id>` |
| Any other comparison: several groups, or an experiment that carries no group | The collection | `luml.experiments.view.collection.<collection id>` |

A change made while comparing two experiments of a group shows in every comparison within
that group. It does not show in a comparison of another group or in a mixed one. A change
made in a mixed comparison shows in every mixed comparison of the collection. The page of
one experiment is affected by neither.

A group is a group of the SDK tracker, so an experiment logged without Flow has one too.
Group IDs are random, so the groups of two trackers never merge. An experiment uploaded
before this version carries no group, and a comparison with it is kept at the collection
level.

A comparison within one group starts from the newest copy of the group's layout among the
compared experiments, by `group_layout_ms`. Any other comparison starts from the copy when
all the experiments carry the same one, and from automatic order otherwise. The browser
keeps the whole layout the person ends up with, not the difference from the start. "Reset
layout" removes it and returns to the start.

A comparison across groups in Flow starts from automatic order. The person's changes there
are kept in the browser, as one layout for all such comparisons of the tracker.

### Automatic order as a temporary view

The layout menu has "Show automatic order" wherever a layout is shown. It shows every
panel in automatic order: nothing pinned, hidden or full width, no log scales and no added
metrics. The saved layout is not changed, and "Show saved layout" brings it back.

While it is on, the toolbar button reads "Layout · automatic" and a panel's menu keeps
only the export: nothing that would need saving can be changed. It holds for this person
in this browser until the page is reloaded. An export or upload made meanwhile takes the
saved layout. "Show automatic order" is in the menu once something in the layout was
changed.

### Limits of the browser's storage

Layouts and view settings are in the browser's local storage in both apps. They are
written at each change, so a reload, a closed tab or a restarted browser loses nothing. A
private window, or a browser set to clear site data, does not keep them.

- All entries together take at most 1 MB and number at most 100. One entry takes at most
  100 KB.
- When a change does not fit, the entries opened longest ago are removed one by one until
  it does. The entry being changed is never removed, and entries opened in this session go
  last.
- The person is then told what was removed: "To make room, saved layouts were cleared for:
  tts, asr-baseline", with "and n more" after three names. Each entry keeps the name of
  its group, collection or experiment for this.
- A removed entry puts that view back at its starting layout. No experiment is changed.
- When one entry is over 100 KB, or the browser refuses to store anything, the change
  holds until the tab is closed and the person reads "This layout could not be saved in
  this browser".

### The link to a view

- The layout is in the fragment of the address, after `#`. A fragment is not sent to the
  server, so the server's limit on the length of an address does not apply.
- A panel is named by its number in the list of the page's panel names sorted by name.
  Hidden, full-width and log-scale panels take one bit per panel each. Pinned panels are a
  list of numbers in their order. Added metrics are pairs of numbers. The result is
  compressed and written in URL-safe base64.
- The link carries a short checksum of the list of names. When it does not match on
  opening, the layout is not applied and the person reads "This link was made for a
  different set of panels". Artifacts in LUML do not change, so this guards against a link
  edited by hand.
- A link longer than 2,000 characters is not made, and the person reads "This view is too
  large for a link". With numbers that takes tens of thousands of panels.

### Edge cases

| Case | Outcome |
|---|---|
| The layout names a panel that some of the compared experiments lack | The panel shows with the lines of those that have it |
| The layout names a panel that no shown experiment has | It is skipped and stays in the layout |
| A chart has an added metric the experiment lacks | The chart shows without it |
| A run that is going logs a new name | Its panel appears in its automatic place, not pinned |
| An experiment got its own layout, and the group's layout changed later | The experiment's own layout does not change |
| Two tabs of Flow change a group's layout | The last write wins; the other tab shows it after a refresh |
| In the LUML app a person has a saved layout and a newly uploaded experiment brings a newer copy | The person's layout holds; "Reset layout" returns to the copy |
| A link to a view is opened where some panels are missing | The checksum does not match, and the layout is not applied |
| An entry in the browser was removed to make room | That view is back at its starting layout |

## Re-running from a checkpoint

One SDK call, `resume_from`, starts a re-run. It takes the first experiment and a step,
starts a new experiment linked to them and returns the checkpoint object, the same kind
`get_checkpoints` returns. Without a step it takes the last checkpoint. The return type
does not depend on how the file was saved. The training loop stays the person's code:

```python
ckpt = tracker.resume_from("tts-ft-v2", step=750)
state = ckpt.load(map_location="cuda")
model.load_state_dict(state["model"])
```

Flow does not launch training. Each row of the checkpoint list in Flow has a "Re-run from
this checkpoint" action. It opens a dialog with the code for that checkpoint, with the
experiment and the step filled in, and a copy button. A checkpoint whose file is not found
has no such action. The dialog was not drawn, so its look is the implementer's choice.

The new experiment has its own ID and records the first experiment's ID, its name and the
checkpoint's step. The first experiment's data is not changed, and the two can be
compared. Naming a step that has no checkpoint in the first experiment is an error.

A re-run can run on another machine when the checkpoint's path is reachable from there,
such as a bucket address or a shared disk. When the first experiment is not in the local
tracker, `resume_from` takes its ID, the step and the path, and may take its name. The
link is recorded all the same, and Flow shows the name, or the ID, without a link.
Checkpoint files are not uploaded to LUML.

A checkpoint at step n holds the state after step n, so the re-run logs from step n + 1
and its charts line up with the first experiment's in a comparison. A line chart of a
re-run marks the step it was started from the way it marks a checkpoint, with the tooltip
"Re-run started from the checkpoint at step n".

`resume_from` copies the first experiment's history into the re-run, so the re-run shows
the whole curve by itself: every metric point and every logged distribution with a step up
to the checkpoint's step. The first experiment's points after the checkpoint are not
copied. Media, eval samples, traces, attachments, checkpoints and system metrics are not
copied either, so the copy stays small: a metric point takes about 25 bytes, and
distributions of the full run are logged sparsely.

Nothing in storage marks a copied point: a point with a step up to `rerun_step` is copied,
a later one is the re-run's own. `resume_from(..., copy_history=False)` skips the copy for
a very long run. When the first experiment is not in the local tracker there is nothing to
copy from, and the re-run starts at step n + 1 without history. A re-run of a re-run
copies from it and so gets the history of the whole chain.

The charts of a re-run show which part is copied. On a line chart the range up to
`rerun_step` has a faint tint and ends in a dashed vertical line with a small icon. The
icon's tooltip reads "Steps up to n are copied from <first experiment>. Later steps are
this re-run's own." The tint and the icon tell it apart from the mark of a checkpoint,
which has a flag.

- On the time axis the line stands at the time of the last copied point.
- A distribution heatmap gets the same line and tooltip after the column of the last
  copied step. This was not drawn.
- A panel with no point at or before `rerun_step` has no mark: the copy was skipped, or
  the name was first logged in the re-run.
- A comparison of several experiments has no mark.
- A re-run of a re-run marks its own `rerun_step` and names the experiment it was re-run
  from.
- The LUML app shows the same mark.

On "Time from start" the copied points keep their time from the first experiment's start,
and the re-run's own points continue from the checkpoint's time. The hours or days between
the two runs are not shown. The re-run records that gap as `rerun_time_shift_ms`, and the
time axis takes it off the re-run's own points.

The re-run goes into the first experiment's group unless the call names another. When the
first experiment is not in the local tracker and no group is named, it goes into the
default group.

Continuing a run that stopped is the same call, and the continuation is a new experiment.
Logging into the first experiment again is not a way to continue: a step logged twice
replaces the earlier value. A re-run can be re-run, and each one records the experiment it
was started from. Each one carries the copied history of those before it.

While the first experiment is in the tracker, Flow shows its current name as a link. When
it is not, Flow shows the recorded name as plain text, or the ID when no name was
recorded, with the tooltip "This experiment is not in this tracker". Flow can't tell a
deleted experiment from one made on another machine, so both look the same.

An experiment that has re-runs can be deleted. The confirmation says how many re-runs it
has, and that they keep their copy of its metrics and distributions but lose its media and
the comparison with it. The re-runs keep their data and their line. In a chain A, B, C,
deleting B leaves C with B's name as text, and nothing ties C to A.

## Uploading a re-run to LUML

The upload of a re-run can take along the experiments it was re-run from. The upload
dialog of a re-run has the switch "Also upload the experiments it was re-run from". It is
off until the person turns it on, in an automatic upload too: a re-run carries the history
it needs.

- With the switch on, every experiment up the chain that is not yet in the orbit is
  uploaded, oldest first, and the re-run goes last.
- In an automatic upload each of them goes by the rule an automatic upload follows today:
  with its models, the experiment embedded in each. In a custom upload each goes as the
  experiment alone.
- They go to the re-run's collection under their experiment names, because the LUML app
  compares experiments within one collection.
- The dialog lists everything that will be uploaded, with the size of each item and the
  total. An experiment that is already in the orbit reads "Already uploaded" and is not
  sent again.
- An experiment that is not in the local tracker can't be uploaded, and the chain stops at
  it. When the experiment the re-run was started from is not there, the switch is disabled
  and says why.
- When one upload fails, nothing after it is sent. A retry skips what is already uploaded.
- Checkpoint files are not uploaded.
- The publish screen of the TUI has the same switch.
- The dialog with the switch was not drawn, so its look is the implementer's choice.

Flow records the link in LUML as lineage. When a re-run is uploaded and the experiment it
was started from is in the same orbit, Flow passes that artifact as a lineage input of the
re-run, as it does today for an experiment and its models. When that experiment went only
inside a model, the lineage input is the model's artifact. Uploading an experiment whose
re-runs are already in the orbit adds the lineage to them and uploads none of them.
Lineage does not cross orbits.

## Checkpoints in the LUML app

The LUML app shows the checkpoint marks and the list with paths as text. It has no "File
not found" state, no links to re-runs and no "Re-run from this checkpoint" action. A
re-run shows the line with the first experiment's name. The name links to the first
experiment's artifact when the re-run has it as a lineage input; the app matches it by the
first experiment's ID. When that artifact was deleted, the name is plain text followed by
"(deleted)". When the first experiment was never uploaded to the orbit, the name is plain
text. Paths are shown as they were logged, to everyone who can open the experiment.

## Cell output

- A media or distribution block of a cell keeps a reference to the experiment and the
  logged name. The panel reads the tracker. Line chart blocks stay the copies they are
  today.
- The panel can read every logged step and shows data while the cell is still running.

## Weights of a saved model

- `save_torch` computes the summary while it packages the model and stores it inside the
  `.luml` file, for both of its formats. Flow and the LUML app read only the summary. They
  do not load the model and do not need PyTorch. Reading the weights from the packaged
  model itself was rejected: it means running the code inside the file.
- A layer is one named tensor of parameters, such as `decoder.proj.weight`. The summary
  keeps for each layer its shape, number of parameters, mean, standard deviation, value
  range and counts per bin. It holds no weight values.
- The Weights section shows one row per layer with shape, parameter count, mean, standard
  deviation and a small histogram. Clicking a layer opens its histogram.
- A model without the summary has no Weights section. That is every model of another
  framework and every PyTorch model saved by an earlier SDK.
- In Flow the section sits above the manifest. In the LUML app it sits at the top of the
  Experiment snapshot tab and looks as it does in Flow. The tab is enabled for a model
  that has the summary, also when it carries no experiment.
- The `file-inspect` tool of Flow's MCP server returns the summary, and the graph when the
  call asks for it. Without that it returns the graph's number of nodes and edges.
- Flow's file viewer, the `file-inspect` tool and the LUML app find the two entries by tag
  in the model's metadata, the way the reference profile is found. This reading is new in
  all three.
- LUML's backend gets one addition: a flag on an artifact that says its model carries a
  weights summary, worked out from the file index the way `has_experiment_snapshot` is.
  The app uses it to enable the tab. No table is added.

- `save_torch` also captures the model graph, for both of its formats. Capturing is best
  effort: when it fails, the model is saved without a graph and without an error. How the
  graph is captured is the implementer's choice. Its level of detail is fixed under
  Storage, so the two formats never give different graphs for one model.
- The Weights section has a "Layers / Graph" switch, in Flow and in the LUML app. Graph
  shows the model graph on a read-only canvas, top to bottom, that pans and zooms. A click
  on a layer's node shows that layer's rows under the graph, in the same table.
- The graph opens folded: only the model's top-level modules show, one node each, and the
  edges between folded nodes are merged. Opening a node shows its children in place,
  inside a frame with the module's name. Every frame has the same fill at any depth, so
  deep nesting does not get darker; the borders show the nesting. A module that holds
  weights of its own shows their rows when its node or frame is picked.
- Children of one module whose names differ only by a number, such as `layers.0` to
  `layers.11`, show as one stack, "layers × 12", that opens to the list. A stack inside
  another module carries its full module name, as layers do: "encoder.layers × 6".
- Only the nodes that show are laid out, so the canvas stays small for a model of any
  size. Search by layer name opens the path to the match and centers it. When several
  layers match, "1 of 6" and two arrows next to the field go from match to match. When
  none does, "No layers match" stands there and the graph stays as it was.
- A click on a folded node shows the rows of every layer under it. The pointer on an edge
  shows the shape of the tensor that passes along it, such as "1 × 128 × 256", as a
  tooltip. An edge without a known shape shows nothing.
- "Expand all" is disabled when it would show more than 300 nodes. The canvas draws only
  the nodes in view.
- `SPEC-assets/ModelWeights/` shows these states: the folded graph, a folded module
  picked, a module opened with a stack, the tooltip of an edge, the search with one match,
  several and none, and a model too large for "Expand all". The canvas has no zoom
  buttons, as no canvas in the app has them.
- A model with a summary and no graph keeps the switch and the table of layers. Graph then
  shows the text "No graph for this model".

## Agents

Flow's MCP server gets read-only tools for an experiment: its metrics and their values,
media, distributions, checkpoints and system metrics. A media item is returned as the
location of its file. Agents do not read or change the layout. The Flow skill for agents
describes the tools.

# Scenarios

- Training failed near step 800 and a checkpoint exists at step 750. The person copies the
  code from that checkpoint's row, and their script calls `resume_from` for step 750 and
  logs selected layers at every step up to 800. Flow shows a new experiment that reads
  "Re-run of <first experiment> from its checkpoint at step 750". The first experiment is
  unchanged and lists the re-run under its checkpoint at step 750.
- The slider stands on step 400 and an item was last logged at step 300: its tile reads
  "Not logged at step 400" and the grid shows a dash, rather than the previous image.
- The X axis is set to "Time from start" and a metric has no timestamps: its card reads
  "No time was logged for this metric. Switch the X axis to Step to see it."
- A checkpoint's local file was removed: Flow's list reads "File not found" and its charts
  have no mark for that checkpoint.
- A long run shows every 20th logged step and has NaN at a step in between: the heatmap
  still marks that step and the person can go to it. A step in between with values outside
  the cut axis has no mark, and the line under the scale counts its values.
- In the LUML app a person switches a chart to a log scale: the chart changes and stays on
  the log scale after a reload in that browser. They unpin a panel there: it stays
  unpinned in that browser, and a colleague still sees it pinned.
- "Export CSV" of an evals table with an image column writes "media content" in each cell
  of that column.
- The experiment a cell logged to is deleted: its media and distribution blocks read "Not
  available: the experiment this was logged to was deleted."
- An experiment recorded with SDK 0.6 is opened in the new Flow: its charts sit in
  sections, "Time from start" works, and its file on disk is not changed.
- An experiment with media and distributions is opened in a Flow of the previous version:
  it shows the line charts as before and no error.
- A re-run from the checkpoint at step 750 logs its loss without a step: the first point
  is at step 751. Its loss chart shows steps 0 to 750 copied from the first experiment,
  the mark at step 750 and its own points after it.
- An experiment with 2 re-runs is deleted in Flow: the confirmation names the 2 re-runs.
  Afterwards each reads "Re-run of tts-ft-v2 from its checkpoint at step 750" with the
  name as plain text and the tooltip "This experiment is not in this tracker".
- C is a re-run of B, B is a re-run of A, and none is in the orbit. C is uploaded with the
  automatic upload and the switch turned on: the dialog lists A, B and C with their sizes,
  A and B go first with their models, and in the LUML app C's line links to B.
- The first experiment's artifact is deleted in LUML: the re-run reads "Re-run of
  tts-ft-v2 (deleted) from its checkpoint at step 750".
- In the LUML app a person hides three panels and sends "Copy link to this view" to a
  colleague: the colleague sees the three panels hidden through the link, and their own
  view of the experiment is as it was.
- A model with 12 identical blocks is opened in Graph: it shows the encoder, "layers × 12"
  and the head. A search for `layers.7.attn` opens the stack and centers that node.
- A group pins `train/loss`. One of its experiments has its own layout with `val/loss`
  pinned instead: its page shows `val/loss` on top, and a comparison of it with another
  experiment of the group shows `train/loss` on top.
- A re-run from the checkpoint at step 750 logs up to step 800: its train/loss chart has a
  tint from step 0 to 750 and a line at 750, and the tooltip names the first experiment. A
  re-run started with `copy_history=False` has no tint and no line.
- A person chooses "Show automatic order" on an experiment with five pinned panels: the
  panels come in automatic order and the button reads "Layout · automatic". After a reload
  the five panels are pinned again.
- In the LUML app a collection holds experiments of the groups tts and asr. A person hides
  a panel while comparing two tts experiments: it is hidden in a comparison of two other
  tts experiments, and not in a comparison of two asr experiments or of one of each.
- The browser already keeps 100 layouts and the person pins a panel in a new one: the pin
  is saved, and a message names the layout that was cleared to make room.
- An experiment logged through the SDK without Flow is uploaded and compared with another
  of its group: the comparison keeps the person's changes at the group level.

# Tasks

- [x] Replace the metric chart grid with sectioned panels
  Group layouts and an experiment's own layout work in Flow and travel with exported and
  uploaded experiments. Both apps allow layout changes only where the Design table says
  so, and remember browser view settings. Automatic order works as a temporary view. The
  browser's storage keeps to its limits and says what it cleared. The LUML app keeps a
  person's layout changes in the browser and copies a link to the current view.
- [x] Add smoothing, time axis, log scale, combined metrics and export to line charts
  Chart settings persist with the group layout or browser view as specified, including
  copied layouts in exported experiments.
- [x] Log images, audio and video per step and show them in media panels
  SDK logging feeds all three views, linked sliders and image previews in experiments and
  comparisons, through both Flow and exported experiments.
- [x] Log distributions and show them as heatmaps
  Both SDK calls feed heatmaps, step histograms and exports; steps with NaN or infinite
  values stay marked in long runs.
- [x] Collect system metrics and draw them over time
- [x] Update panels during a run and warn about heavy logging
  Live updates recover after interrupted heartbeats. Heavy logging warnings appear in Flow
  and the SDK; finished runs show logged size.
- [x] Log checkpoints and re-runs and mark them on charts
  The SDK saves, logs, lists and loads checkpoints. They feed chart marks and the
  checkpoint list. The list offers the code for a re-run, and a re-run started with it is
  linked to its first experiment. The link travels with exported experiments. A re-run
  starts with a copy of the first experiment's metrics and distributions up to the
  checkpoint, and its steps continue from there. Its charts mark the copied range.
  Deleting the first experiment keeps its re-runs.
- [x] Upload a re-run to LUML with the experiments it was re-run from
  The upload dialog and the TUI publish screen offer the chain and its size. Flow records
  lineage between a re-run and the experiment it came from. The LUML app links a re-run to
  that experiment and marks a deleted one.
- [x] Show media in eval samples
  SDK logging feeds media in eval tables and dialogs, with the specified CSV output.
- [x] Show media and distribution panels in cell output
- [x] Add a weights summary to saved PyTorch models and show it
  Both packaging formats feed previews in Flow and the LUML app and MCP file inspection.
  LUML's backend flags a model that carries a summary.
- [x] Add a model graph to saved PyTorch models and show it
  Both packaging formats feed the graph in the Weights section in Flow and the LUML app
  and MCP file inspection; a model whose graph can't be captured still saves. Large graphs
  open folded by module, with stacks, search and a limit on "Expand all".
- [x] Add MCP tools for reading experiment data
  Read-only tools expose panel data and the Flow agent skill documents their use.
- [x] Remove the design assets
  Delete the `SPEC-assets/` folder once every other task is done. It is a reference for the
  look only, and no code imports from it.
