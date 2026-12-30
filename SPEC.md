# Proposals

A Flow page shows the cells of a lane in one of two views. The notebook view is a vertical
list of cards, one per cell. The canvas view draws the same cells as cards on a graph, with
a connection wherever one cell uses the output of another. A card has a header with the ⋮
menu, the code, the outputs, the logs and a state row that says whether the cell is up to
date. The code is read-only until the person presses Edit, and is saved with Save. Expand in
the ⋮ menu opens the expanded cell, a narrow panel on the right.

## Problems

- The notebook view reads as a stack of separate cards. Run sits in the state row at the
  bottom of a card and the other cell actions sit in the ⋮ menu. A person who comes from
  Jupyter expects one document with Run next to the code.
- Editing takes three steps: Edit, Save, then Run.
- The canvas draws every connection at once, as right-angled steps from top to bottom. A
  graph of more than a few cells is hard to follow.
- A canvas card has a fixed size, so a table or a chart shows only a small part of itself.
- The expanded cell is 462px wide and stacks every panel in one long column.
- Markdown keeps light colours in the dark theme. Chart hover labels and the experiments
  table look different from the rest of the product.

## Solution

The notebook view becomes one document with Run beside each cell's code and a toolbar with
the actions for the selected cell. The canvas shows only the connections the person asks
for, lays the graph out from left to right and lets a card be resized. Nothing a person can
do today is removed, except saving code without running it.

Capabilities:

- Code that is always editable, with Run and Copy code beside it. Run saves unsaved code and
  then runs the cell. Unsaved code is marked and can be discarded.
- A question before a lane run when cells have unsaved code: save it first, or run the saved
  code.
- The notebook view as one sheet, with the cell's state in the left margin and the output
  and logs inline.
- A toolbar in the notebook view: New cell, Run, Run all, Duplicate, Copy code, Delete,
  Go to Canvas.
- Page panels that sit flush against the edges. In the canvas view the canvas fills the page
  and the panels float over it.
- A canvas that shows the chain of the selected cell, with a switch to show all connections,
  curved connections, a left-to-right layout and new view controls.
- Canvas cards sized to their content, resizable by a corner. A table in a resized card
  shows more rows.
- Table outputs with six visible rows of equal height.
- An expanded cell that takes half the screen and has the card's tabs.
- Markdown that follows the light and dark theme.
- New hover labels on charts.
- Underlined experiment names in the experiments table.
- A code editor that retries when it fails to load.

# Design

## Design assets

`SPEC-assets/` holds the design screens as Vue prototypes with sample data, taken from a
separate design app. Their imports do not resolve in this repository. They fix how each part
looks: layout, spacing, colours, labels, icons and tooltips. Structure and logic follow this
repository. The stories next to each prototype list the states that were drawn.

| Folder | Shows |
| --- | --- |
| `SPEC-assets/WorkspaceFlowPage/` | Flush panels, the joined sidebar, the canvas view with floating panels |
| `SPEC-assets/NotebookToolbar/` | The toolbar in the notebook view and in the canvas view, with and without a selected cell |
| `SPEC-assets/NotebookBaseView/` | The notebook view as one sheet: margin, header, code cell, note cell, state row |
| `SPEC-assets/NotebookRunnableCode/` | Code with Run beside it, marked changed lines, the "Unsaved changes" row |
| `SPEC-assets/CellTable/` | A table output, also filling a card that was made taller |
| `SPEC-assets/NotebookCanvasView/` | Connections, layout and the view controls |
| `SPEC-assets/NotebookCellNode/` | The canvas card: sizes, header, resize corner, unsaved code |
| `SPEC-assets/ExpandedCell/` | The half-screen expanded cell |
| `SPEC-assets/ChartHover/` | Both chart hover labels. The chart under them is a sketch |
| `SPEC-assets/ExperimentTable/` | The underlined experiment name |

Two things are not drawn: the notebook view's ⋮ menu, whose items are listed under Toolbar,
and the Copy code button of the code block.

## Code and Run

One code block is used in the notebook view, in the Code tab of a canvas card and in the
Code tab of the expanded cell. Run sits at its top left and stays in view while a long cell
scrolls. In the notebook view Run moves into the cell's left margin, so the code keeps the
full width. While the cell runs, Run spins and is disabled.

The code is always highlighted and always editable. There is no Edit, Save or Cancel button.
Code that was changed and not saved is the cell's draft.

- The changed lines get a mark in the warning colour next to their line numbers.
- "Unsaved changes · Discard" takes the place of the cell's state row. In the notebook view
  it sits right under the code. On a canvas card it shows on every tab and has a Run button.
