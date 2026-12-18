# Proposals

## How it works today

The experiment tracker in the SDK records numbers per step, parameters, files, traces and
eval samples. A file is an attachment of the whole experiment and has no step.

Flow shows an experiment on five tabs. The Metrics tab is a grid of line charts, two per
row, 50 per page, with a name filter. A chart is drawn over steps and can be zoomed and
maximized. A run that is still going is refreshed by a button. The Evals tab is a table of
eval samples whose cells are text. The comparison page shows the same chart grid and evals
table for several experiments. The chart grid, the evals table and the eval sample dialog
come from one shared package, which the LUML app also uses for uploaded experiments.

A notebook cell that logs an experiment shows a preview in its output. The preview is a
copy of at most 64 KB made when the cell finishes.

The SDK saves a PyTorch model as a `.luml` file. Flow's file viewer previews a `.luml`
model as its manifest and its list of files. In the LUML app a model's page has an
Experiment snapshot tab, which is disabled when the model carries no experiment.

An agent reads an experiment by writing code against the tracker. Flow's MCP server has no
tool for it.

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

Logging, in the SDK:

- Images, audio and video, each with a name and a step.
- Distributions of weights, gradients and activations, per layer and per step. One call
  logs every layer of a model or only the layers the person names. By default it logs once
  every N steps, and the person can change N.
- A checkpoint of the model: where the file lies and which step it belongs to. Flow keeps
  the reference and never copies, removes or creates the file.
- A new experiment can be started as a re-run of another experiment from one of its
  checkpoints.
- System metrics of a run, such as GPU and memory use. The SDK collects them by itself
  while the experiment is going, unless the person turns that off.
- Images, audio and video as the input, output or reference of an eval sample.
- A summary of the weights of each layer, added to a PyTorch model when it is saved as
  `.luml`.

Panels on the Metrics tab:

- Panels are grouped into foldable sections by the prefix of their name. A section loads
  its panels when it is unfolded, 50 at a time. A search filters panels by name.
- A media panel has three views: every item at one step with a step slider, a grid of
  steps by items, and two to four picked items side by side. Step sliders of panels shown
  together move together. A click on an image opens it large, with a download.
- A distribution panel is a heatmap with one column per logged step. A click on a step
  shows that step's histogram. The value axis is cut to the main mass of the values and
  can be switched to the full range. Steps with NaN or infinite values are marked.
- Line charts get smoothing and a choice of X axis, step or time from the start of the
  run, set once for all charts. Each chart can be switched to a logarithmic scale, can take
  more metrics onto itself, and can be exported as PNG, SVG and CSV. Distributions have the
  same export.
- A panel can be pinned to the top, made full width or hidden, and the layout can be reset
  to the automatic order. The layout is kept per experiment group.
- System metrics are a section of line charts drawn over time.
- Steps that have a checkpoint are marked on the line charts. A list shows each checkpoint
  with its step, size, time, path and the re-runs started from it. A re-run names the
  experiment and the step it continues from.
- While a run is going, the panels fill up as steps arrive. If the run logs so much that
  the experiment will become very heavy, the page shows a warning with an estimate, and the
  SDK prints the same estimate in the terminal. Nothing stops the logging.

Other places:

- The comparison page shows the same panels for several experiments.
- The evals table and the eval sample dialog show media in input, output and reference
  cells.
- A cell's output shows media and distribution panels. It reads them from the tracker, so
  it has every step and updates during the run.
- A saved model gets a Weights section: one row per layer with its shape, number of
  parameters, mean, standard deviation and a small histogram. A click on a layer opens its
  histogram. The section is in the `.luml` model preview of Flow's file viewer and on the
  Experiment snapshot tab of a model in the LUML app.
- The LUML app uses the shared package, so uploaded experiments get the same panels. The
  group's layout travels with an uploaded experiment. The LUML app shows it and does not
  let the person change it.
- Flow's MCP server gets tools with which an agent reads everything the panels show:
  metrics, media, distributions, checkpoints and system metrics. An agent does not read or
  change the layout.

Everything works in free Flow: local, offline, without an account.

Not in this version: dragging panels, free resizing, a free canvas, and export of media
panels.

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

