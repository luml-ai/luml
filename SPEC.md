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
- An experiment with hundreds of metrics is a flat list of pages. Nothing groups the charts
  and nothing lets the person put the important ones first.
- A chart can't be taken out of Flow for a paper or a report.

## Solution

The chart grid becomes a set of panels. A panel is a line chart, a media panel or a
distribution panel. The SDK learns to log what the new panels show, and the same panels
appear wherever the chart grid is today and in a cell's output.

The SDK adds media logging, distributions of weights, gradients and activations,
checkpoints and automatic system metrics. A checkpoint is a reference to a file. The SDK
can save that file or take one the person's code wrote. Eval inputs, outputs and
references can contain media. Saved PyTorch models carry a weights summary.

After a training failure, the person re-runs a short range from a checkpoint in their own
code, with more detailed distribution logging. One SDK call starts the re-run, and Flow
shows the code for it next to each checkpoint. The re-run is a new experiment linked to
the first. The original experiment stays intact so the two runs can be compared. Sparse
logging serves the full run; dense logging serves the range being investigated.

The Metrics tab supports grouped and searchable panels, layout customization, media views
across training steps, and distribution heatmaps with step histograms. Line charts gain
smoothing, a time axis, log scales, combined metrics and export. Checkpoints and their
re-runs are visible alongside training metrics. Live panels update during training, and
heavy logging produces a size warning in both the UI and SDK.

The same panels serve experiment comparisons and uploaded experiments. Media appears in
eval tables and dialogs. Notebook outputs show live media and distribution panels. Saved
model previews in Flow and the LUML app show layer weight summaries. Flow's MCP tools let
agents read the experiment data and saved weight summaries.

Everything works in free Flow: local, offline, without an account.

Not in this version: dragging panels, free resizing, a free canvas, and export of media
panels. Flow does not run a re-run itself; it only shows the code for it.

# Design

## Design assets

`SPEC-assets/` holds the approved screens as Vue prototypes with sample data. They fix the
look, the states and the wording. They do not fix structure or logic, and their charts are
static stand-ins. Each `*.stories.ts` file lists the states that were drawn.

| Directory | Shows |
|---|---|
| `SPEC-assets/ExperimentPanels/` | Sections, toolbar, panel card and its menu, line chart, media panel, distribution panel, image preview, checkpoint list |
| `SPEC-assets/ExperimentDetailsPage/` | Metrics and Evals tabs: running state, warning, size line, re-run line, empty state |
| `SPEC-assets/ExperimentsComparison/` | Panels for several experiments |
| `SPEC-assets/EvalsDatasetsList/` | Evals table with media cells |
| `SPEC-assets/TracesDialog/` | Eval sample dialog with media fields |
| `SPEC-assets/CellOutputTabContent/` | Media and distribution blocks in a cell's output |
| `SPEC-assets/ModelWeights/` | Table of layers with the open layer's histogram |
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
- `get_checkpoints` returns the checkpoints of an experiment: step, path, size, time and
  whether a local file is there. `load_checkpoint` takes an experiment and a step and
  returns what `save_checkpoint` saved. A file logged with `log_checkpoint` is loaded by
  the person's code from its path.
- System metrics are logged under the `system/` prefix. Collection starts with the
  experiment and can be turned off when the tracker is created. A machine without a GPU,
  or without the library that reads it, gets CPU and memory only and no error.
- While an experiment is active the SDK regularly records that it is alive.

## Storage

- Everything a panel shows lives in the experiment's own store, so it travels with an
  uploaded experiment: media, distributions, checkpoints, system metrics, the re-run
  record and the time of metric values. The data that long runs are drawn from gets a
  time too.
- Media files, of panels and of eval samples, are kept in the experiment's folder apart
  from attachments. The Attachments tab does not list them.
- An eval sample holds media only when it was logged as media through the SDK. A string
  that looks like a file path stays text.
- The layout is kept per experiment group in the tracker. It holds what was pinned, hidden
  and made wide, each chart's log scale, and the metrics added to a chart. Exporting or
  uploading an experiment copies the layout of its group into the experiment.
- Folded sections, the view of a media panel, picked items, smoothing and the X axis are
  remembered in the browser, per group, in both apps. They are not sent to the tracker.

## Panels

- The panels replace `DynamicMetrics` in the shared experiments package. The old grid does
  not stay next to them.
- Heatmaps and histograms are drawn with Plotly, as the line charts are. No second chart
  library is added.
- Images, audio and video are drawn by the preview components of the attachments package.
- Every kind of data is read both ways: from Flow's API, and in the browser from an
  uploaded or exported experiment. Each task that adds a kind of data covers both.
- An experiment recorded by an earlier SDK opens as before, with its line charts in
  sections.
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
  steps than columns fit, evenly spaced ones are shown and zooming in shows the rest.
  A step with NaN or infinite values keeps its mark when its column is not shown, and
  the person can go to that step from the mark. Values outside the cut axis are marked
  only on the columns shown. The line under the scale that says how many values lie
  outside counts every logged step.
- Smoothing and the X axis (step or time from the start of the run) are shared settings
  for line charts. System metrics always use time. Each chart supports a log scale and
  additional metrics. Line charts and distributions export as PNG, SVG and CSV.
- Panels can be pinned to the top, hidden or made full width. Reset restores automatic
  order and clears log scales and added metrics after confirmation. Search includes
  hidden matches in a "Hidden" section with "Show".
- Checkpoints have marks on line charts and a list with step, size, time, path and re-runs.
  A re-run shows its parent experiment and checkpoint step.