- Every Run button of a cell with a draft saves the code and then runs the cell, including
  Run in the toolbar. Its tooltip reads "Save and run", and it shows without a hover.
- Discard shows today's "Discard unsaved changes?" confirmation, then drops the draft.
- Saving without a run does not exist.
- While the cell runs or an agent works on it, the code is read-only. A draft made before
  that stays.

The code block has a Copy code icon button. It copies the code as text, and copies the draft
when the cell has one.

When the code editor fails to load, the load is retried a few times before the code falls
back to plain text.

## Drafts

A cell has one draft. It lives in the page's memory and is not stored. It is the same in the
notebook view, the canvas card and the expanded cell. Switching between them never asks
anything and never drops it.

- Going to another lane, step or flow, or leaving the page, shows today's "Discard unsaved
  changes?" confirmation. Confirming drops every draft. Closing or reloading the tab shows
  the browser's own warning.
- A draft follows its cell through a rename.
- Duplicate and Download use the saved code. The draft stays on the original cell.

## Save and run

A cell runs only after its save was confirmed. Until then the draft and its marks stay.

- A failed save shows the error and does not run the cell.
- Text typed while the save is under way is kept. After the save it is a new draft against
  the saved code, and the run uses the saved code.
- A lane that is behind its latest step asks to create a new lane, as saving does today.
  Closing that dialog saves nothing and runs nothing.
- A cell that changed during the edit shows today's conflict message. Overwriting saves and
  then runs. Keeping the other version drops the draft and does not run.

A lane run, from Run all or Rerun lane, asks first when any cell of the lane has a draft:
"N cells have unsaved changes", with Save and run all, Run saved code and Cancel.

- Save and run all saves every draft and runs the lane only when all of them were saved.
  When one save fails, hits a conflict or needs a new lane that is not created, the lane does
  not run. The drafts already saved stay saved and the others stay drafts.
- Run saved code runs the lane and leaves every draft in place.
- On a lane that is behind its latest step this question comes first. The dialog to create a
  new lane follows the answer.

## Notebook view

The cells are sections of one bordered sheet, split by full-width rules.

- The left margin holds a state dot: up to date, out of date, failed, not run. A coloured
  rule runs along a cell that is out of date, failed or selected.
- A code cell shows the code, then the output, then a "Logs" link that opens the logs below.
  One output shows under a label. Several outputs show as tabs, the primary output first.
  The output of an out-of-date cell is faded.
- A note cell shows the rendered markdown, then "Edit source", which opens its code.
- The state row shows only for a cell that is out of date, failed or not run. It has no Run
  button. The icon and label of a failed cell are red, here and on the canvas card.

## Toolbar

In the notebook view the toolbar holds, in groups split by dividers: New cell | Run, Run all
| Duplicate, Copy code, Delete | Go to Canvas. Every icon button has a tooltip.

- Run, Duplicate, Copy code and Delete act on the selected cell. With no selection they are
  disabled and the tooltip reads, for example, "Duplicate: select a cell first".
- Run all runs the lane, as Rerun lane does. Stop session stays next to it while the lane
  runs.
- Copy code does what the button in the code block does.
- Delete uses the confirmation the ⋮ menu uses today.
- Go to Canvas works without a selection. A selected cell stays selected and comes into view
  in the canvas.

In the notebook view the ⋮ menu loses Duplicate, Delete and Go to Canvas. It keeps, in this
order: Expand, Rename, Add cell downstream, then Send to agent, Open in Experiments, Upload
to LUML and Download. In the canvas view the ⋮ menu is unchanged.

In the canvas view the toolbar is two floating cards: New cell on the left, Rerun lane on
the right.

## Page layout

In the canvas view the canvas fills the whole area under the flow header. The sidebar and
the toolbar cards float over it. Empty space between them passes pointer events to the
canvas.

## Canvas

No connections show by default. Selecting a cell shows its chain: every cell it was computed
from, however far back, and every cell computed from it, however far on. Chain connections
are blue with an arrow. "Show all connections" in the view controls adds the other
connections in grey and the chain stays blue. The button shows as pressed while it is on and
its tooltip becomes "Hide all connections".

Connections are smooth curves from the right side of a card to the left side of the next.

The automatic layout runs left to right, one column per level. A column is as wide as its
widest card. The cards of a column stack by their measured heights and are centred on one
line. Columns are 120px apart and cards 48px apart.

The layout places only the cards the person has not dragged. It places them again from the
measured card sizes whenever a card grows, is resized or is added, so they do not overlap
each other. A dragged card keeps its position, as today, even when a resized card then
overlaps it. Reset layout is the way out.

