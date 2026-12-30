import type { Meta, StoryObj } from '@storybook/vue3-vite'
import NotebookToolbar from './NotebookToolbar.vue'

const meta = {
  title: 'Proposals/UIP-007/NotebookToolbar',
  component: NotebookToolbar,
  args: { viewMode: 'notebook', selectedCellId: 'features' },
  parameters: { app: 'lumlflow', base: 'Blocks/NotebookToolbar', canvas: { width: 1000 } },
} satisfies Meta<typeof NotebookToolbar>

export default meta
type Story = StoryObj<typeof meta>

export const CellSelected: Story = {
  name: 'notebook, cell selected',
}

export const NoSelection: Story = {
  name: 'notebook, no cell selected',
  args: { selectedCellId: null },
}

export const CellRunning: Story = {
  name: 'notebook, selected cell running',
  args: { cellRunning: true },
}

export const RunAll: Story = {
  name: 'notebook, run all going',
  args: { rerunning: true },
}

export const Canvas: Story = {
  name: 'canvas: floating over the canvas',
  args: { viewMode: 'canvas' },
}
