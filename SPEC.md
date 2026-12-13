# Proposals

PrimeVue changed its license. Before we commit to replacing it with our own component library, lui, we build its hardest component first: the data table. The pilot ports one real table to it and compares it with the PrimeVue version. If the new table is clearly better, that is a reason to build the rest of lui. If not, we stay on an open-source PrimeVue fork.

Today every table uses PrimeVue's DataTable, with widths fixed per column and styling overrides applied through its pass-through options. The evals table in the experiments package is the most demanding one. It shows one row per eval. Its columns are grouped under headers such as inputs, outputs, scores and feedback. In the comparison view it shows one row per model for each eval.

The pilot fixes three problems in that table:

- Columns have fixed widths, about 200px each. Short values leave empty space, long values are cut to one line and shown only in a hover tooltip, and resizing is not available.
- In the comparison view the eval id should be one cell spanning the model rows of that eval. DataTable cannot combine spanning cells with virtual scrolling, so the table fakes the span with hidden borders and blank cells, and sorting is turned off.
- An eval can have many inputs, outputs and scores. All columns render at once, and the only way to reduce them is the column picker.

The pilot delivers:

- A new `@luml/lui` package in `extras/js/packages`, holding a table component and nothing else yet.
- Column widths taken from the content, with resize by drag, fit-to-content on double-click of the column border, and widths remembered per table.
- Long values in one line by default, a table-wide switch to wrap them over a few lines, and the full value opened from the cell instead of a hover tooltip.
- Groups of rows where chosen cells span the whole group, working together with virtual scrolling and loading more rows on scroll.
- Virtual scrolling of columns as well as rows.
- Grouped column headers, a sticky header and a sticky first column.
- Keyboard navigation between cells, and copying a cell's value.
- The evals table rebuilt on it, in both the single-model and the comparison view.
- A benchmark page that shows the old and the new evals table side by side on the same large data.

# Design

- The table is built on TanStack Table for state and TanStack Virtual for virtual scrolling. lui renders all markup and styling itself. Reka UI is used for overlays, such as the full-value view, once one is needed.
- lui does not import PrimeVue. Colors, spacing and type come from `@luml/design-tokens`, so the table matches the current look in both themes.
- Apps and packages use the table only through lui's own component and props. TanStack types do not appear in lui's public API, so the engine can be replaced without touching callers.
- Sorting, filtering and paging stay on the caller's side. The table reports a sort change and a request for more rows, and the caller loads them. This matches how the evals data is read today.
- A row group is the unit of virtual scrolling: a group is rendered or skipped as a whole, so a spanning cell is never cut in half. A table without groups treats each row as its own group.
- Initial column widths come from the header and a sample of the loaded values, between a minimum and a maximum width. When the columns are narrower than the table, the spare width goes to the text columns. A width the user has set wins over the measured one and is stored in local storage under the table's name and the column's key.
- The evals table keeps all of its current behavior: the column picker, the feedback sub-header, CSV export, filters, search, and opening the traces of an eval from its id.
- In the comparison view the eval id cell spans the model rows of its eval. Sorting by a score is allowed there and orders whole evals by the score of the first model in the comparison.

# Scenarios

- In the comparison view with three models, scrolling until an eval's three rows are partly visible at the top still shows its id cell spanning all three rows.
- A column whose values are all at most five characters long starts narrower than a column of long input texts.
- After the user resizes a column and reloads the page, the column has the width the user set.
- An eval with 400 input columns scrolls sideways without blank flashes, and only the columns in view are in the DOM.

# Tasks

- [x] Add the lui table package
  `@luml/lui` builds, has unit tests, and its table renders with every capability listed in Proposals on generated data in a dev page of the package.
- [x] Rebuild the evals table on lui
  The evals table in the experiments package uses the lui table in the single-model and the comparison view, with no PrimeVue table import left in it. Its existing tests pass, and the platform and Flow show it.
- [x] Add a benchmark page for the evals table
  A dev page renders the previous PrimeVue evals table, kept as a copy for this page only, and the lui evals table side by side on the same generated data of 10,000 evals and 300 columns, and shows time to first render and scroll frame rate for each.
