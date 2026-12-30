import type { CellTabContent } from '@/components/CellOutputTabContent/preview'
import type { NotebookAsset, NotebookCellData } from '@/blocks/NotebookCell/cell'
import { notebookAssets, notebookCells, rawDataCell } from '@/fixtures/notebook-cells'

// Sample data only this proposal needs: the note cells of the notebook view and a longer
// table for a card that was made taller. The cells themselves are the shared churn notebook
// (raw_data → features → train_model → evaluate → roc_plot / report).

const ABOUT_NOTE = `# Churn prediction

This flow predicts which customers will cancel in the **next 90 days**.

## How to read it

1. \`raw_data\` reads the customer table, \`features\` turns it into numbers.
2. \`train_model\` trains the model, \`evaluate\` scores it.
3. \`roc_plot\` and \`report\` show the result.

| Lane | What is different |
|---|---|
| \`main\` | the baseline |
| \`exp/lower-lr\` | boosting with a lower learning rate |

> All numbers are synthetic. Do not use them for a real decision.`

const NEXT_STEPS_NOTE = `## Next steps

- [ ] Fix \`calibration_check\`: it fails, so \`threshold_tuning\` cannot run.
- [ ] Run \`export_scores\` when the team agrees on the model.

**Open question:** which threshold calls a customer "at risk"?

\`\`\`
threshold 0.3 -> many alerts, few missed customers
threshold 0.7 -> few alerts, many missed customers
\`\`\``

const noteBase = {
  state: 'synced' as const,
  primary: null,
  kinds: {},
  consumes: {},
  cost_seconds: null,
  causes: [],
  reused: false,
  changed_step: 4,
  mat_id: null,
  logs: null,
  previews: {},
}

export const aboutCell: NotebookCellData = {
  ...noteBase,
  slug: 'about',
  order: 'a00',
  source: `# @note\n"""${ABOUT_NOTE}"""`,
}

export const nextStepsCell: NotebookCellData = {
  ...noteBase,
  slug: 'next_steps',
  order: 'a9',
  source: `# @note\n"""${NEXT_STEPS_NOTE}"""`,
}

/** Markdown of the note cells, by slug: the app reads it from `cell.note`. */
export const cellNotes: Record<string, string> = {
  about: ABOUT_NOTE,
  next_steps: NEXT_STEPS_NOTE,
}

export const docCells: NotebookCellData[] = [aboutCell, ...notebookCells, nextStepsCell]

export const docAssets: NotebookAsset[] = [
  { id: 'about', type: 'unknown', produces: [], name: 'about', unmaterialized: false },
  ...notebookAssets,
  { id: 'next_steps', type: 'unknown', produces: [], name: 'next_steps', unmaterialized: false },
]

const PLANS = ['basic', 'pro', 'team'] as const

/** The first page of `raw_data.frame`: 20 rows, the app's preview size. */
export const longTablePreview: CellTabContent = {
  status: 'ready',
  truncated: false,
  blocks: [
    {
      block: 'table',
      columns: ['customer_id', 'tenure', 'plan', 'monthly_fee', 'tickets_90d', 'churned'],
      dtypes: ['int64', 'int64', 'object', 'float64', 'int64', 'bool'],
      rows: Array.from({ length: 20 }, (_, index) => {
        const plan = PLANS[index % 3] ?? 'basic'
        return [10231 + index, (index * 7) % 43, plan, plan === 'basic' ? 19 : plan === 'pro' ? 49 : 99, index % 6, index % 4 === 1]
      }),
      total_rows: 48210,
      total_columns: 6,
    },
  ],
}

export const rawDataLongCell: NotebookCellData = { ...rawDataCell, previews: { frame: longTablePreview } }

/** Support tickets with long text: values longer than two lines are clipped, a short one keeps the row height. */
export const ticketsTablePreview: CellTabContent = {
  status: 'ready',
  truncated: false,
  blocks: [
    {
      block: 'table',
      columns: ['ticket_id', 'customer_id', 'channel', 'message', 'resolved'],
      dtypes: ['int64', 'int64', 'object', 'object', 'bool'],
      rows: [
        [5101, 10231, 'email', 'The invoice for November shows the pro plan, but we moved to basic in October. Please send a corrected invoice and refund the difference.', true],
        [5102, 10244, 'chat', 'Cannot log in.', false],
        [5103, 10239, 'email', 'Export to CSV stops at 10,000 rows. We need the full customer list for the quarterly review with our finance team, about 48,000 rows.', false],
        [5104, 10251, 'phone', 'Asked how to add a second admin.', true],
        [5105, 10232, 'chat', 'The dashboard is slow in the morning, around 9:00, when the whole team opens it. Later in the day it is fine.', false],
        [5106, 10260, 'email', null, true],
        [5107, 10247, 'chat', 'Wants to cancel at the end of the month.', false],
        [5108, 10233, 'email', 'Two charges on the same card this month: one on the 1st and one on the 3rd. The second one looks like a mistake.', false],
      ],
      total_rows: 1204,
      total_columns: 5,
    },
  ],
}

/** A code draft that is not saved yet: the source in the editor and the lines that differ. */
export type CodeDraft = { source: string; changedLines: number[] }

/** raw_data, edited to read the November export and keep the newest row per customer. */
export const rawDataDraft: CodeDraft = {
  source: rawDataCell.source
    .replace('subscribers_2026_10', 'subscribers_2026_11')
    .replace('drop_duplicates("customer_id")', 'drop_duplicates("customer_id", keep="last")'),
  changedLines: [6, 7],
}
