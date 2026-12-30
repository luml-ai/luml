import type { Meta, StoryObj } from '@storybook/vue3-vite'
import { notebookAssets, notebookCells } from '@/fixtures/notebook-cells'
import NotebookCanvasView from './NotebookCanvasView.vue'

const meta = {
  title: 'Proposals/UIP-007/NotebookCanvasView',
  component: NotebookCanvasView,
  args: { cells: notebookCells, assets: notebookAssets, zoom: 0.35, centerOn: 'evaluate', height: '760px' },
  parameters: { app: 'lumlflow', base: 'Blocks/NotebookCanvasView', canvas: { width: 1240 } },
} satisfies Meta<typeof NotebookCanvasView>

export default meta
type Story = StoryObj<typeof meta>

export const NoSelection: Story = {
  name: 'no cell selected: no connections',
}

export const Chain: Story = {
  name: 'cell selected: its whole chain',
  args: { selectedCellId: 'train_model' },
}

export const AllConnections: Story = {
  name: 'show all connections',
  args: { selectedCellId: 'train_model', showAllConnections: true },
}

export const Resized: Story = {
  name: 'one card resized',
  args: { selectedCellId: 'raw_data', cardSizes: { raw_data: { width: 880, height: 980 } } },
}
