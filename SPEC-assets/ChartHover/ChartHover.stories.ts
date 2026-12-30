import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { chartColor } from '@/components/CellOutputTabContent/preview'
import ChartHover from './ChartHover.vue'

const runs = [
  { name: 'train_boosting', value: '0.912', color: chartColor(0), points: '0,70 20,40 40,28 60,22 80,19 100,18', y: 22 },
  { name: 'train_forest', value: '0.887', color: chartColor(1), points: '0,78 20,52 40,38 60,32 80,30 100,29', y: 32 },
  { name: 'train_logreg', value: '0.841', color: chartColor(2), points: '0,84 20,66 40,55 60,50 80,48 100,47', y: 50 },
]

const meta = {
  title: 'Proposals/UIP-007/ChartHover',
  component: ChartHover,
  args: { kind: 'metric', rows: [runs[0]], hoverX: 60, step: 120 },
  parameters: { app: 'lumlflow', canvas: { width: 560 } },
} satisfies Meta<typeof ChartHover>

export default meta
type Story = StoryObj<typeof meta>

export const MetricOneRun: Story = {
  name: 'metric chart, one run: dot before "step N"',
}

export const MetricSeveralRuns: Story = {
  name: 'metric chart, several runs: a dot per run',
  args: { rows: runs },
}

export const CellBars: Story = {
  name: 'cell chart, bars: bubble in the bar colour',
  args: {
    kind: 'bars',
    hovered: 2,
    rows: [
      { name: 'accuracy', value: '0.91', color: chartColor(0), height: 82 },
      { name: 'precision', value: '0.86', color: chartColor(1), height: 77 },
      { name: 'recall', value: '0.79', color: chartColor(2), height: 71 },
      { name: 'f1', value: '0.82', color: chartColor(3), height: 74 },
      { name: 'roc_auc', value: '0.95', color: chartColor(4), height: 86 },
    ],
  },
}

export const CellLine: Story = {
  name: 'cell chart, line: bubble in the line colour',
  args: { kind: 'line', hovered: 1, rows: runs.slice(0, 2) },
}