The view controls are zoom, Show / Hide all connections, Reset layout and Full screen. The
hand / pointer switch and the separate full-screen button are removed. Dragging the empty
canvas always pans it. Reset layout clears every dragged position and every card size, and
is enabled once a card was moved or resized.

## Canvas card

A card is 640px wide, or 880px when one of its outputs is a table or a chart. Its height
follows the content between 428px and 620px, and only the content scrolls. The header has
the type icon, the name and the run time on one line.

A grey corner at the bottom right resizes the card, down to 320 × 200. The size is kept for
the session and is not stored. A double click on the corner returns the card to its default
size. A resized card has no height limits.

## Table outputs

A table shows six rows and the rest scroll. Every row is two lines high. A longer value is
cut after two lines and shows in full in a tooltip. A column takes the width of its text up
to 20rem. An object value shows as JSON. The row count and "Show more rows" stay under the
table. The table is the same in the notebook view, the canvas card and the expanded cell.

In a resized canvas card the table takes all the height left. When every loaded row fits,
the next page of rows loads without a click, so no empty space is left under the table.

## Expanded cell

The expanded cell is half the screen wide and at least 560px. In a window narrower than
560px it takes the full width. It has the tabs of the canvas
card: the outputs, then Code and Logs. The first output opens first. Other uses of the same
right-side dialog keep their width.

## Markdown, chart hovers, experiment names

Note cells, markdown outputs and the description cards of experiment groups use theme tokens
for tables, quotes, code blocks and checkboxes, so they follow the light and dark theme.

Metric charts show one hover card for all runs at the hovered step: a rounded card on the
theme's background with "step N" on top and each run below as "name: value" in bold. With
one run a dot in the run's colour stands before "step N". With several runs a dot stands
before each run. A row does not repeat the step. This change is made in the shared
experiments package, so it also shows in the LUML app.

Charts in a cell's output show a hover bubble in the colour of the trace, with white text, a
white rim and a slim arrow.

The experiment name in the experiments table of a group is underlined. The whole row still
opens the experiment.

# Scenarios

- Cells A → B → C, and D → C. B is selected. A → B and B → C are blue. D → C is hidden, and
  grey when "Show all connections" is on.
- A canvas card has a draft and its output tab is open. The state row reads "Unsaved changes
  · Discard" and has Run. Run saves the code, then runs the cell.
- A cell has a draft and the lane is behind its latest step. Run opens the dialog to create
  a new lane. After the lane is created, the code is saved and the cell runs on the new lane.
- The person presses Run and types one more line before the save returns. The cell runs the
  code that was saved. The new line shows as a draft.
- Cells A and B have drafts. Save and run all saves A, and B hits a conflict. The lane does
  not run. A is saved and B keeps its draft.
- A cell has a draft in the notebook view. The person goes to the canvas. The card's Code
  tab shows the same draft with the same marked lines.
- A cell has a draft. The person picks another lane and gets the discard confirmation. Keep
  editing stays on the lane with the draft. Confirming changes the lane and drops the draft.
- A cell has a draft. Copy code copies the draft. Duplicate makes a cell with the saved code,
  and the original keeps its draft.
- Card A was dragged and card B, next to it, was not. Another card in the column is made
  taller. B moves to keep its gap. A stays where it was put.
- A table has 1,000 rows and 100 are loaded. The person makes the card tall enough for all
  100. The next 100 load without a click, and this repeats until the card is full.
- Cells were dragged and one was resized. Reset layout puts every card back in its column at
  its default size.

# Tasks

- [x] Make cell code always editable with Run beside it
  The code block with Run, Copy code, drafts, marked lines and the "Unsaved changes" row
  works in the existing notebook view, canvas card and expanded cell. Save and run follows
  its rules, Rerun lane asks when cells have drafts, and the editor retries a failed load.
- [x] Turn the notebook view into one document with a cell toolbar
  The sheet with the state margin, inline output and logs, the toolbar with cell actions,
  the changed ⋮ menu, the flush page layout and the six-row table.
- [x] Make the canvas readable and its cards resizable
  Chain connections with the show-all switch, curves, the left-to-right layout that leaves
  dragged cards alone, the new view controls, the canvas under floating panels, card sizes, the resize corner and the table
  that fills a resized card.
- [x] Show the expanded cell as a half-screen panel with tabs
- [ ] Restyle markdown for dark theme, chart hovers and experiment names
- [ ] Remove the spec design assets
  Delete the `SPEC-assets/` folder once every other task is done.