Not drawn, so the implementer decides the look: narrow screens, the maximized panel, the
tag of a run that stopped responding, the Weights section in the LUML app.

## Logging

- New tracker calls: `log_image`, `log_audio`, `log_video`, `log_distribution`,
  `log_distributions` and `log_checkpoint`. Each takes a name and a step the way
  `log_dynamic` does.
- A media name can hold several items at one step, each with its own item name. The panel
  shows them side by side.
- `log_distribution` takes any array of numbers. `log_distributions` takes a PyTorch or
  Keras model and logs the weights and gradients of every layer, or of the layers named.
  Activations are logged with `log_distribution`. Neither framework becomes a dependency
  of the SDK.
- `log_distributions` skips steps by itself: it logs once every N steps unless the person
  sets another N. The default N and the number of bins are the implementer's choice.
  There is no limit on steps or layers.
- A logged distribution keeps its own value range and its counts per bin. NaN and infinite
  values are counted apart from the bins.
- `log_checkpoint` records the path as given, the step, the file's size and the time. The
  path can be a local path or an address in a bucket. Flow checks whether the file exists
  only for a local path, and never looks inside it.
- A re-run is started with `start_experiment`, naming the first experiment and the
  checkpoint's step. The re-run keeps the first experiment's id, name and that step.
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
  order their first name was logged.
- A heatmap has one column per logged step. Nothing is summed. When there are more logged
  steps than columns fit, evenly spaced ones are shown and zooming in shows the rest.
- Smoothing and the X axis are one setting for all line charts. The log scale is per chart.
- While a run is going, the panels update without the refresh button. The button stays.
- An active experiment that has not recorded that it is alive for some time is shown as
  not responding: no "Running" tag, no warning, no updates. Its status in the tracker is
  not changed.
- What counts as logging too much is the implementer's choice. The SDK prints its estimate
  once per run, when the rate first crosses that line.
- The docs get a page section on logging media, distributions and checkpoints, and one on
  logging less. "How to log them" and "How to log less" link to them.

## Where the layout can be changed

| Place | Layout used | Pin, hide, full width, reset |
|---|---|---|
| Experiment in Flow | Its group's | Yes |
| Comparison in Flow, one group | That group's | Yes |
| Comparison in Flow, several groups | Automatic order | No |
| Cell's output | Order of logging | No |
| Experiment opened from a `.luml` file in Flow | The copy inside the experiment | No |
| Experiment in the LUML app | The copy inside the experiment | No |
| Comparison in the LUML app | Automatic order | No |

## Checkpoints in the LUML app

The LUML app shows the checkpoint marks and the list with paths as text. It has no "File
not found" state and no links to re-runs. A re-run shows the line with the first
experiment's name, without a link.

## Cell output

- A media or distribution block of a cell keeps a reference to the experiment and the
  logged name. The panel reads the tracker. Line chart blocks stay the copies they are
  today.
- The panel shows data while the cell is still running.

## Weights of a saved model

- `save_torch` computes the summary while it packages the model and stores it inside the
  `.luml` file, for both of its formats. Flow and the LUML app read only the summary. They
  do not load the model and do not need PyTorch. Reading the weights from the packaged
  model itself was rejected: it means running the code inside the file.
- A layer is one named tensor of parameters, such as `decoder.proj.weight`. The summary
  keeps for each layer its shape, number of parameters, mean, standard deviation, value
  range and counts per bin. It holds no weight values.
- A model without the summary has no Weights section. That is every model of another
  framework and every PyTorch model saved by an earlier SDK.
- In Flow the section sits above the manifest. In the LUML app it sits at the top of the
  Experiment snapshot tab and looks as it does in Flow. The tab is enabled for a model
  that has the summary, also when it carries no experiment.
- The `file-inspect` tool of Flow's MCP server returns the summary too.

## Agents

Flow's MCP server gets read-only tools for an experiment: its metrics and their values,
media, distributions, checkpoints and system metrics. A media item is returned as the
location of its file. The Flow skill for agents describes the tools.

# Scenarios

- The slider stands on step 400 and an item was last logged at step 300: its tile is empty
  and reads "Not logged at step 400". The grid shows a dash. The image from step 300 is not
  shown.
