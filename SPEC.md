# Proposals

The lui table replaced PrimeVue's DataTable in the evals table. Review of the seeded single-model and comparison views found four places where it reads worse than before or looks broken.

In the comparison view each eval is a row group: one row per model, with the eval id in a cell that spans the group. The second column holds the model name. Column headers are grouped under bands such as inputs, outputs and scores.

- Rows have no alternating background. Long tables are harder to follow across many columns.
- Only the id column stays in place when scrolling sideways. In the comparison view the model name scrolls away, so a row's values can no longer be tied to a model.
- Hovering the id cell of a group highlights only the group's first row. The span looks like it belongs to one row.
- A band label, such as inputs, stays in view while its columns scroll sideways under it. It reads as a rendering bug.

The fix:

- Alternating backgrounds by row, and by group when rows are grouped.
- The model name column pinned next to the id column in the comparison view.
- Hover that follows the span: the spanning cell highlights the whole group.
- Band labels that scroll with their columns.

# Design

- Alternating backgrounds go by group. A table without groups treats each row as its own group, so it stripes by row. The stripe stays attached to its group during virtual scrolling: whether a group is light or dark depends on its position in the data, not on its position on screen.
- Callers choose how many leading columns are pinned. The evals table pins the id column, and in the comparison view also the model name column. The last pinned column carries the divider that separates the pinned columns from the scrolling ones.
- Hovering a spanning cell highlights every row of its group. Hovering a cell in a model row highlights that row and the group's spanning cells.
- A band label sits at the left edge of its band and scrolls with it. It does not stick to the viewport.

# Scenarios

- In the comparison view, every eval with three models shows its three rows on one background, and the next eval shows its rows on the other background.
- In the comparison view, scrolling sideways to the last score column keeps the eval id and the model name in view.
- Scrolling sideways until the inputs band is partly off screen also moves its label off screen with the band's left edge.

# Tasks

- [x] Stripe, pin and highlight lui table rows by group
  The lui table stripes by group, pins a caller-chosen number of leading columns, highlights whole groups from spanning cells, and scrolls band labels with their bands. The evals table pins the model name column in the comparison view. The dev page shows grouped and ungrouped tables with these behaviors.