- While a run is going, the panels update without the refresh button. The button stays.
- An active experiment that has not recorded that it is alive for some time is shown as
  not responding: no "Running" tag, no warning, and panel updates pause. Its status in
  the tracker is not changed. Liveness checks continue; a fresh heartbeat automatically
  restores live updates and the running state.
- Heavy logging shows a warning with the estimated growth rate, without stopping logging.
  The SDK prints the same estimate once per run when the rate first crosses the warning
  threshold. After the run finishes, the warning becomes a plain line showing logged size.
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
| Experiment in Flow | Its group's | Yes |
| Comparison in Flow, one group | That group's | Yes |
| Comparison in Flow, several groups | Automatic order | No |
| Cell's output | Order of logging | No |
| Experiment opened from a `.luml` file in Flow | The copy inside the experiment | No |
| Experiment in the LUML app | The copy inside the experiment | No |
| Comparison in the LUML app | Automatic order | No |

## Re-running from a checkpoint

One SDK call, `resume_from`, starts a re-run. It takes the first experiment and a step,
starts a new experiment linked to them and returns what `save_checkpoint` saved. Without a
step it takes the last checkpoint. For a file logged with `log_checkpoint` it returns the
path, and the person's code loads the file. The training loop stays the person's code:

```python
state = tracker.resume_from("tts-ft-v2", step=750)
model.load_state_dict(state["model"])
```

Flow does not launch training. Each row of the checkpoint list in Flow has a "Re-run from
this checkpoint" action. It opens a dialog with the code for that checkpoint, with the
experiment and the step filled in, and a copy button. A checkpoint whose file is not found
has no such action. The dialog was not drawn, so its look is the implementer's choice.

The new experiment has its own ID and records the first experiment's ID, its name and the
checkpoint's step. The first experiment's data is not changed, and the two can be
compared. Naming a step that has no checkpoint in the first experiment is an error.

## Checkpoints in the LUML app

The LUML app shows the checkpoint marks and the list with paths as text. It has no "File
not found" state, no links to re-runs and no "Re-run from this checkpoint" action. A
re-run shows the line with the first experiment's name, without a link.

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
- The `file-inspect` tool of Flow's MCP server returns the summary too.

## Agents

Flow's MCP server gets read-only tools for an experiment: its metrics and their values,
media, distributions, checkpoints and system metrics. A media item is returned as the
location of its file. Agents do not read or change the layout. The Flow skill for agents
describes the tools.

# Scenarios

- Training failed near step 800 and a checkpoint exists at step 750. The person copies
  the code from that checkpoint's row, and their script calls `resume_from` for step 750
  and logs selected layers at every step up to 800. Flow shows a new experiment that reads
  "Re-run of <first experiment> from its checkpoint at step 750". The first experiment is
  unchanged and lists the re-run under its checkpoint at step 750.
- The slider stands on step 400 and an item was last logged at step 300: its tile reads
  "Not logged at step 400" and the grid shows a dash, rather than the previous image.
- The X axis is set to "Time from start" and a metric has no timestamps: its card reads
  "No time was logged for this metric. Switch the X axis to Step to see it."
- A checkpoint's local file was removed: Flow's list reads "File not found" and its
  charts have no mark for that checkpoint.
- A long run shows every 20th logged step and has NaN at a step in between: the heatmap
  still marks that step and the person can go to it. A step in between with values outside
  the cut axis has no mark, and the line under the scale counts its values.
- In the LUML app a person switches a chart to a log scale: the chart changes and stays
  on the log scale after a reload in that browser. Pinned panels there still have no
  "Unpin".
- "Export CSV" of an evals table with an image column writes "media content" in each
  cell of that column.
- The experiment a cell logged to is deleted: its media and distribution blocks read
  "Not available: the experiment this was logged to was deleted."

# Tasks

- [ ] Replace the metric chart grid with sectioned panels
  Group layouts work in Flow and travel with exported and uploaded experiments. Both
  apps allow layout changes only where the Design table says so, and remember browser
  view settings.
- [ ] Add smoothing, time axis, log scale, combined metrics and export to line charts
  Chart settings persist with the group layout or browser view as specified, including
  copied layouts in exported experiments.
- [ ] Log images, audio and video per step and show them in media panels
  SDK logging feeds all three views, linked sliders and image previews in experiments
  and comparisons, through both Flow and exported experiments.
- [ ] Log distributions and show them as heatmaps
  Both SDK calls feed heatmaps, step histograms and exports; steps with NaN or infinite
  values stay marked in long runs.
- [ ] Collect system metrics and draw them over time
- [ ] Update panels during a run and warn about heavy logging
  Live updates recover after interrupted heartbeats. Heavy logging warnings appear in
  Flow and the SDK; finished runs show logged size.
- [ ] Log checkpoints and re-runs and mark them on charts
  The SDK saves, logs, lists and loads checkpoints. They feed chart marks and the
  checkpoint list. The list offers the code for a re-run, and a re-run started with it is
  linked to its first experiment. The link travels with exported experiments.
- [ ] Show media in eval samples
  SDK logging feeds media in eval tables and dialogs, with the specified CSV output.
- [ ] Show media and distribution panels in cell output
- [ ] Add a weights summary to saved PyTorch models and show it
  Both packaging formats feed previews in Flow and the LUML app and MCP file inspection.
- [ ] Add MCP tools for reading experiment data
  Read-only tools expose panel data and the Flow agent skill documents their use.