- The X axis is set to Step: the charts of the `system` section are still drawn over time.
- The X axis is set to "Time from start" and a metric has no time for its values: its card
  reads "No time was logged for this metric. Switch the X axis to Step to see it."
- A metric named `loss`, without a `/`, goes to the "No prefix" section.
- A person logs `pinned/loss`: it gets its own `pinned` section, drawn like any logged
  prefix and apart from Flow's own "Pinned" section.
- The search matches a hidden panel: it is listed in a "Hidden" section with "Show".
- "Reset layout" asks first, then also clears every log scale and every added metric.
- A checkpoint's local file was removed: the list reads "File not found" for it and the
  charts have no mark at its step.
- Experiments of two groups are compared: the panels come in the automatic order, whatever
  the layouts of the two groups are.
- A distribution has NaN values at a step: the step is marked in the heatmap and its NaN
  values are in no histogram.
- A run logs heavily and then finishes: the warning goes away and the page shows the size
  as a plain line, such as "27 GB logged".
- A training process is killed while its experiment is active: after a while the page
  shows no "Running" tag and no warning for it.
- "Export CSV" of an evals table with an image column writes the text "media content" in
  each cell of that column.
- The experiment a cell logged to is deleted: the cell's media and distribution blocks
  read "Not available: the experiment this was logged to was deleted."
- A PyTorch model saved before this version is opened in the file viewer: the preview has
  no Weights section and looks as it does today. The same holds for an XGBoost model.
- A PyTorch model with the summary and no experiment is uploaded: its Experiment snapshot
  tab in the LUML app is enabled and shows only the Weights section.
- An experiment is uploaded with two panels pinned in its group: the LUML app shows them in
  the "Pinned" section, and their menus have no "Unpin".

# Tasks

- [ ] Replace the metric chart grid with sectioned panels
  Line charts sit in foldable sections with search, load 50 at a time, and can be pinned,
  hidden, made full width and reset. The layout is kept per group in the tracker and the
  view state in the browser. Look: `SPEC-assets/ExperimentPanels/`,
  `SPEC-assets/ExperimentDetailsPage/`, `SPEC-assets/ExperimentsComparison/`.
- [ ] Add smoothing, time axis, log scale, combined metrics and export to line charts
  Look: `SPEC-assets/ExperimentPanels/PanelChart.vue`, `PanelCard.vue`,
  `ExperimentPanels.vue`.
- [ ] Log images, audio and video per step and show them in media panels
  From the SDK call to the three views, the linked sliders and the image preview, for one
  experiment and in a comparison. Look: `SPEC-assets/ExperimentPanels/MediaPanelBody.vue`,
  `MediaPreviewDialog.vue`.
- [ ] Log distributions and show them as heatmaps
  From both SDK calls to the heatmap, the step histogram, the cut axis, the NaN marks and
  the export. Look: `SPEC-assets/ExperimentPanels/DistributionPanelBody.vue`.
- [ ] Collect system metrics and draw them over time
- [ ] Update panels during a run and warn about heavy logging
  The SDK records that a run is alive. The page updates by itself, shows "Running" or the
  not responding state, the warning and the size line, and the SDK prints the estimate.
  Look: `SPEC-assets/ExperimentDetailsPage/`.
- [ ] Log checkpoints and re-runs and mark them on charts
  Look: `SPEC-assets/ExperimentPanels/ExperimentPanels.vue`, `PanelChart.vue`,
  `SPEC-assets/ExperimentDetailsPage/`.
- [ ] Show media in eval samples
  From logging to the evals table, the eval sample dialog and the CSV export. Look:
  `SPEC-assets/EvalsDatasetsList/`, `SPEC-assets/TracesDialog/`.
- [ ] Show media and distribution panels in cell output
  Look: `SPEC-assets/CellOutputTabContent/`.
- [ ] Carry the group layout into exported experiments
  The LUML app and an experiment opened from a `.luml` file show the layout without the
  controls that change it.
- [ ] Add a weights summary to saved PyTorch models and show it
  From `save_torch` to the Weights section in Flow's file viewer and in the LUML app. Look:
  `SPEC-assets/ModelWeights/`, `SPEC-assets/LumlPackagePreview/`.
- [ ] Add MCP tools for reading experiment data
