import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { evaluateCell, notebookAssets, runningLive, trainModelCell, trainModelFailedCell } from '@/fixtures/notebook-cells'
import { rawDataDraft, rawDataLongCell } from '../fixtures'
import NotebookCellNode from './NotebookCellNode.vue'

const assetOf = (slug: string) => notebookAssets.find((asset) => asset.id === slug)!

const meta = {
  title: 'Proposals/UIP-007/NotebookCellNode',
  component: NotebookCellNode,
  args: { asset: assetOf('raw_data'), cell: rawDataLongCell },
  parameters: {
    app: 'lumlflow',
    base: 'Blocks/NotebookCellNode',
    canvas: {
      rows: [
        { label: 'Default size', stories: ['TableTab', 'CodeTab', 'Selected'] },
        { label: 'Resized', stories: ['ResizedTable', 'ResizedCode'] },
        { label: 'States', stories: ['Running', 'Failed'] },
        { label: 'Unsaved code', stories: ['UnsavedCode', 'UnsavedTable'] },
      ],
    },
  },
} satisfies Meta<typeof NotebookCellNode>

export default meta
type Story = StoryObj<typeof meta>

export const TableTab: Story = { name: 'table tab, grey resize corner' }

export const CodeTab: Story = {
  name: 'code tab: Run beside the code',
  args: { asset: assetOf('evaluate'), cell: evaluateCell, initialTab: 'code' },
}

export const Selected: Story = { name: 'selected', args: { isSelected: true } }

export const ResizedTable: Story = {
  name: 'made taller: the table shows more rows',
  args: { size: { width: 880, height: 980 } },
}

export const ResizedCode: Story = {
  name: 'made wider and shorter: code tab',
  args: { asset: assetOf('evaluate'), cell: evaluateCell, initialTab: 'code', size: { width: 960, height: 360 } },
}

export const Running: Story = {
  name: 'running, code tab',
  args: { asset: assetOf('train_model'), cell: trainModelCell, live: runningLive, initialTab: 'code' },
}

export const Failed: Story = {
  name: 'failed: red state',
  args: { asset: assetOf('train_model'), cell: trainModelFailedCell, initialTab: 'code' },
}

export const UnsavedCode: Story = {
  name: 'code changed, not saved: Run saves and runs',
  args: { draft: rawDataDraft, initialTab: 'code', isSelected: true },
}

export const UnsavedTable: Story = {
  name: 'code changed, another tab open',
  args: { draft: rawDataDraft },
}
